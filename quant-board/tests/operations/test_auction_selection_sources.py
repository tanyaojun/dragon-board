# -*- coding: utf-8 -*-
"""选股源注册表单测（多源并集 / 主来源优先级 / manual kind 语义 / picks 存取）。"""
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
                   ASS.SOURCE_TOMORROW, ASS.SOURCE_FIRST_BOARD, ASS.SOURCE_ZT_BODY]
    badges = {s.id: s.badge for s in ASS.active_sources()}
    assert badges == {ASS.SOURCE_MANUAL: "手动", ASS.SOURCE_PUSH: "直播",
                      ASS.SOURCE_OPPORTUNITY: "机会", ASS.SOURCE_TOMORROW: "明",
                      ASS.SOURCE_FIRST_BOARD: "首", ASS.SOURCE_ZT_BODY: "连"}
    kinds = {s.id: s.kind for s in ASS.active_sources()}
    assert kinds[ASS.SOURCE_MANUAL] == "manual"
    assert all(kinds[s.id] == "auto" for s in ASS.active_sources()
               if s.id != ASS.SOURCE_MANUAL)
    # 试盘池门禁标记：手动豁免，auto 源受门禁（首板源同明天源）
    gated = {s.id: s.mbl_gated for s in ASS.active_sources()}
    assert gated[ASS.SOURCE_MANUAL] is False
    assert gated[ASS.SOURCE_PUSH] and gated[ASS.SOURCE_OPPORTUNITY] \
        and gated[ASS.SOURCE_TOMORROW] and gated[ASS.SOURCE_FIRST_BOARD]
    assert ASS.gated_source_ids() == frozenset({
        ASS.SOURCE_PUSH, ASS.SOURCE_OPPORTUNITY, ASS.SOURCE_TOMORROW,
        ASS.SOURCE_FIRST_BOARD, ASS.SOURCE_ZT_BODY})
    # 徽章文案注册表单源：叙事入选来源行与前端徽章共用
    assert ASS.badge_map()[ASS.SOURCE_FIRST_BOARD] == "首"
    assert ASS.badge_map()[ASS.SOURCE_ZT_BODY] == "连"
    assert ASS.selection_source_line([ASS.SOURCE_PUSH, ASS.SOURCE_FIRST_BOARD]) \
        == "入选来源：直播、首"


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
    # 首板殿后（登记序第 5）：与其余登记源同行时主来源取前者
    assert ASS.primary_source(["zt_first_board"]) == "zt_first_board"
    assert ASS.primary_source(["zt_first_board", "tomorrow_topic"]) == "tomorrow_topic"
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


# ── 前一交易日解析 ──────────────────────────────────────────────────────

def test_prev_day_ctx_then_snapshot_calendar_then_calendar_day(db, monkeypatch):
    """前一交易日：ctx.prev_dates 优先 → 快照交易日历库算（周一取周五，不取周日）
    → 日历不可用才退回历日 T−1。"""
    import backend.operations.jev_label_jiuyan as JL
    monkeypatch.setattr(JL, "trading_dates_before",
                        lambda db_, d, n, dataset_id=None: ["2026-12-04"])
    assert ASS._prev_day_for_window(db, "2026-12-07", {}) == "2026-12-04"

    def _calendar_down(*a, **k):
        raise RuntimeError("calendar down")
    monkeypatch.setattr(JL, "trading_dates_before", _calendar_down)
    assert ASS._prev_day_for_window(db, "2026-12-07", {}) == "2026-12-06"
    assert ASS._prev_day_for_window(
        db, "2026-12-07", {"prev_dates": ["2026-12-03", "2026-12-04"]}) == "2026-12-04"


# ── 首板源 provider（韭研口径）测试夹具 ─────────────────────────────────

PREV, PREV2 = "2026-12-04", "2026-12-03"


def _jy_stock(code, name, *, num=None, time="09:30:00", price=1.0):
    """韭研 final 分组成员（code 带交易所前缀；num None/空串 = 首板不标身位）。"""
    return {"code": "sz" + code, "name": name, "num": num, "time": time, "price": price}


def _project(obj, paths):
    """按 Mongo 点路径包含投影裁剪（dict 递归；list 逐元素同路径；_id 恒带）。"""
    if isinstance(obj, list):
        return [_project(x, paths) for x in obj]
    if not isinstance(obj, dict):
        return obj
    out = {}
    for k, v in obj.items():
        if k in paths:
            out[k] = v
            continue
        sub = {p[len(k) + 1:] for p in paths if p.startswith(k + ".")}
        if sub:
            out[k] = _project(v, sub)
    return out


class _ProjCol(FakeCol):
    """jiuyan_action 替身：find_one 按点路径投影裁剪文档（投影漏字段在测试里可见）。"""

    def find_one(self, q, proj=None, *a, **k):
        doc = super().find_one(q, *a, **k)
        if doc is None or not proj:
            return doc
        return _project(doc, set(proj) | {"_id"})


def _jy_col(db):
    cur = db._cols.get("jiuyan_action")
    if isinstance(cur, _ProjCol):
        return cur
    col = _ProjCol()
    col.docs = cur.docs if cur is not None else {}
    db._cols["jiuyan_action"] = col
    return col


def _jy_final(db, day, fields, **extra):
    """写入 {day}:final 档（集合替身换为投影感知版；extra = 档级字段如 quality）。"""
    _jy_col(db).docs[f"{day}:final"] = {"_id": f"{day}:final", "fields": fields, **extra}
    return db


def _patch_dichotomy(monkeypatch, *, failed=(), ths_found=True, prev_failed=(),
                     prev_found=True, reseal=None, prev_axis=True, last_bar=PREV):
    """韭研触板二分依赖打桩（THS 当日/前一日炸板池 + TDX 回封复核与本地日线溯源 +
    交易日历），零外呼。prev_axis=False = 前一交易日的再前一日不可解析；
    last_bar = 本地日线末棒日期。"""
    import backend.operations.jev_label_jiuyan as JL
    tables = {PREV: (set(failed), ths_found), PREV2: (set(prev_failed), prev_found)}

    def _failed_items(db_, d, dataset_id=None):
        codes, found = tables.get(d, (set(), False))
        return {c: {"code": c, "open_num": 1} for c in codes}, found

    verdicts = reseal or {}
    # 交易日历：周一取前一交易日（周五）；前一交易日的再前一日 = T−2
    calendar = {PREV: ([PREV2] if prev_axis else []), "2026-12-07": [PREV]}
    monkeypatch.setattr(JL, "_ths_failed_items", _failed_items)
    monkeypatch.setattr(JL, "_reseal_verdict", lambda d, c: verdicts.get(c, "broken"))
    monkeypatch.setattr(JL, "trading_dates_before",
                        lambda db_, d, n, dataset_id=None: list(calendar.get(d, [PREV])))
    monkeypatch.setattr(JL, "bars_source_provenance",
                        lambda: {"localRoot": "D:/tdx", "localLastBar": last_bar})


def _first_board(db, codes=None):
    return ASS._collect_first_board(db, "2026-12-05", {"prev_dates": [PREV]}, codes)


def _seed_prev_final(db):
    """前一交易日 final：一只首板（量子科技）。"""
    return _jy_final(db, PREV, [{"name": "量子科技", "count": 16, "stocks": [
        _jy_stock("600001", "甲股", time="09:31:48", price=5.02)]}])


def test_prev_day_calendar_feeds_monday_sources(db, monkeypatch):
    """周一晨跑缺 ctx.prev_dates（晨跑注册表上下文不带该键）：首板源取周五韭研 final、
    明天源消费窗自周五起（覆盖周末期号），均不因历日回退退到周日。"""
    _patch_dichotomy(monkeypatch)
    _seed_prev_final(db)
    db["kpl_topic_events"].docs = {
        "2026-12-04:1": _topic_doc(
            "2026-12-04", "1", event_time="2026-12-04 20:00:00",
            summary=[{"id": "s", "title": "周五晚间要点", "tName": "消费",
                      "time": "", "stocks": ["600002"]}])}
    rows, state = ASS._collect_first_board(db, "2026-12-07", {}, None)
    assert state["state"] == "ok" and state["prevDay"] == "2026-12-04"
    assert [r["code"] for r in rows] == ["600001"]
    rows, state = ASS._collect_tomorrow(db, "2026-12-07", {}, None)
    assert state["state"] == "ok" and [r["code"] for r in rows] == ["600002"]


# ── 首板源 provider ─────────────────────────────────────────────────────

def test_collect_first_board_sealed_first_board_and_payload(monkeypatch):
    """首板源：T−1 韭研涨停分组内 num 空股，剔「新股」分组、当日炸板未回封（炸板池
    命中且日线未证实回封）与前一日封板的漏标连板；炸板池命中但收盘回封者保留并标
    resealed；韭研标「N天M板」的不入。载荷=分组/涨停时间/价/分组成员数，空列不出键；
    行序=涨停时间升序。"""
    db = FakeDb()
    _patch_dichotomy(monkeypatch, failed={"600120", "600130"},
                     prev_failed=set(), reseal={"600120": "sealed"})
    _jy_final(db, PREV2, [{"name": "机器人", "stocks": [_jy_stock("600140", "戊股")]}])
    _jy_final(db, PREV, [
        {"name": "量子科技", "count": 16, "stocks": [
            _jy_stock("000521", "长虹美菱", time="09:31:48", price=5.02),
            _jy_stock("600120", "浙江东方", time="13:20:00", price=9.1),
            _jy_stock("600003", "丙股", num="3天3板", time="09:25:00", price=1.0)]},
        {"name": "公告", "count": 3, "stocks": [
            _jy_stock("603838", "四通股份", num="", time="09:25:00", price=12.86)]},
        {"name": "国产算力", "count": 32, "stocks": [
            _jy_stock("600120", "浙江东方", time="13:20:00", price=9.1)]},
        {"name": "新股", "count": 1, "stocks": [
            _jy_stock("301999", "N新无", time="09:30:00", price=30.0)]},
        {"name": "机器人", "count": 9, "stocks": [
            _jy_stock("600130", "丁股", time="10:00:00", price=2.0),
            _jy_stock("600140", "戊股", time="10:05:00", price=2.0)]},
    ])
    rows, state = _first_board(db)
    assert state["state"] == "ok" and state["prevDay"] == PREV
    assert state["stockN"] == 7 and state["numMarkedN"] == 1
    assert state["firstBoardN"] == 6 and state["newStockSkippedN"] == 1
    assert state["zhabanExcludedN"] == 1 and state["resealedKeptN"] == 1
    assert state["unmarkedExcludedN"] == 1 and state["thsZhabanN"] == 2
    assert state["rowN"] == 3
    assert [r["code"] for r in rows] == ["603838", "000521", "600120"]
    r1 = rows[1]
    assert r1["name"] == "长虹美菱" and r1["boardHint"] == "量子科技"
    assert r1["last_amount"] is None
    assert r1["payload"] == {"board": "量子科技", "boards": ["量子科技"],
                             "time": "09:31:48", "price": 5.02, "fieldCount": 16.0}
    # 炸板池命中但收盘回封：保留并标 resealed；同股多分组首现为主、全量分组随载荷
    r2 = rows[2]
    assert r2["boardHint"] == "量子科技"
    assert r2["payload"] == {"board": "量子科技", "boards": ["量子科技", "国产算力"],
                             "time": "13:20:00", "price": 9.1, "fieldCount": 16.0,
                             "resealed": True}
    assert rows[0]["payload"]["fieldCount"] == 3.0
    # 依赖全部可用：不出降级键
    assert "unmarkedCheck" not in state and "resealCheck" not in state
    assert state["degradedN"] == 0


def test_collect_first_board_one_board_marked_is_first_board(monkeypatch):
    """「1天1板」= 韭研首板身位标注（2026-12-10 上游单日漂移，此前首板不标 num；
    days==1 判据语义防御）：与 num 空同走首板二分——非炸板入人群、炸板剔、
    尾盘回封保留；oneBoardMarkedN 单独披露，numMarkedN 只计 days≠1 的身位标注。"""
    db = FakeDb()
    _patch_dichotomy(monkeypatch, failed={"600230", "600240"}, prev_failed=set(),
                     reseal={"600240": "sealed"})
    _jy_final(db, PREV, [{"name": "机器人", "count": 4, "stocks": [
        _jy_stock("600210", "甲一", num="1天1板", time="09:31:00", price=3.0),
        _jy_stock("600230", "甲二", num="1天1板", time="09:32:00", price=4.0),
        _jy_stock("600240", "甲三", num="1天1板", time="09:33:00", price=5.0),
        _jy_stock("600250", "甲四", num="2天2板", time="09:34:00", price=6.0)]}])
    rows, state = _first_board(db)
    assert state["oneBoardMarkedN"] == 3 and state["numMarkedN"] == 1
    assert state["firstBoardN"] == 3
    assert state["zhabanExcludedN"] == 1 and state["resealedKeptN"] == 1
    assert state["rowN"] == 2
    assert [r["code"] for r in rows] == ["600210", "600240"]
    assert rows[0]["boardHint"] == "机器人"
    assert rows[1]["payload"].get("resealed") is True


def test_collect_first_board_absent_states(monkeypatch):
    """缺席态分型：T−1 final 缺席 / 名单为空 / 炸板池缺席（二分不可用，整源不投喂）/
    无首板 / 首板全炸板未回封 / 首板只剩新股——各出独立 reason，不伪装空名单成功。"""
    _patch_dichotomy(monkeypatch)
    db = FakeDb()
    rows, state = _first_board(db)
    assert rows == [] and state["state"] == "absent"
    assert state["reason"] == "no_prev_jiuyan_final"
    db = _jy_final(FakeDb(), PREV, [])
    rows, state = _first_board(db)
    assert rows == [] and state["reason"] == "prev_jiuyan_final_empty"
    # 炸板池缺席：num 空名单在场也不投喂（炸板混在名单里不可判），名单事实照常披露
    db = _seed_prev_final(FakeDb())
    _patch_dichotomy(monkeypatch, ths_found=False)
    rows, state = _first_board(db)
    assert rows == [] and state["reason"] == "ths_zhaban_pool_missing"
    assert state["firstBoardN"] == 1 and "thsZhabanN" not in state
    # 名单全标了身位 → 无首板
    _patch_dichotomy(monkeypatch)
    db = _jy_final(FakeDb(), PREV, [{"name": "机器人", "stocks": [
        _jy_stock("600001", "甲股", num="3天3板")]}])
    rows, state = _first_board(db)
    assert rows == [] and state["reason"] == "no_first_board"
    assert state["numMarkedN"] == 1
    # 首板全炸板未回封（终态）
    db = _seed_prev_final(FakeDb())
    _patch_dichotomy(monkeypatch, failed={"600001"})
    rows, state = _first_board(db)
    assert rows == [] and state["reason"] == "first_board_all_zhaban"
    assert state["zhabanExcludedN"] == 1
    # 首板只剩新股
    db = _jy_final(FakeDb(), PREV, [{"name": "新股", "stocks": [
        _jy_stock("301999", "N新无")]}])
    _patch_dichotomy(monkeypatch)
    rows, state = _first_board(db)
    assert rows == [] and state["reason"] == "first_board_all_excluded"
    assert state["newStockSkippedN"] == 1


def test_collect_first_board_read_and_dichotomy_failures_disclosed(db, monkeypatch):
    class _BoomCol:
        def find_one(self, *a, **k):
            raise RuntimeError("boom")

    db._cols["jiuyan_action"] = _BoomCol()
    rows, state = _first_board(db)
    assert rows == [] and state["state"] == "read_failed:RuntimeError"
    assert "boom" in state["detail"] and state["prevDay"] == PREV
    # 二分读失败（炸板池/日线复核异常）同样留痕不抛
    import backend.operations.jev_label_jiuyan as JL
    db = _seed_prev_final(FakeDb())

    def _boom(*a, **k):
        raise RuntimeError("ths down")
    monkeypatch.setattr(JL, "_ths_failed_items", _boom)
    rows, state = _first_board(db)
    assert rows == [] and state["state"] == "collect_failed:RuntimeError"
    assert "ths down" in state["detail"] and state["stockN"] == 1


def test_collect_first_board_codes_filter_keeps_census(db, monkeypatch):
    """codes 限定（冻结外扩展/pick 补投路径）：池外 code 不出行；名单与剔除计数仍按
    全集披露。"""
    _patch_dichotomy(monkeypatch, failed={"600002"})
    _jy_final(db, PREV, [{"name": "机器人", "stocks": [
        _jy_stock("600001", "甲股", time="09:30:00"),
        _jy_stock("600002", "乙股", time="09:31:00"),
        _jy_stock("600003", "丙股", time="09:32:00")]}])
    rows, state = _first_board(db, {"600003", "600999"})
    assert [r["code"] for r in rows] == ["600003"]
    assert state["state"] == "ok" and state["rowN"] == 1
    assert state["firstBoardN"] == 3 and state["zhabanExcludedN"] == 1
    rows, state = _first_board(db, {"600999"})
    assert rows == [] and state["reason"] == "no_rows_for_codes"
    assert state["firstBoardN"] == 3 and state["zhabanExcludedN"] == 1


def test_collect_first_board_prev_ths_pool_missing_keeps_check_visible(db, monkeypatch):
    """前一日炸板池缺席 → 漏标连板检查不可用（unmarkedCheck 披露）；num 空股不因
    检查不可用被误剔，当日炸板未回封剔除照常。"""
    _patch_dichotomy(monkeypatch, failed={"600130"}, prev_found=False)
    _jy_final(db, PREV2, [{"name": "机器人", "stocks": [_jy_stock("600140", "戊股")]}])
    _jy_final(db, PREV, [{"name": "机器人", "stocks": [
        _jy_stock("600140", "戊股", time="10:05:00"),
        _jy_stock("600130", "丁股", time="10:00:00")]}])
    rows, state = _first_board(db)
    assert [r["code"] for r in rows] == ["600140"]
    assert state["unmarkedCheck"] == "prev_ths_pool_missing"
    assert state["unmarkedExcludedN"] == 0 and state["zhabanExcludedN"] == 1
    # 检查可用时同一股判漏标连板剔除（炸板与漏标并存，不报「全炸板」）
    _patch_dichotomy(monkeypatch, failed={"600130"})
    rows, state = _first_board(db)
    assert rows == [] and state["reason"] == "first_board_all_excluded"
    assert state["unmarkedExcludedN"] == 1 and state["zhabanExcludedN"] == 1
    assert "unmarkedCheck" not in state


def test_collect_first_board_empty_columns_and_sort(monkeypatch):
    """空列不出键 + 行序：涨停时间/价/分组成员数缺席 → payload 只剩分组键；涨停时间
    缺失的行垫后（代码为次键）。"""
    db = _jy_final(FakeDb(), PREV, [{"name": "机器人", "stocks": [
        _jy_stock("600002", "乙股", time=None, price=None),
        _jy_stock("600003", "丙股", time=None, price=None),
        _jy_stock("600001", "甲股", time="10:00:00", price=2.0)]}])
    _patch_dichotomy(monkeypatch)
    rows, state = _first_board(db)
    assert state["state"] == "ok" and state["rowN"] == 3
    assert [r["code"] for r in rows] == ["600001", "600002", "600003"]
    assert rows[0]["payload"] == {"board": "机器人", "boards": ["机器人"],
                                  "time": "10:00:00", "price": 2.0}
    assert rows[1]["payload"] == {"board": "机器人", "boards": ["机器人"]}
    assert rows[1]["name"] == "乙股" and rows[1]["boardHint"] == "机器人"


def test_collect_first_board_info_missing_reason(db, monkeypatch):
    """名单读与二分读之间档被重采覆写：股全部不可判 → board_info_missing
    （不报 no_first_board 伪装成名单本就无首板）。"""
    class _Rewritten(_ProjCol):
        def find_one(self, q, proj=None, *a, **k):
            doc = super().find_one(q, proj, *a, **k)
            if doc is not None and "fields.stocks.price" not in (proj or {}):
                return {**doc, "fields": []}   # 二分读（无价投影）看到覆写后的空档
            return doc

    _jy_final(db, PREV, [{"name": "机器人", "stocks": [_jy_stock("600001", "甲股")]}])
    rewritten = _Rewritten()
    rewritten.docs = _jy_col(db).docs
    db._cols["jiuyan_action"] = rewritten
    _patch_dichotomy(monkeypatch)
    rows, state = _first_board(db)
    assert rows == [] and state["state"] == "absent"
    assert state["reason"] == "board_info_missing"
    assert state["stockN"] == 1 and state["infoMissingN"] == 1 and state["firstBoardN"] == 0


def test_collect_first_board_no_first_board_outranks_pool_missing(monkeypatch):
    """炸板池缺席但名单本就无首板 → 终态 no_first_board（不是待重试的炸板池缺席）。"""
    db = _jy_final(FakeDb(), PREV, [{"name": "机器人", "stocks": [
        _jy_stock("600001", "甲股", num="3天3板")]}])
    _patch_dichotomy(monkeypatch, ths_found=False)
    rows, state = _first_board(db)
    assert rows == [] and state["reason"] == "no_first_board"


def test_collect_first_board_unmarked_check_variants(db, monkeypatch):
    """漏标连板检查不可用的三种原因各自披露（人群不变）：前一交易日的再前一日
    不可解析 / 前一日韭研名单缺席 / 前一日炸板池缺席。"""
    _jy_final(db, PREV, [{"name": "机器人", "stocks": [_jy_stock("600001", "甲股")]}])
    _patch_dichotomy(monkeypatch, prev_axis=False)
    rows, state = _first_board(db)
    assert [r["code"] for r in rows] == ["600001"]
    assert state["unmarkedCheck"] == "prev_day_unresolved"
    _patch_dichotomy(monkeypatch)   # T−2 轴与 T−2 炸板池在场，但无 T−2 韭研 final 档
    rows, state = _first_board(db)
    assert [r["code"] for r in rows] == ["600001"]
    assert state["unmarkedCheck"] == "prev_jiuyan_final_missing"
    _patch_dichotomy(monkeypatch, prev_found=False)
    rows, state = _first_board(db)
    assert [r["code"] for r in rows] == ["600001"]
    assert state["unmarkedCheck"] == "prev_ths_pool_missing"


def test_collect_first_board_reseal_check_stale(db, monkeypatch):
    """本地日线末棒早于 T−1 且有股因炸板池命中被剔 → resealCheck=local_bars_stale
    （回封复核不可用，维持炸板判定）；末棒及时、或无人因炸板被剔时不出该键。"""
    _jy_final(db, PREV, [{"name": "机器人", "stocks": [
        _jy_stock("600001", "甲股"), _jy_stock("600002", "乙股")]}])
    _patch_dichotomy(monkeypatch, failed={"600002"}, last_bar=PREV2)
    rows, state = _first_board(db)
    assert [r["code"] for r in rows] == ["600001"]
    assert state["zhabanExcludedN"] == 1 and state["resealCheck"] == "local_bars_stale"
    _patch_dichotomy(monkeypatch, failed={"600002"}, last_bar=PREV)
    rows, state = _first_board(db)
    assert state["zhabanExcludedN"] == 1 and "resealCheck" not in state
    _patch_dichotomy(monkeypatch, last_bar=PREV2)
    rows, state = _first_board(db)
    assert state["zhabanExcludedN"] == 0 and "resealCheck" not in state


def test_collect_first_board_degraded_doc_disclosed(db, monkeypatch):
    """档级降级（个股缺 action_info → num 落空，与真首板不可区分）只披露不设门禁：
    degradedN 计数，人群照常。"""
    _jy_final(db, PREV, [{"name": "机器人", "stocks": [_jy_stock("600001", "甲股")]}],
              quality={"degradedSources": ["个股缺 action_info: 甲股"], "tokenSource": "env"})
    _patch_dichotomy(monkeypatch)
    rows, state = _first_board(db)
    assert [r["code"] for r in rows] == ["600001"]
    assert state["state"] == "ok" and state["degradedN"] == 1


def test_collect_first_board_new_stock_first_group_and_unmarked_over_resealed(db, monkeypatch):
    """首现分组为「新股」的股即使同时挂在题材分组也按首现剔除；炸板池命中且收盘回封、
    但前一日封板（韭研漏标连板）的股按漏标连板剔除，不计 resealedKeptN。"""
    _jy_final(db, PREV2, [{"name": "半导体", "stocks": [_jy_stock("600120", "浙江东方")]}])
    _jy_final(db, PREV, [
        {"name": "新股", "count": 1, "stocks": [_jy_stock("301999", "N新无")]},
        {"name": "半导体", "count": 5, "stocks": [
            _jy_stock("301999", "N新无"),
            _jy_stock("600120", "浙江东方", time="13:20:00")]}])
    _patch_dichotomy(monkeypatch, failed={"600120"}, reseal={"600120": "sealed"})
    rows, state = _first_board(db)
    assert rows == [] and state["reason"] == "first_board_all_excluded"
    assert state["newStockSkippedN"] == 1 and state["unmarkedExcludedN"] == 1
    assert state["resealedKeptN"] == 0 and state["zhabanExcludedN"] == 0


def test_collect_population_union_includes_first_board(db, monkeypatch):
    """并集：直播+首板同股按登记序排列（主来源=直播），逐源线索/载荷分键保留；
    试盘页来源芯片同含「首」。"""
    _patch_dichotomy(monkeypatch)
    db["kpl_live_daily"].docs["2026-12-05"] = {
        "_id": "2026-12-05", "auctionPush": {"stocks": [
            {"code": "600001", "name": "甲股", "pct": 5.1, "board": "机器人"}],
            "parseState": {"entryN": 1}}}
    _jy_final(db, PREV, [{"name": "机器人概念", "count": 9, "stocks": [
        _jy_stock("600001", "甲股", time="09:30:00"),
        _jy_stock("600002", "乙股", time="09:31:00"),
        _jy_stock("600003", "丙股", num="2天2板", time="09:32:00")]}])
    rows, states = ASS.collect_population(db, "2026-12-05", ctx={})
    by = {r["code"]: r for r in rows}
    assert set(by) == {"600001", "600002", "600003"}
    assert by["600001"]["selectionSources"] == ["auction_push", "zt_first_board"]
    assert ASS.primary_source(by["600001"]["selectionSources"]) == "auction_push"
    assert by["600001"]["hints"] == {"auction_push": "机器人",
                                     "zt_first_board": "机器人概念"}
    assert by["600001"]["sources"]["zt_first_board"]["board"] == "机器人概念"
    assert by["600002"]["selectionSources"] == ["zt_first_board"]
    # 600003 韭研标身位（2天2板）→ 首板源排除、连板源收录（判据互补）
    assert by["600003"]["selectionSources"] == ["zt_body_board"]
    assert states["zt_first_board"]["state"] == "ok" and states["zt_first_board"]["rowN"] == 2
    assert states["zt_body_board"]["state"] == "ok" and states["zt_body_board"]["rowN"] == 1
    chips = ASS.source_chips(db, "2026-12-05", ["600001", "600002", "600003"])
    assert chips == {"600001": ["直播", "首"], "600002": ["首"],
                     "600003": ["连"]}


# ── 连板源 provider ─────────────────────────────────────────────────────

def _zt_body(db, codes=None):
    return ASS._collect_zt_body(db, "2026-12-05", {"prev_dates": [PREV]}, codes)


def test_collect_zt_body_marked_candidates_and_payload(monkeypatch):
    """连板源：T−1 分组内 num 标身位（days≠1）股入二分流程；num 空与「1天1板」
    让渡首板口径（numUnmarkedN 披露，与首板源人群互不重叠）；炸板未回封剔、
    收盘回封保留标 resealed；新股分组剔除；载荷与行序同首板源。"""
    db = FakeDb()
    _patch_dichotomy(monkeypatch, failed={"600120", "600130"},
                     prev_failed=set(), reseal={"600120": "sealed"})
    _jy_final(db, PREV, [
        {"name": "机器人", "count": 5, "stocks": [
            _jy_stock("600210", "甲一", num="2天2板", time="09:31:00", price=3.0),
            _jy_stock("600230", "甲二", num="1天1板", time="09:32:00", price=4.0),
            _jy_stock("600130", "丁股", num="3天2板", time="10:00:00", price=2.0),
            _jy_stock("600120", "浙江东方", num="7天3板", time="13:20:00", price=9.1)]},
        {"name": "新股", "count": 1, "stocks": [
            _jy_stock("301999", "N新无", num="2天2板", time="09:30:00", price=30.0)]},
    ])
    rows, state = _zt_body(db)
    assert state["state"] == "ok" and state["prevDay"] == PREV
    assert state["stockN"] == 5
    assert state["bodyN"] == 4            # 600210 + 600130 + 600120 + 新股（后剔）
    assert state["numUnmarkedN"] == 1     # 600230「1天1板」让渡首板口径
    assert state["newStockSkippedN"] == 1
    assert state["zhabanExcludedN"] == 1 and state["resealedKeptN"] == 1
    assert state["rowN"] == 2
    assert [r["code"] for r in rows] == ["600210", "600120"]
    assert rows[0]["payload"] == {"board": "机器人", "boards": ["机器人"],
                                  "time": "09:31:00", "price": 3.0,
                                  "fieldCount": 5.0}
    assert rows[1]["payload"].get("resealed") is True
    # 首板模式状态键不在连板模式出现（两模式合同分离）
    assert "firstBoardN" not in state and "unmarkedExcludedN" not in state
    # 判据互补：同一名单下首板源人群 = numUnmarked 的二分通过者
    fb_rows, fb_state = _first_board(db)
    assert fb_state["numMarkedN"] == 4    # 600210 + 600130 + 600120 + 新股 → 首板源排除
    assert not ({r["code"] for r in fb_rows} & {r["code"] for r in rows})


def test_collect_zt_body_absent_and_empty_states(monkeypatch):
    """缺席态分型：T−1 final 缺席 / 名单无标身位股 / 连板全炸板未回封——各出独立
    reason，不伪装空名单成功。"""
    _patch_dichotomy(monkeypatch, failed={"600002"}, prev_failed=set())
    db = FakeDb()
    rows, state = _zt_body(db)
    assert rows == [] and state["state"] == "absent"
    assert state["reason"] == "no_prev_jiuyan_final"
    db = _jy_final(FakeDb(), PREV, [{"name": "机器人", "stocks": [
        _jy_stock("600001", "甲股")]}])
    rows, state = _zt_body(db)
    assert rows == [] and state["reason"] == "no_body_board"
    db = _jy_final(FakeDb(), PREV, [{"name": "机器人", "stocks": [
        _jy_stock("600002", "乙股", num="3天2板", time="09:35:00", price=6.0)]}])
    rows, state = _zt_body(db)
    assert rows == [] and state["zhabanExcludedN"] == 1
    assert state["reason"] == "body_all_zhaban"


def test_zt_body_source_registered_and_gated():
    """注册表：连板源为第 6 个登记源（badge「连」、auto、受试盘池门禁）。"""
    ids = [s.id for s in ASS.active_sources()]
    assert ASS.SOURCE_ZT_BODY in ids and ASS.SOURCE_FIRST_BOARD in ids
    assert ASS.SOURCE_ZT_BODY in ASS.gated_source_ids()
    assert ASS.badge_map()[ASS.SOURCE_ZT_BODY] == "连"
