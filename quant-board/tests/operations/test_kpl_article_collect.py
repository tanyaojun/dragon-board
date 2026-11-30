# -*- coding: utf-8 -*-
"""KPL 文章栏目采集测试（【盘前机会早知道】，竞价链盘前催化第 3 源）——全部离线
（mock 网络层），零真实 HTTP / 零 jev 调用。

锁定口径（docs/hotlist-jev/auction-article-column-preregistration-20261130.md）：
1. 窗口 [T−1 日历日 15:00, 当日 09:26)（单一事实源 = ths_flash_store 半开区间）；
2. 栏目发现按栏目名精确匹配（不硬编码 ID）；栏目缺失 → meta failed 结构化；
3. 预算 `KPL_ARTICLE_DAILY_CALL_BUDGET` 默认 8，每次 HTTP 前准入（列表 2 + 正文 3）；
4. 正文逐篇失败不连带（itemErrors 计数），窗内未覆盖 → meta failed 下一槽拾取；
5. 当日 meta ok 档在库 → 短路零 HTTP；条目幂等（首见不覆盖）；窗外条目（晚刊
   20:30）不发正文请求。
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import kpl_article_collect as C
from backend.operations import kpl_article_fetch as F
from backend.operations import kpl_article_store as S
from backend.operations.jiuyan_theme_collect import THEME_COLLECT_RESULT_MARKER

TODAY = "2026-11-30"


def _epoch(y, m, d, hh, mm):
    return int(datetime(y, m, d, hh, mm, tzinfo=timezone(timedelta(hours=8))).timestamp())


def _row(msg_id, epoch, title, zhaiyao="摘要内容"):
    return {"ID": str(msg_id), "Title": title, "ZhaiYao": zhaiyao,
            "CreateTime": epoch, "MsgType": 5, "Stock": [],
            "IsTop": 0, "IsJX": 0, "IsPay": 0, "VoteCount": 1, "ShareCount": 0}


def _list_payload(rows):
    return {"List": rows, "errcode": "0"}


def _columns_payload():
    return {"List": [
        {"ID": "52", "Name": "算力", "Orders": "1"},
        {"ID": "20", "Name": "机器人概念", "Orders": "2"},
        {"ID": "11", "Name": "盘前机会早知道", "Orders": "3"},
        {"ID": "27", "Name": "热门", "Orders": "4"},
    ], "Vote": 0, "errcode": "0"}


def _detail_payload(row, content_html):
    return {"Msg": {**row, "Content": content_html, "BtnStr": {"Pay": "0", "Open": "1"},
                    "Column": {}, "Author": {"ID": "32"}, "imgList": ["https://x/y.jpg"]},
            "CurTime": 1796000000, "errcode": "0"}


def _fake_db():
    from tests.operations.test_jiuyan_theme_collect import FakeDb
    return FakeDb()


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    """测试禁真实 sleep（退避是运行时行为，不是被测逻辑）。"""
    monkeypatch.setattr(C, "RETRY_SLEEP_SECONDS", 0.0)


# ── 解析层 ────────────────────────────────────────────────────────────
def test_parse_column_list_and_find_target():
    out = F.parse_column_list(_columns_payload())
    assert out["ok"] is True and len(out["columns"]) == 4
    col = F.find_target_column(out["columns"])
    assert col == {"id": "11", "name": "盘前机会早知道", "orders": "3",
                   "focus": None, "recommend": None, "total": None}
    assert F.parse_column_list({"List": "bad"})["ok"] is False
    assert F.find_target_column(out["columns"][:2]) is None, "栏目缺失返回 None 不猜 ID"


def test_parse_column_articles_drops_incomplete_rows():
    ep = _epoch(2026, 11, 30, 7, 31)
    rows = [_row(1, ep, "标题A"), {"ID": "", "Title": "缺ID"}, {"ID": "2", "Title": ""},
            {"ID": "3", "Title": "缺时间", "CreateTime": 0}]
    out = F.parse_column_articles(_list_payload(rows))
    assert out["ok"] is True and [i["msgId"] for i in out["items"]] == ["1"]
    it = out["items"][0]
    assert it["ctimeDate"] == "2026-11-30" and it["ctimeHHMM"] == "07:31"
    assert it["createTime"] == ep and it["zhaiyao"] == "摘要内容"
    assert out["column"] is None
    out2 = F.parse_column_articles({"List": [], "Base": {"ID": "11", "Name": "盘前机会早知道"}})
    assert out2["column"] == {"id": "11", "name": "盘前机会早知道"}


def test_parse_article_detail_and_strip_html():
    ep = _epoch(2026, 11, 30, 7, 31)
    html = "<p>【金刚石概念】首个段落。</p><p>相关个股：</p><p>中兵红箭，全球最大培育钻石供应商</p>" \
           "<p>风险提示：仅供参考。</p>"
    out = F.parse_article_detail(_detail_payload(_row(1, ep, "标题A"), html))
    assert out["ok"] is True
    art = out["article"]
    txt = art["contentText"]
    assert "【金刚石概念】首个段落。" in txt and "风险提示" in txt
    assert "<p>" not in txt and "\n\n" not in txt
    assert art["msgId"] == "1" and art["imgList"] == ["https://x/y.jpg"]
    assert art["BtnStr"] == {"Pay": "0", "Open": "1"}
    bad = F.parse_article_detail({"errcode": "0"})
    assert bad["ok"] is False and bad["article"] is None
    assert F.strip_html(None) == ""
    assert F.strip_html("a<br/>b<p>c</p>") == "a\nb\nc"


# ── 窗口与存储 ────────────────────────────────────────────────────────
def test_window_epochs_share_single_source_with_flash():
    from backend.operations import ths_flash_store as TS
    assert S.article_window_epochs(TODAY) == TS.flash_window_epochs(TODAY)
    start, end = S.article_window_epochs(TODAY)
    tz = timezone(timedelta(hours=8))
    assert datetime.fromtimestamp(start, tz).strftime("%m-%d %H:%M") == "11-29 15:00"
    assert datetime.fromtimestamp(end, tz).strftime("%m-%d %H:%M") == "11-30 09:26"


def test_save_articles_idempotent_and_window_query():
    db = _fake_db()
    start, end = S.article_window_epochs(TODAY)
    in_win = F.parse_column_articles(_list_payload(
        [_row(1, end - 3600, "早刊")]))["items"][0]
    before_win = F.parse_column_articles(_list_payload(
        [_row(2, start - 3600, "窗前")]))["items"][0]
    s1 = S.save_articles(db, fetch_date=TODAY, items=[in_win, before_win])
    assert s1 == {"written": 2, "skippedExisting": 0}
    s2 = S.save_articles(db, fetch_date=TODAY, items=[in_win])
    assert s2 == {"written": 0, "skippedExisting": 1}, "重采幂等不覆盖"
    got = S.get_article_window(db, start_epoch=start, end_epoch=end)
    assert [g["msgId"] for g in got] == ["1"], "窗口过滤+降序"
    assert S.article_exists(db, msg_id="1", ctime_date=TODAY) is True
    assert S.article_exists(db, msg_id="9", ctime_date=TODAY) is False


# ── 采集编排 ──────────────────────────────────────────────────────────
def test_collect_happy_path_window_only(monkeypatch):
    db = _fake_db()
    start, end = S.article_window_epochs(TODAY)
    rows = [_row(1, end - 3600, "早刊A"), _row(2, end - 7200, "早刊B"),
            _row(3, start + 3600, "昨夜补充"), _row(4, end + 36000, "晚刊(窗外)")]
    calls = []

    def fake(fn_name, payload):
        def _inner(*a, **kw):
            calls.append(fn_name)
            return {"ok": True, "payload": payload}
        return _inner

    monkeypatch.setattr(F, "fetch_column_list", fake("list", _columns_payload()))
    monkeypatch.setattr(F, "fetch_column_articles",
                        fake("articles", {"List": rows, "Base": {"ID": "11",
                                                                 "Name": "盘前机会早知道"},
                                          "errcode": "0"}))
    monkeypatch.setattr(F, "fetch_column_articles",
                        fake("articles", {"List": rows, "Base": {"ID": "11",
                                                                 "Name": "盘前机会早知道"},
                                          "errcode": "0"}))

    def fake_detail(msg_id, tag=1):
        row = next(r for r in rows if str(r["ID"]) == str(msg_id))
        calls.append("detail")
        return {"ok": True, "payload": _detail_payload(row, f"<p>正文{msg_id}</p>")}
    monkeypatch.setattr(F, "fetch_article_detail", fake_detail)
    out = C.collect_once(db=db, fetch_date=TODAY)
    assert out["ok"] is True and out["state"] == "ok"
    assert out["inWindow"] == 3 and out["fetched"] == 3 and out["written"] == 3
    assert calls.count("detail") == 3, "窗外晚刊不发正文请求"
    assert calls.count("list") == 1 and calls.count("articles") == 1
    assert S.calls_recorded(db, TODAY) == 5, "预算计数=列表2+正文3"
    meta = S.get_meta(db, date=TODAY)
    assert meta["state"] == "ok" and meta["listed"] == 4


def test_collect_short_circuit_when_meta_ok(monkeypatch):
    db = _fake_db()
    S.save_meta(db, fetch_date=TODAY, state="ok", listed=4, fetched=3, written=3)

    def _boom(*a, **kw):
        raise AssertionError("meta ok 档在库必须短路零 HTTP")
    monkeypatch.setattr(F, "fetch_column_list", _boom)
    out = C.collect_once(db=db, fetch_date=TODAY)
    assert out["ok"] is True and out.get("skipped") and out["reason"] == "already_covered"


def test_collect_budget_exhausted_writes_failed_meta(monkeypatch):
    db = _fake_db()
    for _ in range(8):
        S.record_api_calls(db, TODAY, 1)

    def _boom(*a, **kw):
        raise AssertionError("预算耗尽不得发 HTTP")
    monkeypatch.setattr(F, "fetch_column_list", _boom)
    out = C.collect_once(db=db, fetch_date=TODAY)
    assert out["ok"] is False and out["skippedByBudget"] == [C.SOURCE]
    meta = S.get_meta(db, date=TODAY)
    assert meta is not None and meta["state"] == "failed", "预算耗尽出口也落 meta"
    assert "budget_exhausted" in str(meta.get("error"))


def test_collect_disabled_switch(monkeypatch):
    monkeypatch.setattr(C, "article_enabled", lambda: False)
    db = _fake_db()
    out = C.collect_once(db=db, fetch_date=TODAY)
    assert out == {"ok": True, "fetchDate": TODAY, "source": C.SOURCE,
                   "skippedByBudget": [], "degraded": [], "skipped": True,
                   "reason": "disabled"}


def test_collect_detail_failure_degrades_not_blocks(monkeypatch):
    """单篇正文失败 → itemErrors 计数 + meta failed（下一槽拾取），其余条目照常落库。"""
    db = _fake_db()
    start, end = S.article_window_epochs(TODAY)
    rows = [_row(1, end - 3600, "早刊A"), _row(2, end - 7200, "早刊B")]
    monkeypatch.setattr(F, "fetch_column_list",
                        lambda *a, **kw: {"ok": True, "payload": _columns_payload()})
    monkeypatch.setattr(F, "fetch_column_articles",
                        lambda *a, **kw: {"ok": True, "payload": {"List": rows, "errcode": "0"}})

    def fake_detail(msg_id, tag=1):
        if str(msg_id) == "2":
            return {"ok": False, "error": "kpl_article: upstream_http_502"}
        return {"ok": True, "payload": _detail_payload(rows[0], "<p>正文A</p>")}
    monkeypatch.setattr(F, "fetch_article_detail", fake_detail)
    out = C.collect_once(db=db, fetch_date=TODAY)
    assert out["ok"] is False and out["itemErrors"] == 1 and out["written"] == 1
    assert out["degraded"] == [f"{C.SOURCE}:failed"]
    meta = S.get_meta(db, date=TODAY)
    assert meta["state"] == "failed" and "coverage_incomplete" in str(meta.get("error"))


def test_collect_second_attempt_picks_up_missing(monkeypatch):
    """首次 failed 后，第二槽在库去重只补缺，成功后 meta 转 ok。"""
    db = _fake_db()
    start, end = S.article_window_epochs(TODAY)
    rows = [_row(1, end - 3600, "早刊A")]
    monkeypatch.setattr(F, "fetch_column_list",
                        lambda *a, **kw: {"ok": True, "payload": _columns_payload()})
    monkeypatch.setattr(F, "fetch_column_articles",
                        lambda *a, **kw: {"ok": True, "payload": {"List": rows, "errcode": "0"}})
    state = {"fail": True}

    def fake_detail(msg_id, tag=1):
        if state["fail"]:
            return {"ok": False, "error": "kpl_article: upstream_unreachable"}
        return {"ok": True, "payload": _detail_payload(rows[0], "<p>正文A</p>")}
    monkeypatch.setattr(F, "fetch_article_detail", fake_detail)
    out1 = C.collect_once(db=db, fetch_date=TODAY)
    assert out1["ok"] is False and S.calls_recorded(db, TODAY) == 4  # 2 列表 + 2 详情(失败)
    state["fail"] = False
    out2 = C.collect_once(db=db, fetch_date=TODAY)
    assert out2["ok"] is True and out2["fetched"] == 1 and out2["written"] == 1
    assert S.get_meta(db, date=TODAY)["state"] == "ok"


def test_collect_column_not_found(monkeypatch):
    db = _fake_db()
    monkeypatch.setattr(F, "fetch_column_list",
                        lambda *a, **kw: {"ok": True,
                                          "payload": {"List": [{"ID": "1", "Name": "其他"}],
                                                      "errcode": "0"}})
    out = C.collect_once(db=db, fetch_date=TODAY)
    assert out["ok"] is False and "column_not_found" in str(out["error"]["message"])
    assert S.get_meta(db, date=TODAY)["state"] == "failed"


def test_collect_list_upstream_errcode_structured(monkeypatch):
    """errcode≠0 → fetch 信封 ok=False（_check_errcode 转译），meta failed 不伪造。"""
    db = _fake_db()
    monkeypatch.setattr(F, "fetch_column_list",
                        lambda *a, **kw: {"ok": False,
                                          "error": "kpl_article: kpl_errcode errorCode=7"})
    out = C.collect_once(db=db, fetch_date=TODAY)
    assert out["ok"] is False
    assert S.get_meta(db, date=TODAY)["state"] == "failed"


def test_collect_dry_run_is_read_only(monkeypatch):
    db = _fake_db()
    start, end = S.article_window_epochs(TODAY)
    rows = [_row(1, end - 3600, "早刊A")]
    monkeypatch.setattr(F, "fetch_column_list",
                        lambda *a, **kw: {"ok": True, "payload": _columns_payload()})
    monkeypatch.setattr(F, "fetch_column_articles",
                        lambda *a, **kw: {"ok": True, "payload": {"List": rows, "errcode": "0"}})
    monkeypatch.setattr(F, "fetch_article_detail",
                        lambda *a, **kw: {"ok": True,
                                          "payload": _detail_payload(rows[0], "<p>正文</p>")})
    out = C.collect_once(db=db, fetch_date=TODAY, dry_run=True)
    assert out["ok"] is True and out["written"] == 1
    assert not db["kpl_article"].docs, "dry-run 不写业务库"
    assert S.calls_recorded(db, TODAY) == 0 and S.get_meta(db, date=TODAY) is None


def test_cli_main_marker_and_exit_codes(monkeypatch, capsys):
    monkeypatch.setattr(C, "collect_once",
                        lambda **kw: {"ok": True, "fetchDate": TODAY, "state": "ok"})
    assert C.main(["--date", TODAY]) == 0
    first = capsys.readouterr().out
    assert THEME_COLLECT_RESULT_MARKER in first, "stdout 机读标记"
    monkeypatch.setattr(C, "collect_once",
                        lambda **kw: {"ok": False, "fetchDate": TODAY, "state": "failed"})
    assert C.main(["--date", TODAY]) == 1


# ── 复审补强（2026-11-30 代码审查 P2）：预算中途准入 / 退避重试成功 / 单发硬帽 /
#    09:26 边界 / 详情缺 CreateTime 回填 / 接线与护栏回归 ──────────────────

def test_collect_budget_admission_blocks_midway(monkeypatch):
    """预算中途准入：已用 6 → 列表+文章列表占满 8 → 正文首发被拦（总调用 ≤ 8）。"""
    db = _fake_db()
    start, end = S.article_window_epochs(TODAY)
    rows = [_row(1, end - 3600, "早刊A"), _row(2, end - 7200, "早刊B")]
    for _ in range(6):
        S.record_api_calls(db, TODAY, 1)
    calls = []

    def fake(fn, payload):
        def _inner(*a, **kw):
            calls.append(fn)
            return {"ok": True, "payload": payload}
        return _inner

    monkeypatch.setattr(F, "fetch_column_list", fake("list", _columns_payload()))
    monkeypatch.setattr(F, "fetch_column_articles",
                        fake("articles", {"List": rows, "errcode": "0"}))

    def _boom(*a, **kw):
        raise AssertionError("预算耗尽后正文首发必须被拦")
    monkeypatch.setattr(F, "fetch_article_detail", _boom)
    out = C.collect_once(db=db, fetch_date=TODAY)
    assert calls == ["list", "articles"], "两发后预算满 8，正文不发"
    assert out["ok"] is False and S.calls_recorded(db, TODAY) == 8
    assert out["itemErrors"] == 0, "预算中断不计条目失败（语义分流）"
    assert "detail_stopped:budget_exhausted" in str(S.get_meta(db, date=TODAY).get("error"))


def test_collect_retry_recovers_to_ok(monkeypatch):
    """正文首发失败 → 60s 退避（测试置 0）重试成功 → 该篇落库，state=ok。"""
    db = _fake_db()
    start, end = S.article_window_epochs(TODAY)
    rows = [_row(1, end - 3600, "早刊A")]
    monkeypatch.setattr(F, "fetch_column_list",
                        lambda *a, **kw: {"ok": True, "payload": _columns_payload()})
    monkeypatch.setattr(F, "fetch_column_articles",
                        lambda *a, **kw: {"ok": True, "payload": {"List": rows, "errcode": "0"}})
    seq = {"n": 0}

    def flaky_detail(msg_id, tag=1):
        seq["n"] += 1
        if seq["n"] == 1:
            return {"ok": False, "error": "kpl_article: upstream_unreachable"}
        return {"ok": True, "payload": _detail_payload(rows[0], "<p>正文A</p>")}
    monkeypatch.setattr(F, "fetch_article_detail", flaky_detail)
    out = C.collect_once(db=db, fetch_date=TODAY)
    assert out["ok"] is True and out["fetched"] == 1 and out["itemErrors"] == 0
    assert S.calls_recorded(db, TODAY) == 4, "列表2 + 详情首发1 + 重试1"
    assert S.get_meta(db, date=TODAY)["state"] == "ok"


def test_fetch_attempt_hard_cap_timeout():
    """单发 HTTP 硬帽：fn 超过 cap 未返回 → attempt_timeout 结构化失败，不拖死。"""
    import time as _time
    res = C._fetch_attempt(lambda: (_time.sleep(0.3), {"ok": True})[1], cap=0.02)
    assert res["ok"] is False and res["error"] == "kpl_article: attempt_timeout"


def test_window_half_open_excludes_exact_end():
    """恰 09:26:00 发布的条目不进半开窗口；09:25:59 进。"""
    db = _fake_db()
    start, end = S.article_window_epochs(TODAY)
    at_end = F.parse_column_articles(_list_payload(
        [_row(9, end, "恰好0926")]))["items"][0]
    just_before = F.parse_column_articles(_list_payload(
        [_row(8, end - 1, "0925差一秒")]))["items"][0]
    S.save_articles(db, fetch_date=TODAY, items=[at_end, just_before])
    got = S.get_article_window(db, start_epoch=start, end_epoch=end)
    assert [g["msgId"] for g in got] == ["8"], "恰 09:26:00 不含（$lt 半开）"


def test_detail_missing_createtime_backfilled_from_list_row(monkeypatch):
    """详情 Msg 缺 CreateTime（上游不一致）：以列表行为准回填身份字段，条目照常落库，
    不出现「落不了库还计成已覆盖」的伪装成功（复审 P2-2 回归）。"""
    db = _fake_db()
    start, end = S.article_window_epochs(TODAY)
    row = _row(1, end - 3600, "早刊A")
    monkeypatch.setattr(F, "fetch_column_list",
                        lambda *a, **kw: {"ok": True, "payload": _columns_payload()})
    monkeypatch.setattr(F, "fetch_column_articles",
                        lambda *a, **kw: {"ok": True, "payload": {"List": [row],
                                                                  "errcode": "0"}})
    bad_detail = {"Msg": {"ID": "1", "Title": "早刊A", "CreateTime": 0,
                          "Content": "<p>正文</p>"}, "errcode": "0"}
    monkeypatch.setattr(F, "fetch_article_detail",
                        lambda *a, **kw: {"ok": True, "payload": bad_detail})
    out = C.collect_once(db=db, fetch_date=TODAY)
    assert out["ok"] is True and out["written"] == 1 and out["itemErrors"] == 0
    saved = db["kpl_article"].docs[f"{TODAY}:1"]
    assert saved["createTime"] == row["CreateTime"] and saved["ctimeDate"] == TODAY


def test_wiring_include_article_sources_locked():
    """接线锁：竞价两 builder 与证据读口旧档重建必须传 include_article=True
    （参数被误删时本测试红；源码断言同槽位测试先例）。"""
    import inspect
    from backend.operations import auction_leader_label as ops
    src = inspect.getsource(ops)
    assert src.count("include_article=True") == 2, "个股/板块两 builder 各一处"
    from backend.api import hotlist_jev_auction_routes as routes
    assert "include_article=True" in inspect.getsource(routes)


def test_pytest_guard_blocks_real_fetch():
    """红线 7 护栏回归：pytest 进程内 + 生产 _post_form 未被替换 → 必须抛错。"""
    from backend.operations import kpl_article_fetch as F_mod
    monkey = __import__("pytest").MonkeyPatch()
    monkey.setenv("PYTEST_CURRENT_TEST", "tests::test_pytest_guard_blocks_real_fetch")
    try:
        with __import__("pytest").raises(RuntimeError):
            F_mod.fetch_column_list()
    finally:
        monkey.undo()
