# -*- coding: utf-8 -*-
"""竞价龙头 runner 测试（vA2 多源选股；零真实 jev / 零网络，AGENTS §1.2-7）。

锁定口径：dry-run 零调用零写入；无 --confirm-budget 实跑被预算护栏挡（SystemExit）；
幂等（ok 档不重烧）；三源（手动/直播/机会）并集人群 + 冻结档只含 auto 源；
手动补投/冻结外扩展；锚按主来源分桶（防 look-ahead）。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_leader_label as L
from backend.operations import auction_selection_sources as ASS
from tests.series_fake import FakeSeriesCol, seed_series_legacy

DATE = "2026-11-13"
# env 级 mock 前捕获真实现（_multi_source_setup 专项真链用例还原用）
_REAL_RESOLVE = L.ABM.resolve_leader_board


class _FakeLock:
    def release(self):
        pass


def _seed_series(db, legacy_doc):
    """kpl_bidding_series 2026-11-19 逐 tick 文档化：旧嵌入种子适配新形态。"""
    col = seed_series_legacy(FakeSeriesCol(), legacy_doc)
    db.cols["kpl_bidding_series"] = col
    return col


class FakeCol:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    def replace_one(self, flt, doc, upsert=False):
        self.docs[flt["_id"]] = dict(doc)

    def update_one(self, flt, update, upsert=False):
        d = self.docs.setdefault(flt["_id"], {"_id": flt["_id"]})
        d.update(update.get("$set") or {})

    def find(self, query=None, projection=None):
        out = []
        for d in self.docs.values():
            ok = True
            for k, v in (query or {}).items():
                val = d.get(k)
                if isinstance(v, dict):
                    # 评审 P2（2026-11-15）：补齐 run() 查询面算子（$lt/$regex 供
                    # trading_dates_before 日轴，$ne/$nin/$exists 供承接链）；
                    # 未知算子显式 raise（旧版静默放行会掩盖日期边界/look-ahead bug）
                    for op, ov in v.items():
                        if op == "$gt":
                            ok = ok and (val is not None and val > ov)
                        elif op == "$gte":
                            ok = ok and (val is not None and val >= ov)
                        elif op == "$lt":
                            ok = ok and (val is not None and val < ov)
                        elif op == "$lte":
                            ok = ok and (val is not None and val <= ov)
                        elif op == "$in":
                            ok = ok and val in ov
                        elif op == "$nin":
                            ok = ok and val not in ov
                        elif op == "$ne":
                            ok = ok and val != ov
                        elif op == "$exists":
                            ok = ok and ((k in d) == bool(ov))
                        elif op == "$regex":
                            ok = ok and (isinstance(val, str)
                                         and re.search(ov, val) is not None)
                        else:
                            raise NotImplementedError(
                                f"FakeCol 未支持的查询算子：{op}（补齐而非静默放行）")
                elif val != v:
                    ok = False
            if ok:
                out.append(dict(d))
        return out

    def find_one(self, query=None, projection=None, **kw):
        for d in self.docs.values():
            if all(d.get(k) == v for k, v in (query or {}).items()):
                return dict(d)
        return None

    def count_documents(self, query=None):
        return len(self.find(query))


class FakeDb:
    def __init__(self):
        self.cols: dict[str, FakeCol] = {}

    def __getitem__(self, name):
        return self.cols.setdefault(name, FakeCol())


def _push(db, stocks=None):
    db["kpl_live_daily"].docs[DATE] = {
        "_id": DATE, "items": [],
        "auctionPush": {"entries": [{"time": "09:15", "comment": "竞价看龙头：机器人中重科技",
                                     "stocks": [{"code": "603135", "name": "中重科技",
                                                 "pct": 3.0, "board": "机器人",
                                                 "boardRaw": "机器人"}]}],
                        "stocks": stocks or [{"code": "603135", "name": "中重科技",
                                              "pct": 3.0, "board": "机器人",
                                              "boardRaw": "机器人"}],
                        "parseState": {"entryN": 1, "unmatchedSegments": [],
                                       "unassignedCodes": []}}}


@pytest.fixture()
def env(monkeypatch):
    db = FakeDb()
    _push(db)
    monkeypatch.setattr(L, "_db", lambda: db)
    # review P2-2（2026-11-24）：假库非线程安全，夹具默认串行派发防 flaky；
    # 并发池专项用例自设覆盖
    monkeypatch.setenv(L._LABEL_CONCURRENCY_ENV, "1")
    # 离线护栏（review 2026-11-13f finding-3/4）：非补源专项用例默认窗外+假 basis，
    # 防止墙钟落在 09:25–09:30 或未 mock 时真连腾讯（qt/ifzq）；补源专项用例自行覆盖
    monkeypatch.setattr(L, "_in_auction_window", lambda: False)
    monkeypatch.setattr(L, "get_daban_prev_day_basis",
                        lambda date, codes: {"basis": {}, "missing": list(codes)})
    # MBL 审计直采已移交采集器槽，run 无审计线程无直采（零网络纪律结构性成立）
    # 试盘池门禁离线化（门禁专项用例自行还原真实现 + 种当日池档）：默认夹具无
    # 试盘池归档，真门禁会把全部 auto 人群判 unverifiable 全剔
    def _gate_offline(rows, pool, gated_ids=None):
        return rows, [], {"state": "ok", "poolN": len(rows), "frozenPresent": True,
                          "derivedRowN": 0, "reasons": [], "keptN": len(rows),
                          "excludedN": 0, "excluded": [],
                          "exemptSource": "manual_pick"}
    monkeypatch.setattr(L, "apply_trial_gate", _gate_offline)
    monkeypatch.setattr(L.digest, "build_theme_evidence_block",
                        lambda *a, **k: {"text": "题材证据块：测试", "state": {},
                                         "events": [], "news": []})
    monkeypatch.setattr(L, "collect_lhb_facts",
                        lambda date: {"ok": True, "groups": [], "stocks": []})
    monkeypatch.setattr(L, "apply_evidence_gate",
                        lambda answers, evidence, keys=None, prob_key=None: (
                            answers, {"applied": False}))
    calls = []

    def fake_dispatch(narrative, questions):
        calls.append((narrative, tuple(questions)))
        return {"fake": True}, 12

    def fake_parse(env_, ms, expected_keys=None):
        return {"ok": True, "model": "fake", "usage": {"input_tokens": 100, "output_tokens": 20},
                "answers": {k: {"choice": "mid_45_65" if k == "auction_leader_seal_today"
                                else ("hard_fact" if k == "leader_catalyst_hardness"
                                else ("steady_strong" if k == "auction_process_shape"
                                      else ("carry_strong" if k == "leader_carry_base"
                                            else "fermenting"))),
                                "confidence": 0.7,
                                "probabilities": {"mid_45_65": 0.6}}
                            for k in (expected_keys or ())}}

    monkeypatch.setattr(L, "_dispatch_jev", fake_dispatch)
    monkeypatch.setattr(L, "parse_jev_response", fake_parse)
    # 运行锁离线化（Redis 依赖不进单测；busy 语义专项用例自行覆盖）
    monkeypatch.setattr(L, "_acquire_run_lock", lambda: _FakeLock())
    # ABM 解析默认命中 T−1 分组（t1_group → ABM 口径 → 板块 doc 照建）
    monkeypatch.setattr(L.ABM, "resolve_leader_board",
                        lambda ctx, code, push_board, kpl=None, kpl_text=None: {
                            "board": push_board, "boardSource": "jiuyan_action_t1",
                            "pickedBy": "t1_group", "pushBoard": push_board,
                            "candidates": ([{"name": push_board, "n": 1}]
                                           if push_board else []),
                            "t1Final": True})
    return db, calls


def test_run_passes_prev_dates_to_registry_ctx(env, monkeypatch):
    """注册表上下文透传 run 已算好的交易日历（prev_dates）：受门禁源免重复日历查询，
    非默认 dataset 下与 run 的前一交易日同轴（不各自再查）。"""
    db, _calls = env
    seen = {}

    def _collect(db_, date, ctx=None, codes=None):
        seen["prev_dates"] = (ctx or {}).get("prev_dates")
        return [], {"manual_pick": {"state": "skipped_manual_only"}}

    monkeypatch.setattr(L, "trading_dates_before",
                        lambda db_, d, n, dataset_id=None: ["2026-11-11", "2026-11-12"])
    monkeypatch.setattr(L, "collect_population", _collect)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    assert seen["prev_dates"] == ["2026-11-11", "2026-11-12"]


def test_dry_run_zero_calls(env):
    db, calls = env
    res = L.run(DATE, dry_run=True)
    assert res["ok"] and res["dryRun"]
    assert calls == []
    assert db[L.COLLECTION].docs == {}
    assert db[L.SELECTION_FREEZE_COLLECTION].docs == {}   # dry_run 不冻结


def test_budget_guard_blocks_real_run(env):
    db, calls = env
    with pytest.raises(SystemExit):
        L.run(DATE)
    assert calls == []


def test_run_busy_returns_structured(env, monkeypatch):
    """跨进程互斥：抢锁失败 → {ok: False, busy: True, skippedReason: run_busy}
    （零调用零写，pick 路由/调度择机重入）。"""
    db, calls = env
    monkeypatch.setattr(L, "_acquire_run_lock", lambda: None)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] is False and res["busy"] is True
    assert res["skippedReason"] == "run_busy"
    assert calls == [] and db[L.COLLECTION].docs == {}


def test_run_lock_redis_error_fail_open(env, monkeypatch):
    """Redis 不可用 → 锁 fail-open（占位锁对象），晨跑不被阻断（非 busy）。"""
    db, calls = env
    import backend.market_proxy.redis_client as rc

    def boom(*a, **k):
        raise RuntimeError("no redis")

    monkeypatch.setattr(rc, "get_hotlist_redis_client", boom)
    # SystemExit = 越过锁进入预算护栏（未 busy 早退）
    with pytest.raises(SystemExit):
        L.run(DATE)


def test_frozen_full_day_run_backfills_picks(env, monkeypatch):
    """冻结命中全日跑收尾补投（pick 路由 pending 承接）：picks − 冻结人群
    → 注册表现算入列打标（不写冻结档，selection.manualPicks 披露）。"""
    db, calls = env
    rows = {"600100": _srow(jj_percent=7.0, pct0915=4.5)}
    gen = _multi_source_setup(monkeypatch, db, rows, {"机器人": ["600100"]})
    next(gen)
    try:
        L.run(DATE, confirm_budget=True)   # 首跑：直播 603135 冻结
        assert [r["code"] for r in db[L.SELECTION_FREEZE_COLLECTION].docs[DATE]["rows"]] == ["603135"]
        # 晨跑后用户 pick（路由 pending 场景残留名单），直播源次日缺席重试
        ASS.add_picks(db, DATE, [{"code": "600100", "name": "手动股"}])
        db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
        db["kpl_live_daily"].docs[DATE]["auctionPush"]["entries"] = []
        n = len(calls)
        res = L.run(DATE, confirm_budget=True)
        assert res["ok"] and "skippedReason" not in res
        assert res["selection"]["selectionFrozen"] is True
        assert res["selection"]["manualPicks"] == ["600100"]
        d = db[L.COLLECTION].docs[f"{DATE}:600100"]
        assert d["selectionSources"] == ["manual_pick"] and d["status"] == "ok"
        assert len(calls) == n + 1   # 1 个股（600100）；机器人板块档 ok 不重判
        fz = db[L.SELECTION_FREEZE_COLLECTION].docs[DATE]
        assert [r["code"] for r in fz["rows"]] == ["603135"]   # 冻结档不扩写
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_selection_absent_fail_visible(env):
    """三注册源整缺席（直播空+机会无文+无 picks）→ skippedReason=selection_absent
    （零调用零写；缺席不冻结——瞬态缺档重试自愈）。"""
    db, calls = env
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["entries"] = []
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["skippedReason"] == "selection_absent"
    assert res["selectionFrozen"] is False
    assert res["sourceStates"]["auction_push"]["state"] == "absent"
    assert res["sourceStates"]["preopen_opportunity"]["reason"] == "no_articles_in_window"
    assert res["sourceStates"]["manual_pick"]["state"] == "skipped_manual_only"
    assert calls == []
    assert db[L.COLLECTION].docs == {}
    assert db[L.SELECTION_FREEZE_COLLECTION].docs == {}


def test_fire_writes_docs_and_idempotent(env):
    db, calls = env
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["okCount"] == 2      # 1 板块 + 1 个股
    col = db[L.COLLECTION]
    leader = col.docs[f"{DATE}:603135"]
    sector = col.docs[f"{DATE}:board:机器人"]
    assert leader["docKind"] == "leader" and leader["status"] == "ok"
    assert leader["auctionSealToday"] == "mid_45_65"
    assert leader["questionSetVersion"] == "vA10"
    assert leader["outcomeSealedToday"] is None
    assert "竞价看龙头推送（09:15 试盘价）：" in leader["narrative"]
    assert sector["docKind"] == "sector"
    assert sector["themeSpeculationDepth"] == "fermenting"
    n = len(calls)
    res2 = L.run(DATE, confirm_budget=True)
    assert len(calls) == n                        # 幂等：ok 档不重烧
    assert res2["leaders"] == 0


def test_push_source_doc_fields(env):
    """直播源 doc：selectionSources=[auction_push]、primarySource、pushBoard、
    sourcePayload（推送 pct）、realtimePct=推送芯片 pct、入选来源叙事行。"""
    db, calls = env
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    d = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert d["selectionSources"] == ["auction_push"]
    assert d["primarySource"] == "auction_push"
    assert d["pushBoard"] == "机器人"
    assert d["sourcePayload"]["auction_push"]["pct"] == 3.0
    assert d["realtimePct"] == 3.0
    assert "入选来源：直播" in d["narrative"]
    assert res["selection"]["sources"] == {"auction_push": 1}


def test_opportunity_source_population(env):
    """机会源人群：窗内文章锚点股入人群；机会行（标题/时点/题材/说明）与
    「机会概念」口径桥入叙事；opportunityBoard 落库。"""
    db, calls = env
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["entries"] = []
    _seed_article(db, code="600520", name="机会股", concept="算力",
                  title="盘前催化汇总", hhmm="08:31")
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    assert res["selection"]["sources"] == {"preopen_opportunity": 1}
    d = db[L.COLLECTION].docs[f"{DATE}:600520"]
    assert d["selectionSources"] == ["preopen_opportunity"]
    assert d["primarySource"] == "preopen_opportunity"
    assert d["opportunityBoard"] == "算力"
    assert d["board"] == "算力"   # ABM mock：板籍=线索概念（T−1 mock 回推）
    assert d["sourcePayload"]["preopen_opportunity"]["title"] == "盘前催化汇总"
    assert "入选来源：机会" in d["narrative"]
    assert "盘前机会早知道：《盘前催化汇总》（08:31）【算力】" in d["narrative"]
    assert "原文要点：测试说明文本" in d["narrative"]


def test_multi_source_union_priority_and_payloads(env):
    """同股多源命中：selectionSources 按登记序（直播＞机会）、primarySource=直播、
    逐源 hints/payloads 分键；不同源股并集共存。"""
    db, calls = env
    _push(db, stocks=[{"code": "603135", "name": "中重科技", "pct": 3.0,
                       "board": "机器人", "boardRaw": "机器人"}])
    _seed_article(db, code="603135", name="中重科技", concept="机器人", msg_id="a1")
    _seed_article(db, code="600520", name="机会股", concept="算力", msg_id="a2")
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    assert res["selection"]["sources"] == {"auction_push": 1, "preopen_opportunity": 2}
    d = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert d["selectionSources"] == ["auction_push", "preopen_opportunity"]
    assert d["primarySource"] == "auction_push"
    assert "入选来源：直播、机会" in d["narrative"]
    assert f"{DATE}:600520" in db[L.COLLECTION].docs


def test_manual_pick_population_and_freeze_auto_only(env, monkeypatch):
    """手动源：picks×试盘行入人群即时打标（selectionSources=[manual_pick]，
    试盘板块=线索、last_amount 透传）；冻结档只含 auto 源人群（manual 不入冻结），
    selection.manualPicks 披露补投名单。"""
    db, calls = env
    rows = {"600100": _srow(jj_percent=7.0, pct0915=4.5)}
    gen = _multi_source_setup(monkeypatch, db, rows, {"机器人": ["600100"]})
    next(gen)
    try:
        ASS.add_picks(db, DATE, [{"code": "600100", "name": "手动股"}])
        db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
        db["kpl_live_daily"].docs[DATE]["auctionPush"]["entries"] = []
        res = L.run(DATE, confirm_budget=True)
        assert res["ok"]
        assert res["selection"]["manualPicks"] == ["600100"]
        d = db[L.COLLECTION].docs[f"{DATE}:600100"]
        assert d["selectionSources"] == ["manual_pick"]
        assert d["primarySource"] == "manual_pick"
        assert d["board"] == "机器人"
        assert "入选来源：手动" in d["narrative"]
        assert "竞价试盘" in d["narrative"]   # 手动股有试盘行 → 试盘行入叙事
        assert d["trialStrength"]["lastAmount"] == 2e7
        # 冻结档只含 auto 人群：本例 auto 零入选 → 不冻结（手动名单独立单写者）
        assert db[L.SELECTION_FREEZE_COLLECTION].docs == {}
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_manual_and_auto_freeze_snapshot(env, monkeypatch):
    """auto+manual 混合日：冻结 rows 只含 auto 股，manual 股照常打标不入冻结。"""
    db, calls = env
    rows = {"600100": _srow(jj_percent=7.0, pct0915=4.5)}
    gen = _multi_source_setup(monkeypatch, db, rows, {"机器人": ["600100"]})
    next(gen)
    try:
        ASS.add_picks(db, DATE, [{"code": "600100", "name": "手动股"}])
        res = L.run(DATE, confirm_budget=True)   # push 603135 + manual 600100
        assert res["ok"]
        assert res["selection"]["manualPicks"] == ["600100"]
        fz = db[L.SELECTION_FREEZE_COLLECTION].docs[DATE]
        assert [r["code"] for r in fz["rows"]] == ["603135"]   # 只含 auto
        assert fz["selection"]["manualPicks"] == ["600100"]    # 补投名单随冻结披露
        assert db[L.COLLECTION].docs[f"{DATE}:600100"]["status"] == "ok"
        assert db[L.COLLECTION].docs[f"{DATE}:603135"]["status"] == "ok"
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_codes_extends_frozen_population(env):
    """冻结外 code（codes 请求）：注册表按 codes 现算补入打标（不写冻结档，
    selection.extendedCodes 披露）。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)   # 首跑冻结=[603135]
    n = len(calls)
    _push(db, stocks=[{"code": "603135", "name": "中重科技", "pct": 3.0,
                       "board": "机器人", "boardRaw": "机器人"},
                      {"code": "600100", "name": "新推送股", "pct": 5.0,
                       "board": "机器人", "boardRaw": "机器人"}])
    res = L.run(DATE, confirm_budget=True, codes={"600100"})
    assert res["ok"] and "skippedReason" not in res
    assert res["selection"]["extendedCodes"] == ["600100"]
    d = db[L.COLLECTION].docs[f"{DATE}:600100"]
    assert d["selectionSources"] == ["auction_push"] and d["status"] == "ok"
    assert len(calls) == n + 1   # 1 个股（600100）；机器人板块 ok 档不重判
    fz = db[L.SELECTION_FREEZE_COLLECTION].docs[DATE]
    assert [r["code"] for r in fz["rows"]] == ["603135"]   # 冻结档不扩写


def test_codes_outside_all_sources_no_refire(env):
    """codes 全源未命中：no_leaders skip（forcedOutsideSelection 披露，零调用）。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    n = len(calls)
    res = L.run(DATE, confirm_budget=True, force=True, codes={"999999"})
    assert res["ok"] and res["skippedReason"] == "no_leaders"
    assert res["forcedOutsideSelection"] == ["999999"]
    assert len(calls) == n


def test_frozen_rerun_does_not_recompute_population(env, monkeypatch):
    """盘后重跑人群取冻结档快照（板籍/来源/载荷原样），注册表不重算——盘后终值
    数据不进人群（000158 案）。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)   # 首跑冻结人群=[603135]
    assert db[L.SELECTION_FREEZE_COLLECTION].docs[DATE]["rows"]

    def _boom(db_, date, ctx=None, codes=None):
        raise ValueError("frozen rerun must not recompute population")

    monkeypatch.setattr(L, "collect_population", _boom)
    res = L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    assert res["ok"] and res["selection"]["selectionFrozen"] is True


def test_single_code_force_rerun(env):
    """单股重跑（2026-11-30 板块档保护）：仅个股档 1 次调用；ok 板块档不重判
    不覆写（判答注入读既有档），板块叙事原样。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    before = db[L.COLLECTION].docs[f"{DATE}:603135"]["computedAt"]
    sector_narrative = db[L.COLLECTION].docs[f"{DATE}:board:机器人"]["narrative"]
    n = len(calls)
    import time as _t
    _t.sleep(0.005)   # computedAt 毫秒位防同毫秒误报
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    assert len(calls) == n + 1
    assert db[L.COLLECTION].docs[f"{DATE}:603135"]["computedAt"] != before
    assert db[L.COLLECTION].docs[f"{DATE}:board:机器人"]["narrative"] == sector_narrative


def test_force_rerun_archives_overwritten_doc(env, monkeypatch, tmp_path):
    """重跑覆盖前旧档必归档（2026-11-21 修复：11-20 晨间原版被覆盖不可审计事故）。

    首跑无旧档不归档；force 重跑 leader 旧档进 data/backups JSONL（ok 板块档
    不重判无覆写），含旧 computedAt/narrative 全文；库内新档照常覆写。"""
    import json as _json
    db, calls = env
    arc = tmp_path / "arc"
    monkeypatch.setattr(L, "OVERWRITE_ARCHIVE_DIR", arc)
    L.run(DATE, confirm_budget=True)
    assert not arc.exists() or not list(arc.glob("*.jsonl")), "首跑无旧档不归档"
    old_leader = dict(db[L.COLLECTION].docs[f"{DATE}:603135"])
    import time as _t
    _t.sleep(0.005)
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    files = list(arc.glob("*.jsonl"))
    assert len(files) == 1 and files[0].name == f"{DATE}.jsonl"
    lines = [_json.loads(ln) for ln in files[0].read_text(encoding="utf-8").splitlines()]
    by_id = {l["doc"]["_id"]: l["doc"] for l in lines}
    assert by_id[f"{DATE}:603135"]["computedAt"] == old_leader["computedAt"]
    assert by_id[f"{DATE}:603135"]["narrative"] == old_leader["narrative"]
    assert all(l.get("collection") == L.COLLECTION for l in lines)
    assert db[L.COLLECTION].docs[f"{DATE}:603135"]["computedAt"] != old_leader["computedAt"]


def test_archive_failure_does_not_block_labeling(env, monkeypatch, tmp_path):
    """归档失败（磁盘/权限）不阻塞打标，logger.exception 留痕（fail-visible advisory）。"""
    db, calls = env
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(L, "OVERWRITE_ARCHIVE_DIR", blocker / "sub")
    L.run(DATE, confirm_budget=True)
    import time as _t
    _t.sleep(0.005)
    res = L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    assert res["ok"] and res["okCount"] == 1, "归档失败不得连带阻断打标链路"


def test_base_rate_anchor_lookahead_safe(env):
    db, calls = env
    col = db[L.COLLECTION]
    col.docs["2026-11-13:600001"] = {
        "_id": "2026-11-13:600001", "tradingDate": "2026-11-13", "docKind": "leader",
        "status": "ok", "sampleOrigin": "live", "outcomeSealedToday": True,
        "selectionSources": ["auction_trial_strength"]}
    col.docs["2026-11-14:600002"] = {
        "_id": "2026-11-14:600002", "tradingDate": "2026-11-14", "docKind": "leader",
        "status": "ok", "sampleOrigin": "live", "outcomeSealedToday": True,
        "selectionSources": ["auction_trial_strength"]}
    stats = L.auction_seal_base_rate(db, before="2026-11-14")
    assert stats["n"] == 1                        # 当日及以后结算不得入锚（防 look-ahead）
    res = L.run(DATE, dry_run=True)
    assert res["ok"]


def test_base_rate_anchor_bucket_filter(env):
    """锚按主来源分桶（多源选股预登记）：bucket 给出时只计该主来源已结算档；
    None=合并全人群。"""
    db, calls = env
    col = db[L.COLLECTION]
    base = {"tradingDate": "2026-11-13", "docKind": "leader", "status": "ok",
            "sampleOrigin": "live", "outcomeSealedToday": True}
    col.docs["2026-11-13:600001"] = {**base, "_id": "2026-11-13:600001",
                                     "selectionSources": ["auction_push"]}
    col.docs["2026-11-13:600002"] = {**base, "_id": "2026-11-13:600002",
                                     "selectionSources": ["preopen_opportunity"]}
    col.docs["2026-11-13:600003"] = {**base, "_id": "2026-11-13:600003",
                                     "selectionSources": ["auction_trial_strength"]}
    col.docs["2026-11-13:600004"] = {**base, "_id": "2026-11-13:600004"}   # vA1 旧档缺源→push 桶
    assert L.auction_seal_base_rate(db, before="2026-11-14")["n"] == 4
    assert L.auction_seal_base_rate(db, before="2026-11-14",
                                    bucket="auction_push")["n"] == 2
    assert L.auction_seal_base_rate(db, before="2026-11-14",
                                    bucket="preopen_opportunity")["n"] == 1
    assert L.auction_seal_base_rate(db, before="2026-11-14",
                                    bucket="manual_pick") is None
    from backend.analysis.hotlist import auction_leader_ammo as AL
    ln = AL.auction_base_rate_line({"n": 4, "rate": 50.0, "start": "2026-11-13",
                                    "end": "2026-11-13"}, bucket_badge="直播")
    assert ln.startswith("竞价封板基础率（直播入选）")
    assert AL.auction_base_rate_line({"n": 4, "rate": 50.0, "start": "x", "end": "y"}).startswith(
        "竞价封板基础率：")


def test_leader_anchor_line_absent_without_settled_bucket(env):
    """手动/机会源起步无同源已结算样本 → 锚行整行缺席（封板题置信度≤0.6 承接），
    合并锚在场也不混入个股档（按主来源分别算）。"""
    db, calls = env
    col = db[L.COLLECTION]
    col.docs["2026-11-12:600001"] = {
        "_id": "2026-11-12:600001", "tradingDate": "2026-11-12", "docKind": "leader",
        "status": "ok", "sampleOrigin": "live", "outcomeSealedToday": True,
        "selectionSources": ["auction_push"]}
    _seed_article(db, code="600520", name="机会股", concept="算力")
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["entries"] = []
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    d = db[L.COLLECTION].docs[f"{DATE}:600520"]
    assert "竞价封板基础率" not in d["narrative"]   # 机会桶无已结算样本 → 锚缺席


def _load_eval_module():
    import importlib.util
    p = Path(__file__).resolve().parents[2] / "scripts" / "auction_leader_pilot_eval.py"
    spec = importlib.util.spec_from_file_location("auction_leader_pilot_eval", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_settle_writes_outcome_from_pool(monkeypatch):
    """结算单源=auction_leader_settle（2026-11-30 拆解 16:10 绑定后）；双源一致
    → cross 留痕 True，outcome 来源=pool 权威口径。"""
    from backend.operations import auction_leader_settle as SL
    db = FakeDb()
    db[SL.COLLECTION].docs[f"{DATE}:603135"] = {
        "_id": f"{DATE}:603135", "tradingDate": DATE, "docKind": "leader",
        "code": "603135", "outcomeSealedToday": None}
    monkeypatch.setattr(SL, "sealed_sets", lambda db_, date: ({"603135"}, {"603135"}))
    res = SL.write_outcome(db, DATE)
    assert res["settled"] == 1 and res["crossMismatch"] == 0
    doc = db[SL.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["outcomeSealedToday"] is True and doc["outcomeSource"] == "daban_pool"
    assert doc["outcomeCross"] is True


def test_push_fetch_failure_degrades_push_only(env, monkeypatch):
    """直播取数失败：推送行缺席 + 直播源人群缺席；其余源照跑（不阻断不伪装）。"""
    db, calls = env
    _seed_article(db, code="600520", name="机会股", concept="算力")
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["entries"] = []
    monkeypatch.setattr(L, "roster_for", lambda db, date, fetch_missing=True: (
        None, {"pushState": "fetch_failed", "reason": "fetch_failed: boom"}))
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and "skippedReason" not in res
    assert db[L.COLLECTION].docs[f"{DATE}:600520"]["status"] == "ok"
    assert f"{DATE}:603135" not in db[L.COLLECTION].docs


def test_sealed_prev_caliber():
    """review major-3：broken 炸板≠封板；健康查无此股=False；degraded=None。
    2026-11-13f：pool_empty 亦归 None（降级不得事实化成「昨日未封板」，用户裁决）。"""
    healthy = {"items": {"600001": {"item": {"pool_state": "sealed"}},
                         "600002": {"item": {"pool_state": "broken"}}}, "degraded": None}
    assert L._sealed_prev(healthy, healthy["items"]["600001"]) is True
    assert L._sealed_prev(healthy, healthy["items"]["600002"]) is False
    assert L._sealed_prev(healthy, {}) is False
    assert L._sealed_prev({"items": {}, "degraded": "pool_empty"}, {}) is None
    assert L._sealed_prev({"items": {}, "degraded": "no_archive"}, {}) is None


def test_gate_forces_seal_probabilities(env, monkeypatch):
    """vA8 门控收窄后：强制机制落在催化硬度题（choice=insufficient + gate 元数据
    不失真）；封板题不再强制（模型原档与概率分布原样保留）。"""
    db, calls = env
    from backend.analysis.hotlist.theme_leader_ammo import apply_evidence_gate as real_gate
    monkeypatch.setattr(L, "apply_evidence_gate", real_gate)
    monkeypatch.setattr(L.digest, "build_theme_evidence_block",
                        lambda *a, **k: {"text": "题材证据块：测试", "state": {},
                                         "events": [], "news": [],
                                         "evidenceMissing": True,
                                         "evidenceMissingReason": "corpus_not_collected"})
    L.run(DATE, confirm_budget=True)
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    hard = doc["answers"]["leader_catalyst_hardness"]
    assert hard["choice"] == "insufficient" and hard["confidence"] == 1.0
    assert hard["gateReason"] == "corpus_not_collected"
    assert doc["gate"]["forcedKeys"] == ["leader_catalyst_hardness"]
    # gate 元数据 modelChoice = 概率题（封板）被门前的原答（apply_evidence_gate 共享语义）
    assert doc["gate"]["modelChoice"] == "mid_45_65"
    # 封板题不再强制：模型原档与概率分布保留，不写 insufficient 分布
    seal = doc["answers"]["auction_leader_seal_today"]
    assert seal["choice"] == "mid_45_65"
    assert seal["probabilities"] == {"mid_45_65": 0.6}
    assert doc["auctionSealProbabilities"] == {"mid_45_65": 0.6}
    assert doc["leaderCatalystHardness"] == "insufficient"


def test_sample_origin_auto_backfill_for_history(env):
    """review minor：历史日补跑默认 backfill（防混入 live 锚人群）；当日 live。
    日期无关化（2026-11-14）：当日取墙钟今天，历史日用固定过去日 DATE。"""
    import copy
    import time as _t
    db, calls = env
    today = _t.strftime("%Y-%m-%d")
    assert today != DATE   # DATE 为固定历史日
    db["kpl_live_daily"].docs[today] = {
        **copy.deepcopy(db["kpl_live_daily"].docs[DATE]), "_id": today}
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    assert db[L.COLLECTION].docs[f"{DATE}:603135"]["sampleOrigin"] == "backfill"
    L.run(today, confirm_budget=True)
    assert db[L.COLLECTION].docs[f"{today}:603135"]["sampleOrigin"] == "live"


def test_codes_selfheal_degraded_sector(env):
    """review nit：龙头全 ok + 板块 degraded 时 --codes 不带 force 也自愈板块档。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    col.docs[f"{DATE}:board:机器人"]["status"] = "degraded"
    n = len(calls)
    L.run(DATE, confirm_budget=True, codes={"603135"})
    assert col.docs[f"{DATE}:board:机器人"]["status"] == "ok"
    assert len(calls) == n + 1


def test_board_mapping_t1_group_bridge_priority(env, monkeypatch):
    """2026-11-13 用户裁决（二次修订）：板籍=T−1 涨停分组优先（ABM 同口径），
    多归属推送桥优先于组大小。"""
    db, calls = env
    monkeypatch.setattr(L.ABM, "resolve_leader_board", _REAL_RESOLVE)
    monkeypatch.setattr(L, "trading_dates_before", lambda *a, **k: ["2026-11-11", "2026-11-12"])
    db["jiuyan_action"].docs["2026-11-12:final"] = {
        "_id": "2026-11-12:final",
        "fields": [{"name": "机器人", "stocks": [{"code": "603135"}, {"code": "600001"}]},
                   {"name": "大消费", "stocks": [{"code": "603135"}]}]}
    L.run(DATE, confirm_budget=True)
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["board"] == "机器人" and doc["pushBoard"] == "机器人"
    assert doc["boardSource"] == "jiuyan_action_t1"
    assert doc["boardMapping"]["pickedBy"] == "push_bridge"   # 推送桥优先于组大小
    assert doc["boardMapping"]["t1Date"] == "2026-11-12"
    assert "板块归属：机器人" in doc["narrative"]
    sec = db[L.COLLECTION].docs[f"{DATE}:board:机器人"]
    assert sec["boardSources"] == ["jiuyan_action_t1"]
    assert sec["segmentRows"][0]["code"] == "603135"


def test_board_mapping_t1_missing_fallback(env, monkeypatch):
    """T−1 final 缺席 → 回退推送概念 + pickedBy=t1_final_missing 留痕（不伪造）。"""
    db, calls = env
    monkeypatch.setattr(L.ABM, "resolve_leader_board", _REAL_RESOLVE)
    monkeypatch.setattr(L, "trading_dates_before", lambda *a, **k: ["2026-11-11", "2026-11-12"])
    L.run(DATE, confirm_budget=True)
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["board"] == "机器人" and doc["boardSource"] == "push_concept"
    assert doc["boardMapping"]["pickedBy"] == "t1_final_missing"
    assert doc["boardMapping"]["t1Final"] is False
    # 板块覆盖不分口径：推送概念板名同建板块档，判答注入
    assert doc["sectorJudgmentState"] == "injected"
    assert db[L.COLLECTION].docs[f"{DATE}:board:机器人"]["docKind"] == "sector"


def test_bid_six_fields_with_ratio(env, monkeypatch):
    """竞价六件套入叙事（2026-11-13 用户裁决）：六字段 + 竞昨比派生 + 无占位噪声。"""
    db, calls = env
    db["kpl_daban_pool"].docs[DATE] = {
        "_id": DATE, "date": DATE, "bid_empty": False,
        "bid_items": [{"stock_id": "603135", "name": "中重科技",
                       "bidding_pct": 10.0, "bidding_net": 1e6,
                       "bidding_turnover": 1.0, "bidding_amount": 11e6,
                       "zt_buy_amount": 5e6}]}
    # 撮合涨幅单主链：竞价涨幅只认撮合终值档（池档快照列仅留痕）
    db["kpl_auction_matched"].docs[DATE] = {
        "_id": DATE, "rows": {"603135": {"pct": 10.0}}}
    monkeypatch.setattr(L, "get_daban_prev_day_basis", lambda date, codes: {
        "ok": True, "date": date,
        "basis": {"603135": {"prev_close": 10.0, "prev_volume_shou": 20000.0}},
        "missing": []})
    L.run(DATE, confirm_budget=True)
    n = db[L.COLLECTION].docs[f"{DATE}:603135"]["narrative"]
    # 竞昨比 = (11e6/(10*1.1*100))/20000*100 = 50%
    assert "竞昨比 50.00%" in n and "涨停委买额 500.0万" in n
    assert "竞价涨幅 +10.00%" in n and "不可考" not in n
    cs = db[L.COLLECTION].docs[f"{DATE}:603135"]["corpusState"]
    assert cs["bidIn"] is True and cs["basisState"] == "ok"
    assert cs["matchedPctSrc"] == "mbl_terminal" and cs["matchedReady"] is True


def test_bid_supplement_tencent_in_window(env, monkeypatch):
    """A4d：竞价榜外码 09:25–09:30 窗内经腾讯补源入叙事；bidSource/bidSupplement
    留痕；窗内补源值是撮合涨幅终值第三来源（source=c，前两类缺席时出场）。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    monkeypatch.setattr(L, "get_auction_snapshot_tencent", lambda codes: {
        "ok": True, "items": {"603135": {"source": "tencent_auction",
                                         "bidding_pct": 10.0, "bidding_net": 1e6,
                                         "bidding_turnover": 1.0,
                                         "bidding_amount": 11e6,
                                         "zt_buy_amount": 5e6}},
        "missing": []})
    L.run(DATE, confirm_budget=True)
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert "竞昨比" in doc["narrative"] or "竞价涨幅 +10.00%" in doc["narrative"]
    cs = doc["corpusState"]
    assert cs["bidIn"] is True and cs["bidSource"] == "tencent_auction"
    assert cs["bidSupplement"] == "tencent_auction"
    assert cs["matchedPctSrc"] == "tencent_auction"
    assert doc["auctionPct"] == 10.0
    # 补源原始 item 落库（盘后不可重采；rebuild 恢复链原料）
    si = cs["bidSupplementItem"]
    assert si["source"] == "tencent_auction" and si["bidding_pct"] == 10.0 \
        and si["bidding_amount"] == 11e6


def test_bid_supplement_out_of_window_no_fake(env, monkeypatch):
    """窗外不补：榜外股竞价行整行缺席（不拿盘中最价冒充竞价）。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: False)
    L.run(DATE, confirm_budget=True)
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert "竞价（09:25 匹配价）：" not in doc["narrative"]
    cs = doc["corpusState"]
    assert cs["bidIn"] is False and cs["bidSupplement"] == "skipped_out_of_window"


def test_sealed_prev_pool_empty_not_factual():
    """review 2026-11-13f finding-1：pool_empty 降级态不得事实化成「昨日未封板」。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL
    assert L._sealed_prev({"degraded": "pool_empty", "items": {}}, {}) is None
    assert L._sealed_prev({"degraded": "fetch_failed:x", "items": {}}, {}) is None
    assert L._sealed_prev({}, {"item": {"pool_state": "sealed"}}) is True
    assert L._sealed_prev({}, {"item": {"pool_state": "sealed_not"}}) is False
    # 降级态下结构行只缺封板段（若有 streak 可算仍出行）
    ln = AL.auction_structure_line({"streak": 2, "sealedPrev": None}, prev_date="2026-11-12")
    assert ln is not None and "昨日封板" not in ln and "昨日未封板" not in ln and "连板 2 板" in ln


def test_auction_ladder_line_filters_uncomputable():
    """review 2026-11-13f finding-2：theme 共享梯队行的「不可算」段在竞价叙事剔除。"""
    from backend.analysis.hotlist.theme_leader_ammo import board_ladder_line
    # unknown>0 → 该段整段剔除
    row = {"ladderShape": {"first": 3, "two": 1, "threePlus": 1, "unknown": 2},
           "streak": 4, "secondStreak": 2}
    ln = L._auction_ladder_line(row, "2026-11-12")
    assert "不可算" not in ln and "另有" not in ln and "龙头 4 板" in ln
    # 次高缺位 → 仅保龙头段；unknown 缺省 0
    ln2 = L._auction_ladder_line({"ladderShape": {"first": 2, "two": 0, "threePlus": 0},
                                  "streak": 3, "secondStreak": None}, "2026-11-12")
    assert "不可算" not in ln2 and "龙头 3 板" in ln2
    # 龙头高度也缺 → 形态段仍在（纯事实）但无不可算；ladderShape 缺 → None
    ln3 = L._auction_ladder_line({"ladderShape": {"first": 1, "two": 0, "threePlus": 0}}, "2026-11-12")
    assert "不可算" not in ln3 and "首板 1 家" in ln3
    assert L._auction_ladder_line({"ladderShape": None}, "2026-11-12") is None
    assert L._auction_ladder_line(None, "2026-11-12") is None
    # 原共享函数保留「不可算」（theme 链裁决不动），仅竞价消费点过滤
    assert "不可算" in board_ladder_line({"ladderShape": {"first": 1, "two": 0, "threePlus": 0, "unknown": 1},
                                          "streak": None})


# ── 多源人群（2026-11-30 用户裁决：手动/直播/机会三源注册表） ─────────────


def test_max_leaders_truncates_union(env):
    """N5：max_leaders 截断对多源并集生效（直播 3 + 机会 1，其余记账 fail-visible）。"""
    db, calls = env
    _push(db, stocks=[{"code": f"60010{i}", "name": f"股{i}", "pct": 3.0,
                       "board": "机器人", "boardRaw": "机器人"} for i in range(3)])
    _seed_article(db, code="600520", name="机会股", concept="算力", msg_id="a9")
    res = L.run(DATE, confirm_budget=True, max_leaders=1)
    assert res["leaders"] == 1
    assert res["selection"]["unionN"] == 4


def test_evaluate_generation_breakdown():
    """vA2 B5：pilot eval 分代披露（跨代不可比，验收不得混算）。"""
    E = _load_eval_module()
    db = FakeDb()
    col = db[E.COLLECTION]
    col.docs[f"{DATE}:600001"] = {
        "_id": f"{DATE}:600001", "tradingDate": DATE, "docKind": "leader",
        "status": "ok", "questionSetVersion": "vA1",
        "auctionSealToday": "mid_45_65", "outcomeSealedToday": True}
    col.docs[f"{DATE}:600002"] = {
        "_id": f"{DATE}:600002", "tradingDate": DATE, "docKind": "leader",
        "status": "ok", "questionSetVersion": "vA2",
        "auctionSealToday": "high_ge65", "outcomeSealedToday": False}
    res = E.evaluate(db, DATE)
    assert res["settledDocs"] == 2
    assert res["byQuestionSetVersion"]["vA1"]["settledDocs"] == 1
    assert res["byQuestionSetVersion"]["vA2"]["buckets"]["high_ge65"]["sealedRate"] == 0.0


def test_auction_pct_from_matched_terminal_not_push(env):
    """撮合涨幅单主链：auctionPct=撮合终值档值（非推送 pct、非池档快照列来源）；
    realtimePct=推送芯片 pct（推送源载荷），两值严格分离；池档原值只留痕。"""
    db, calls = env
    # bid 通道日档：603135 竞价涨幅 5.5（≠推送 pct 3.0）；终值档同值
    db["kpl_daban_pool"].docs[DATE] = {
        "_id": DATE, "bid_date": DATE,
        "bid_items": [{"stock_id": "603135", "name": "中重科技",
                       "bidding_pct": 5.5, "pct": 3.0}]}
    db["kpl_auction_matched"].docs[DATE] = {
        "_id": DATE, "rows": {"603135": {"pct": 5.5}}}
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["matchedReady"] is True
    d603 = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert d603["auctionPct"] == 5.5        # 撮合终值（单主链）
    assert d603["realtimePct"] == 3.0       # 推送芯片 pct（推送源载荷）
    cs = d603["corpusState"]
    assert cs["matchedPctSrc"] == "mbl_terminal" and cs["bidLanePct"] == 5.5
    # 证据三徽章字段落库（复刻题材龙头事件列；env mock 证据块无 industry→None）
    assert "evidenceIndustry" in d603 and "evidenceBoardResolved" in d603
    assert "evidenceKwordTags" in d603


def test_sealed_prev_cross_matrix():
    """2026-11-14b P1：KPL 池=截断排序榜（11-12 漏 605255），缺席≠未封板。
    交叉源=sealed_and_info（韭研 final ∪ THS 炸板二分，题材链单一实现）。"""
    healthy = {"items": {"600001": {"item": {"pool_state": "sealed"}},
                         "600002": {"item": {"pool_state": "broken"}}}, "degraded": None}
    cross = {"sealed": {"600002", "600003"},
             "info": {"600002": {"zhaban": True}, "600003": {"time": "09:47:41"}},
             "state": "ok"}
    # 池命中 sealed → pool True（双源一致或池独证）
    assert L._sealed_prev_cross(healthy, healthy["items"]["600001"], cross, "600001") == (True, "pool")
    # 池命中 broken + 交叉证封板（TDX 回封）→ 冲突不伪造
    assert L._sealed_prev_cross(healthy, healthy["items"]["600002"], cross, "600002") == (
        None, "conflict_pool_broken_cross_sealed")
    # 池漏档 + 交叉证封板 → True（天普 11-12 形态）
    assert L._sealed_prev_cross(healthy, {}, cross, "600003") == (True, "jiuyan_ths")
    # 池漏档 + 交叉无触板记录 → 旧口径 False
    assert L._sealed_prev_cross(healthy, {}, cross, "600009") == (False, "pool")
    # 池漏档 + 交叉证炸板 → False
    cross_zb = {"sealed": set(), "info": {"600010": {"zhaban": True}}, "state": "ok"}
    assert L._sealed_prev_cross(healthy, {}, cross_zb, "600010") == (False, "jiuyan_ths_zhaban")
    # 交叉不可用（THS 缺）→ 旧口径 + pool_only 留痕
    assert L._sealed_prev_cross(healthy, {}, {"sealed": None, "info": {}, "state": "ths_missing"},
                                "600011") == (False, "pool_only")
    # 旧入口兼容：无交叉 → 行为不变
    assert L._sealed_prev(healthy, healthy["items"]["600001"]) is True
    assert L._sealed_prev(healthy, {}) is False


def test_build_one_pool_miss_cross_seals_structure(monkeypatch):
    """池漏档 + 交叉证封板 → 结构行出「昨日封板（首封 …）」（韭研时点补全），
    streak 由 jiuyan_streak_map 兜底；corpusState.prevPoolCross 留痕。"""
    monkeypatch.setattr(L.digest, "build_theme_evidence_block",
                        lambda *a, **k: {"text": "题材证据块：测试", "state": {}})
    row = {"code": "603135", "name": "中重科技", "board": "机器人", "pct": 3.0}
    cross = {"sealed": {"603135"}, "info": {"603135": {"time": "09:47:41"}}, "state": "ok"}
    built = L.build_one(
        None, DATE, "2026-11-12", row, t1_row=None,
        pool_prev={"items": {}, "degraded": None}, lanes={}, gene_corpus={},
        notice_corpus={}, heat_corpus={}, reason_corpus={}, lhb_facts=None,
        base_rate_stats=None, sector_judgment=None,
        board_codes=[row], prev_cross=cross, streak_map={"603135": 3})
    assert "昨日（2026-11-12）结构：连板 3 板，昨日封板（首封 09:47）" in built["narrative"]
    assert built["corpusState"]["prevPoolCross"] == "jiuyan_ths"


def test_build_one_prev_seal_quality_line_rendered(monkeypatch):
    """T−1 池档量价在场 → 昨日封板质量行出行，插在昨日结构行后；corpusState 留痕。"""
    monkeypatch.setattr(L.digest, "build_theme_evidence_block",
                        lambda *a, **k: {"text": "题材证据块：测试", "state": {}})
    row = {"code": "603135", "name": "中重科技", "board": "机器人", "pct": 3.0}
    prev_item = {"zt_tur": 1.12e8, "max_zt_tur": 1.80e8, "real_float": 51.1e8,
                 "real_turnover": 7.89, "main_net": 85992994.0,
                 "amount": 389290749.0, "zt_time": 1796176889.0,
                 "last_zt_time": 1796176889.0, "pool_state": "sealed"}
    built = L.build_one(
        None, DATE, "2026-11-12", row, t1_row=None,
        pool_prev={"items": {"603135": {"item": prev_item, "frameAt": "15:00"}},
                   "degraded": None}, lanes={}, gene_corpus={},
        notice_corpus={}, heat_corpus={}, reason_corpus={}, lhb_facts=None,
        base_rate_stats=None, sector_judgment=None,
        board_codes=[row], streak_map={})
    n = built["narrative"]
    assert "昨日封板质量（15:00）" in n
    assert "待判龙头 中重科技：封单 1.12亿=实际流通" in n
    assert "峰值封单 1.80亿（现为峰值 62%）" in n
    assert "实际换手 7.9%" in n and "成交额 3.89亿" in n and "主力净额 +0.86亿=成交额" in n
    assert built["corpusState"]["prevSealRendered"] is True
    assert n.index("昨日（2026-11-12）结构：") < n.index("昨日封板质量")


def test_build_one_prev_seal_quality_line_absent_when_no_pool_item(monkeypatch):
    """T−1 池档无该股（降级/不在池/断板候选）→ 整行缺席不占位。"""
    monkeypatch.setattr(L.digest, "build_theme_evidence_block",
                        lambda *a, **k: {"text": "题材证据块：测试", "state": {}})
    row = {"code": "603135", "name": "中重科技", "board": "机器人", "pct": 3.0}
    for pool_prev in ({"items": {}, "degraded": "no_archive"},
                      {"items": {}, "degraded": None}):
        built = L.build_one(
            None, DATE, "2026-11-12", row, t1_row=None,
            pool_prev=pool_prev, lanes={}, gene_corpus={},
            notice_corpus={}, heat_corpus={}, reason_corpus={}, lhb_facts=None,
            base_rate_stats=None, sector_judgment=None,
            board_codes=[row], streak_map={})
        assert "昨日封板质量" not in built["narrative"]
        assert built["corpusState"]["prevSealRendered"] is False


def test_frozen_rerun_reuses_morning_narrative(env):
    """2026-11-14b 〇：单只重跑（codes+force）复用晨间原件叙事（防盘后重跑用
    当日 final 重建注入 look-ahead）；判答仍重烧（1 调用），computedAt 真更新。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    # 模拟晨间跑落档时刻（is_morning_original 判据：当日 09:40 前）
    col.docs[f"{DATE}:603135"]["computedAt"] = f"{DATE}T09:26:00.000"
    original = col.docs[f"{DATE}:603135"]["narrative"]
    n = len(calls)
    import time as _t
    _t.sleep(0.005)
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    doc = col.docs[f"{DATE}:603135"]
    assert doc["corpusFrozen"] is True
    assert doc["narrative"] == original
    assert len(calls) == n + 1          # 冻结复用+判答重烧；ok 板块档不连带重判
    assert doc["sectorJudgmentState"] == "injected"


def test_frozen_rerun_keeps_morning_auction_pct(env):
    """补源股盘后 rerun 顶层竞价涨幅冻结保留：603080 案（2026-12-03）——窗外
    无腾讯补源，现算 auctionPct=None 覆写晨间 2.01 → 列表竞价涨幅列退化 '-'；
    冻结复用叙事时配套保留晨间顶层 auctionPct。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    d = col.docs[f"{DATE}:603135"]
    d["computedAt"] = f"{DATE}T09:26:00.000"
    d["auctionPct"] = 2.01
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    doc = col.docs[f"{DATE}:603135"]
    assert doc["corpusFrozen"] is True
    assert doc["auctionPct"] == 2.01


def test_frozen_rerun_carries_rebuild_marks(env):
    """冻结重跑（叙事原样复用）承接重建留痕四字段：被复用叙事可能已是盘后重建
    形态，其晨间原文与重建时间/原因不可随整档覆写丢失（旧档有键才承接）。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    d = col.docs[f"{DATE}:603135"]
    d["computedAt"] = f"{DATE}T09:26:00.000"
    d["narrativeMorning"] = "晨间叙事原文"
    d["bidLineMorning"] = "竞价（09:25 匹配价）：中重科技 竞价涨幅 +3.00%"
    d["rebuiltAt"] = f"{DATE}T20:54:00"
    d["rebuildReason"] = "trio_rebuild"
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    doc = col.docs[f"{DATE}:603135"]
    assert doc["corpusFrozen"] is True
    assert doc["narrativeMorning"] == "晨间叙事原文"
    assert doc["bidLineMorning"] == "竞价（09:25 匹配价）：中重科技 竞价涨幅 +3.00%"
    assert doc["rebuiltAt"] == f"{DATE}T20:54:00"
    assert doc["rebuildReason"] == "trio_rebuild"


def test_non_frozen_rerun_drops_rebuild_marks(env):
    """非冻结重跑（叙事从头重建，新档=模型所见）：重建留痕四字段不承接，
    随整档覆写消失。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    d = col.docs[f"{DATE}:603135"]
    d["computedAt"] = f"{DATE}T14:00:00.000"   # 非晨间原件 → 重跑走全量重建
    d["narrativeMorning"] = "晨间叙事原文"
    d["bidLineMorning"] = "竞价（09:25 匹配价）：中重科技"
    d["rebuiltAt"] = f"{DATE}T20:54:00"
    d["rebuildReason"] = "trio_rebuild"
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    doc = col.docs[f"{DATE}:603135"]
    assert doc["corpusFrozen"] is False
    for k in ("narrativeMorning", "bidLineMorning", "rebuiltAt", "rebuildReason"):
        assert k not in doc


def test_fresh_run_injects_sector_judgment(env):
    """2026-11-18 bug 修复（广百案审计）：首跑板块判答必须注入龙头叙事。
    此前 _label_one 不回写 built["answers"] → run() 收集恒 {} → 板块判定行
    全链悬空（sectorJudgmentState 恒 sector_missing）；重跑场景被 DB 预载+
    冻结叙事掩盖（旧测试只锁重跑），本测试锁首跑路径。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    doc = col.docs[f"{DATE}:603135"]
    sec = col.docs[f"{DATE}:board:机器人"]
    assert sec["status"] == "ok" and sec["answers"]
    assert doc["sectorJudgmentState"] == "injected"
    assert "板块判定：" in doc["narrative"]
    assert "炒作深度=" in doc["narrative"]


def test_build_one_drops_market_facts_and_wires_rank(monkeypatch):
    """2026-11-18a B1/B2：龙头叙事不出昨日盘面事实行（四题零消费+封板①禁
    整体行情调档）；热度排名行接线（身位题证据清单/Top3 例外此前悬空），
    与涨停原因同源 reason_corpus，零新采集；Top3 裸码名单不进叙事。"""
    monkeypatch.setattr(L.digest, "build_theme_evidence_block",
                        lambda *a, **k: {"text": "题材证据块：测试", "state": {}})
    row = {"code": "002187", "name": "广百股份", "board": "大消费", "pct": 9.91}
    reason_corpus = {"002187": {"zt": "零售；据2026年半年报，公司从事百货零售",
                                 "rank": 30, "rank_total": 5575,
                                 "rank_top": ["002242", "600715"]}}
    built = L.build_one(
        None, DATE, "2026-11-12", row, t1_row=None,
        pool_prev={"items": {}}, lanes={}, gene_corpus={},
        notice_corpus={}, heat_corpus={}, reason_corpus=reason_corpus,
        lhb_facts=None, base_rate_stats=None, sector_judgment=None,
        board_codes=[row])
    n = built["narrative"]
    assert "盘面事实" not in n, "B1：昨日盘面事实行退役（题材链 2026-11-17a 同款判例）"
    assert "热度排名：30/5575" in n, "B2：身位题证据清单点名行必须可达"
    assert "（Top3：" not in n
    assert n.index("涨停原因：") < n.index("热度排名：")


def test_trial_state_contract_pending_and_renderer_wiring(env, monkeypatch):
    """骨架合同：窗外默认跑 → trialState=skipped_out_of_window 且叙事无试盘行；
    逐源注册表状态随档落库（sourceStates）；build_one 直传载荷 → trialState=ok
    + 交叉留痕字段，叙事出试盘行。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["corpusState"]["trialState"] == {"state": "skipped_out_of_window"}
    assert "竞价试盘" not in doc["narrative"]
    # 选股源逐源状态随档落库（fail-visible 持久化，2026-11-16 复盘代办⑤同款纪律）
    assert doc["corpusState"]["sourceStates"]["auction_push"]["state"] == "ok"

    monkeypatch.setattr(L.digest, "build_theme_evidence_block",
                        lambda *a, **k: {"text": "题材证据块：测试", "state": {}})
    row = {"code": "603135", "name": "中重科技", "board": "机器人", "pct": 3.0}
    trial = {"source": "kpl_dingpan_type7", "fetchedAt": "2026-11-16T09:24:50",
             "prevPercentCross": "agree_3src", "row": {
                 "start_time": "09:15:01", "end_time": "09:18:13",
                 "first_amount": "756万", "jj_percent": 4.78}}
    built = L.build_one(
        None, DATE, "2026-11-13", row, t1_row=None,
        pool_prev={"items": {}, "degraded": None}, lanes={}, gene_corpus={},
        notice_corpus={}, heat_corpus={}, reason_corpus={}, lhb_facts=None,
        base_rate_stats=None, sector_judgment=None,
        board_codes=[row], trial=trial)
    assert built["corpusState"]["trialState"]["state"] == "ok"
    assert built["corpusState"]["trialState"]["prevPercentCross"] == "agree_3src"
    # 竞价行缺席 → 撮合涨幅由试盘行承载（09:25 撮合值，不挂窗末时点）；窗早于撮合结束
    assert "竞价试盘（09:15:01–09:18:13，撮合前离开试盘池）" in built["narrative"]
    assert "首开 756万" in built["narrative"]
    assert "撮合涨幅 +4.78%（09:25 匹配）" in built["narrative"]
    assert "时点" not in built["narrative"]


def test_run_wires_trial_in_window(env, monkeypatch):
    """官方序列试盘行 → 叙事出试盘行 + trialState=ok/derived（§7.17 单主链）；
    同板对比载荷随行落库（trialStrength.pct0925）。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    _rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                        "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                        "pct0915": -4.86, "jj_percent": -2.36, "jj_amount": 3_310_000.0}}
    _seed_series(db, _series_doc(DATE, _rows))
    _seed_matched(db, DATE, _rows)   # 单主链：终值=MBL 撮合终值档
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert "竞价试盘（09:15:00–09:25:00）：首开 211.6万" in doc["narrative"]
    assert "撮合涨幅 -2.36%（09:25 匹配）" in doc["narrative"]
    assert "离开试盘池" not in doc["narrative"]
    ts = doc["corpusState"]["trialState"]
    assert ts["state"] == "ok" and ts["source"] == "kpl_bidding_series_derived"
    assert ts["n_rows"] == 1
    # 同板试盘对比载荷（板内排位）：pct0925=MBL 撮合终值；lastAmount 供盘初观测面
    assert doc["trialStrength"]["pct0925"] == -2.36
    assert doc["trialStrength"]["lastAmount"] == 2_116_000.0


def test_b2_series_diff_anchor_and_board_bridge(env, monkeypatch):
    """过程事实行撮合锚单主链（终值来源试盘行为锚、映射缺席不出差段不补 0、
    池档快照列不回退）+ 板块归属口径桥（trialStrength.board/产业树名异名出轨）。"""
    db, calls = env
    monkeypatch.setattr(L.digest, "build_theme_evidence_block",
                        lambda *a, **k: {"text": "题材证据块：测试", "state": {},
                                         "industry": {"name": "国产算力芯片",
                                                      "matched": True}})
    from datetime import datetime, timedelta, timezone
    tz = timezone(timedelta(hours=8))

    def _ts(hm):
        h, m, s = (int(x) for x in hm.split(":"))
        return datetime.strptime(DATE, "%Y-%m-%d").replace(
            hour=h, minute=m, second=s, tzinfo=tz).timestamp()

    _seed_series(db, {"_id": DATE, "ticks": [
        {"ts": _ts("09:15:00"), "it": [{"s": "000889", "bidding_pct": 7.20,
                                        "zt_buy_amount": 2.0e7}]},
        {"ts": _ts("09:25:00"), "it": [{"s": "000889", "bidding_pct": 6.14,
                                        "zt_buy_amount": 2.0e7}]}]})
    row = {"code": "000889", "name": "中嘉博创", "board": "国产算力", "pct": 6.14}
    trial = {"source": "kpl_bidding_series_derived", "fetchedAt": "x",
             "prevPercentCross": None,
             "row": {"start_time": "09:15:00", "end_time": "09:25:00",
                     "first_amount": 1.0e7, "jj_percent": 4.0,
                     "jjSource": "mbl_terminal"}}
    lanes = {"bid": {"000889": {"bidding_pct": 6.14, "bidding_amount": 5.0e7}}}
    # ① 终值来源试盘行 jj_percent=4.0 为撮合锚 → 首帧 7.20 回落 3.20；
    #    竞价行「竞价涨幅」同写 4.00（单主链，快照列 6.14 只留痕）；桥双轨
    built = L.build_one(
        db, DATE, "2026-11-12", row, t1_row=None,
        pool_prev={"items": {}, "degraded": None}, lanes=lanes,
        gene_corpus={}, notice_corpus={}, heat_corpus={}, reason_corpus={},
        lhb_facts=None, base_rate_stats=None, sector_judgment=None,
        board_codes=[row], trial=trial,
        trial_strength={"board": "算力", "rank": 1, "pct0925": 6.14})
    n = built["narrative"]
    assert "首帧涨幅 7.20%" in n and "首帧→撮合回落 3.20 个百分点" in n
    assert "竞价涨幅 +4.00%" in n and "竞价涨幅 +6.14%" not in n
    assert "撮合涨幅 +4.00%（09:25 匹配）" not in n, "竞价行已出撮合值，试盘行不重复"
    assert built["corpusState"]["bidLanePct"] == 6.14
    assert built["corpusState"]["matchedPctSrc"] == "mbl_terminal"
    assert built["auctionBidPct"] == 4.0
    assert "板块归属：国产算力（试盘板块：算力；产业树：国产算力芯片）" in n
    # ② 映射缺席 → 段缺席不回退池档快照列：竞价行无「竞价涨幅」段、过程事实行
    #    无撮合差段（首帧 7.20 与末帧 6.14 过程观测照出）、快照列仅留痕
    built2 = L.build_one(
        db, DATE, "2026-11-12", row, t1_row=None,
        pool_prev={"items": {}, "degraded": None}, lanes=lanes,
        gene_corpus={}, notice_corpus={}, heat_corpus={}, reason_corpus={},
        lhb_facts=None, base_rate_stats=None, sector_judgment=None,
        board_codes=[row])
    n2 = built2["narrative"]
    assert "竞价涨幅" not in n2 and "首帧→撮合" not in n2
    assert "首帧涨幅 7.20%" in n2 and "末帧 6.14%" in n2
    cs2 = built2["corpusState"]
    assert cs2["matchedPctSrc"] is None and cs2["bidLanePct"] == 6.14
    assert built2["auctionBidPct"] is None
    assert "板块归属：国产算力（产业树：国产算力芯片）" in n2
    # ③ 无 bid 档且映射缺席 → 行缺席、无差段、不补 0
    built3 = L.build_one(
        db, DATE, "2026-11-12", row, t1_row=None,
        pool_prev={"items": {}, "degraded": None}, lanes={},
        gene_corpus={}, notice_corpus={}, heat_corpus={}, reason_corpus={},
        lhb_facts=None, base_rate_stats=None, sector_judgment=None,
        board_codes=[row])
    assert "首帧→撮合" not in built3["narrative"]
    assert built3["corpusState"]["matchedPctSrc"] is None


def test_build_one_matched_pcts_override_peers(env):
    """同板竞价对比的同伴竞价涨幅同走撮合终值单主链；映射缺席者只出名与额
    （池档快照列不回退、不整行缺席），映射缺席主股不出「竞价涨幅」段。"""
    db, calls = env
    leader = {"code": "600120", "name": "浙江东方", "board": "量子科技"}
    peer_a = {"code": "603232", "name": "格尔软件", "board": "量子科技"}
    peer_b = {"code": "300520", "name": "科大国创", "board": "量子科技"}
    lanes = {"bid": {c: {"bidding_pct": p, "bidding_amount": 2.0e7}
                     for c, p in (("600120", 5.26), ("603232", 9.99), ("300520", 12.45))}}
    built = L.build_one(
        db, DATE, "2026-11-12", leader, t1_row=None,
        pool_prev={"items": {}, "degraded": None}, lanes=lanes,
        gene_corpus={}, notice_corpus={}, heat_corpus={}, reason_corpus={},
        lhb_facts=None, base_rate_stats=None, sector_judgment=None,
        board_codes=[leader, peer_a, peer_b],
        matched_pcts={"603232": 9.61}, matched_srcs={"603232": "mbl_terminal"})
    n = built["narrative"]
    assert "浙江东方 竞价涨幅" not in n, "映射缺席主股不出竞价涨幅段（快照列不回退）"
    assert "格尔软件 +9.61% 额" in n and "格尔软件 +9.99%" not in n
    assert "科大国创 额 2000.0万" in n and "科大国创 +12.45%" not in n
    cs = built["corpusState"]
    assert cs["matchedPctSrc"] is None and cs["matchedReady"] is True
    assert built["auctionBidPct"] is None


def test_label_doc_stores_carry_base_and_shape_audit(env, monkeypatch):
    """落库：续板基础判答 + 形态判答原样保留；档位×形态方向审计在现行题集恒
    None（不按形态方向审计，历史代际档由读口回算）；偏离依据字段不再写；
    派发题序=两面证据题在前、封板档位在后。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    d = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert d["leaderCarryBase"] == "carry_strong"
    assert d["auctionProcessShape"] == "steady_strong"
    assert d["sealShapeMismatch"] is None, "现行题集不按形态方向审计"
    assert "sealDeviationBasis" not in d and "sealDeviationMismatch" not in d
    leader_q = next(q for narrative, q in calls if "待判龙头" in narrative)
    assert tuple(leader_q) == L.AUCTION_LEADER_QUESTIONS
    # 模型档位原样落库（即使判答为旧代际键，写侧不改判、审计字段如实判 None）
    def parse_high_weak(env_, ms, expected_keys=None):
        pick = {"auction_leader_seal_today": "high_ge65",
                "auction_process_shape": "weak_open",
                "leader_carry_base": "carry_weak"}
        return {"ok": True, "model": "fake", "usage": {},
                "answers": {k: {"choice": pick.get(k, "fermenting"), "confidence": 0.5}
                            for k in (expected_keys or ())}}
    monkeypatch.setattr(L, "parse_jev_response", parse_high_weak)
    db[L.COLLECTION].docs.clear()
    L.run(DATE, confirm_budget=True)
    d2 = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert d2["auctionSealToday"] == "high_ge65", "写侧只落库，不覆盖模型档位"
    assert d2["sealShapeMismatch"] is None
    assert d2["leaderCarryBase"] == "carry_weak"
    sec = db[L.COLLECTION].docs[f"{DATE}:board:机器人"]
    assert "leaderCarryBase" not in sec or sec["leaderCarryBase"] is None


def test_run_out_of_window_trial_skipped(env, monkeypatch):
    """窗外：零外呼（fetch 不被调）、试盘行缺席、trialState=skipped_out_of_window。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: False)
    L.run(DATE, confirm_budget=True)   # 官方序列派生纯库读：无任何外呼路径可触发
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert "竞价试盘" not in doc["narrative"]
    assert doc["corpusState"]["trialState"] == {"state": "skipped_out_of_window"}


def test_derive_error_does_not_block_population(env, monkeypatch):
    """试盘派生异常（对手动源宇宙/对比载荷原料）不阻断人群：其余源照跑，
    derive_failed 留痕。"""
    db, calls = env

    def boom(db_, date):
        raise RuntimeError("derive boom")

    monkeypatch.setattr(L, "derive_trial_rows_from_series", boom)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and "skippedReason" not in res
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["status"] == "ok"
    assert doc["corpusState"]["trialState"]["state"] == "derive_failed:RuntimeError"


def test_corpus_state_morning_flash_fields_persisted(env, monkeypatch):
    """2026-11-14 盘前催化增量 B/C：label 层合同——①两 builder 均以
    include_morning/include_flash=True 调 digest；②corpusState 透传
    morningState/morningDate/flashState/flashDate（个股+板块）；③语料无档 →
    missing（真实 digest 集成已由 digest 层测试+独立 FakeDb 直调锁定）。"""
    db, calls = env
    seen_kwargs: list[dict] = []

    def rich_stub(*a, **k):
        seen_kwargs.append(k)
        return {"text": "题材证据块：测试", "state": {}, "events": [], "news": [],
                "morningState": "missing", "morningDate": DATE,
                "flashState": "missing", "flashDate": DATE}
    monkeypatch.setattr(L.digest, "build_theme_evidence_block", rich_stub)
    L.run(DATE, confirm_budget=True)
    assert seen_kwargs, "label 必须调 digest"
    assert all(k.get("include_morning") is True and k.get("include_flash") is True
               for k in seen_kwargs), "两 builder 均传 True"
    cs = db[L.COLLECTION].docs[f"{DATE}:603135"]["corpusState"]
    assert cs["morningState"] == "missing" and cs["morningDate"] == DATE
    assert cs["flashState"] == "missing" and cs["flashDate"] == DATE
    sector = db[L.COLLECTION].docs[f"{DATE}:board:机器人"]
    assert sector["corpusState"]["morningState"] == "missing"
    assert sector["corpusState"]["flashState"] == "missing"


def test_build_one_wires_regulatory_line():
    """监管风险行（2026-11-15 预登记）：T−1 收盘档 reg_by_code 进晨间叙事；
    无档/无命中整行缺席 + regulatoryState 留痕。"""
    db = FakeDb()
    row = {"code": "605255", "name": "天普股份", "board": "机器人"}
    reg = {"byCode": {"605255": {
        "monitor_current": {"stock_id": "605255", "stock_name": "天普股份",
                            "start_date": "2026-11-13", "end_date": "2026-11-26"},
        "recent": [{"stock_id": "605255", "stock_name": "天普股份",
                    "abnormal_date": "2026-11-16", "suspended_flag": True,
                    "resume_date": "2026-11-19", "monitor_flag": True,
                    "triggered_flag": False, "period": None}]}},
        "laneOk": True, "reason": None, "states": {}}
    built = L.build_one(db, DATE, "2026-11-12", row, t1_row=None,
                        pool_prev={"items": {}}, lanes={}, gene_corpus={},
                        notice_corpus={}, heat_corpus={}, reason_corpus={},
                        lhb_facts=None,
                        base_rate_stats=None, sector_judgment=None,
                        board_codes=[row], reg_corpus=reg)
    n = built["narrative"]
    assert "监管风险：待判龙头 天普股份605255 重点监控(2026-11-13~2026-11-26)" in n
    assert "严重异动2026-11-16 停牌 预计复牌2026-11-19 重点监控" in n
    assert built["regulatoryState"]["hitCodes"] == ["605255"]
    # 无档 → 缺席 + 留痕
    built0 = L.build_one(db, DATE, "2026-11-12", row, t1_row=None,
                         pool_prev={"items": {}}, lanes={}, gene_corpus={},
                         notice_corpus={}, heat_corpus={}, reason_corpus={},
                         lhb_facts=None,
                         base_rate_stats=None, sector_judgment=None,
                         board_codes=[row],
                         reg_corpus={"byCode": {}, "laneOk": False,
                                     "reason": "no_archive", "states": {}})
    assert "监管风险" not in built0["narrative"]
    assert built0["regulatoryState"]["laneOk"] is False


def _build_lhb_fixture(peers):
    """build_one 直调夹具：待判龙头 605255 + 板内同伴 peers（自身不入 peers）。"""
    db = FakeDb()
    row = {"code": "605255", "name": "天普股份", "board": "机器人"}
    board_codes = [row] + [{"code": c, "name": n, "board": "机器人"}
                           for c, n in peers]
    return db, row, board_codes


def test_build_one_lhb_keeps_self_segment_folds_peers():
    """个股档龙虎榜行：只留待判龙头自身段，同伴上榜折计数（同伴条目非本股证据）。"""
    db, row, board_codes = _build_lhb_fixture(
        [("603232", "格尔软件"), ("300520", "科大国创"), ("600715", "上工申贝")])
    built = L.build_one(db, DATE, "2026-11-12", row, t1_row=None,
                        pool_prev={"items": {}}, lanes={}, gene_corpus={},
                        notice_corpus={}, heat_corpus={}, reason_corpus={},
                        base_rate_stats=None, sector_judgment=None,
                        board_codes=board_codes, reg_corpus=_REG_LANE_OK,
                        lhb_facts=_LHB_SELF_AND_PEERS)
    n = built["narrative"]
    assert "龙虎榜（2026-11-12 榜单）：待判龙头 天普股份（605255）：主力净额 0.86亿" in n
    assert "格尔软件" not in n and "科大国创" not in n, "同伴段不再逐只列数字"
    assert "；板内相关个股另 2 只上榜" in n
    cs = built["corpusState"]
    assert cs["lhbPeerOnBoardN"] == 2, "600715 不在榜不计入"
    assert cs["regulatoryPeerHitN"] == 0


def test_build_one_lhb_self_absent_verified_vs_unverifiable():
    """自身未上榜：双端点成功=验证后缺席写「未上榜」；端点失败只出计数不断言缺席。"""
    db, row, board_codes = _build_lhb_fixture([("603232", "格尔软件")])
    built = L.build_one(db, DATE, "2026-11-12", row, t1_row=None,
                        pool_prev={"items": {}}, lanes={}, gene_corpus={},
                        notice_corpus={}, heat_corpus={}, reason_corpus={},
                        base_rate_stats=None, sector_judgment=None,
                        board_codes=board_codes, reg_corpus=_REG_LANE_OK,
                        lhb_facts=_LHB_PEER_ONLY_VERIFIED)
    n = built["narrative"]
    assert "龙虎榜（2026-11-12 榜单）：待判龙头未上榜；板内相关个股 1 只上榜" in n
    assert "格尔软件" not in n
    assert built["corpusState"]["lhbPeerOnBoardN"] == 1
    # 端点失败（同伴仅席位榜命中）→ 只出计数
    seat_only = {"ok": False, "list_ok": False, "stock_ok": False, "degraded": True,
                 "reason": "stock_rows_fetch_failed", "stocks": [], "groups": [],
                 "stock_board": {"603232": {"name": "格尔软件", "buy_in": 2.4e8,
                                            "join_num": 3, "turnover": 12.5}},
                 "agency": {}}
    built2 = L.build_one(db, DATE, "2026-11-12", row, t1_row=None,
                         pool_prev={"items": {}}, lanes={}, gene_corpus={},
                         notice_corpus={}, heat_corpus={}, reason_corpus={},
                         base_rate_stats=None, sector_judgment=None,
                         board_codes=board_codes, reg_corpus=_REG_LANE_OK,
                         lhb_facts=seat_only)
    n2 = built2["narrative"]
    assert "板内相关个股 1 只上榜" in n2 and "待判龙头未上榜" not in n2
    assert built2["corpusState"]["lhbPeerOnBoardN"] == 1


def test_build_one_lhb_zero_hit_line_and_facts_none():
    """自身与同伴均未上榜 → 沿用共享行验证后缺席文案；facts=None → 整行缺席+计数 None。"""
    db, row, board_codes = _build_lhb_fixture([("603232", "格尔软件")])
    built = L.build_one(db, DATE, "2026-11-12", row, t1_row=None,
                        pool_prev={"items": {}}, lanes={}, gene_corpus={},
                        notice_corpus={}, heat_corpus={}, reason_corpus={},
                        base_rate_stats=None, sector_judgment=None,
                        board_codes=board_codes, reg_corpus=_REG_LANE_OK,
                        lhb_facts=_LHB_ZERO_HIT)
    assert "龙虎榜（2026-11-12 榜单）：当日全市场上榜 1 只，" \
           "本叙事相关个股 0 只上榜" in built["narrative"]
    assert built["corpusState"]["lhbPeerOnBoardN"] == 0
    built2 = L.build_one(db, DATE, "2026-11-12", row, t1_row=None,
                         pool_prev={"items": {}}, lanes={}, gene_corpus={},
                         notice_corpus={}, heat_corpus={}, reason_corpus={},
                         base_rate_stats=None, sector_judgment=None,
                         board_codes=board_codes, reg_corpus=_REG_LANE_OK,
                         lhb_facts=None)
    assert "龙虎榜" not in built2["narrative"]
    assert built2["corpusState"]["lhbPeerOnBoardN"] is None


def test_build_one_regulatory_self_entry_only_peer_count():
    """监管风险行个股档只渲染待判龙头自身条目；同伴命中折 regulatoryPeerHitN；
    lane 未成功 → 计数 None（不可验证不伪装 0）。"""
    db, row, board_codes = _build_lhb_fixture(
        [("603232", "格尔软件"), ("002579", "中京电子")])
    reg = {"byCode": {"605255": {
                "monitor_current": {"stock_id": "605255", "stock_name": "天普股份",
                                    "start_date": "2026-11-13",
                                    "end_date": "2026-11-26"}},
                "002579": {
                    "monitor_current": {"stock_id": "002579",
                                        "stock_name": "中京电子",
                                        "start_date": "2026-11-01",
                                        "end_date": "2026-11-10"}},
                "603232": {
                    "monitor_current": {"stock_id": "603232",
                                        "stock_name": "格尔软件",
                                        "start_date": "2026-11-02",
                                        "end_date": "2026-11-12"}}},
           "laneOk": True, "reason": None, "states": {}}
    built = L.build_one(db, DATE, "2026-11-12", row, t1_row=None,
                        pool_prev={"items": {}}, lanes={}, gene_corpus={},
                        notice_corpus={}, heat_corpus={}, reason_corpus={},
                        base_rate_stats=None, sector_judgment=None,
                        board_codes=board_codes, reg_corpus=reg,
                        lhb_facts=None)
    n = built["narrative"]
    assert "监管风险：待判龙头 天普股份605255 重点监控(2026-11-13~2026-11-26)" in n
    assert "中京电子" not in n and "格尔软件" not in n, "同伴监管条目不进叙事"
    assert built["corpusState"]["regulatoryPeerHitN"] == 2
    assert built["regulatoryState"]["hitCodes"] == ["605255", "603232", "002579"], \
        "审计层保留全部命中码"
    # 自身无监管事实 → 整行缺席；同伴命中只留计数
    reg_self_absent = {"byCode": {"002579": reg["byCode"]["002579"]},
                       "laneOk": True, "reason": None, "states": {}}
    built2 = L.build_one(db, DATE, "2026-11-12", row, t1_row=None,
                         pool_prev={"items": {}}, lanes={}, gene_corpus={},
                         notice_corpus={}, heat_corpus={}, reason_corpus={},
                         base_rate_stats=None, sector_judgment=None,
                         board_codes=board_codes, reg_corpus=reg_self_absent,
                         lhb_facts=None)
    assert "监管风险" not in built2["narrative"]
    assert built2["corpusState"]["regulatoryPeerHitN"] == 1
    # lane 未成功 → 计数 None
    built3 = L.build_one(db, DATE, "2026-11-12", row, t1_row=None,
                         pool_prev={"items": {}}, lanes={}, gene_corpus={},
                         notice_corpus={}, heat_corpus={}, reason_corpus={},
                         base_rate_stats=None, sector_judgment=None,
                         board_codes=board_codes,
                         reg_corpus={"byCode": {}, "laneOk": False,
                                     "reason": "no_archive", "states": {}},
                         lhb_facts=None)
    assert built3["corpusState"]["regulatoryPeerHitN"] is None


_LHB_SELF_AND_PEERS = {"ok": True, "list_ok": True, "stock_ok": True,
                       "stocks": [
                           {"code": "605255", "name": "天普股份",
                            "main_net_yuan": 8.6e7},
                           {"code": "603232", "name": "格尔软件",
                            "main_net_yuan": 7.3e7},
                           {"code": "300520", "name": "科大国创",
                            "main_net_yuan": 3.69e8}],
                       "groups": [], "stock_board": {}, "agency": {}}
_LHB_PEER_ONLY_VERIFIED = {"ok": True, "list_ok": True, "stock_ok": True,
                           "stocks": [{"code": "603232", "name": "格尔软件",
                                       "main_net_yuan": 7.3e7}],
                           "groups": [], "stock_board": {}, "agency": {}}
_LHB_ZERO_HIT = {"ok": True, "list_ok": True, "stock_ok": True,
                 "stocks": [{"code": "000001", "name": "无关股",
                             "main_net_yuan": 1e7}],
                 "groups": [], "stock_board": {}, "agency": {}}
_REG_LANE_OK = {"byCode": {}, "laneOk": True, "reason": None, "states": {}}


# ── 多源集成夹具（试盘行种子=手动源宇宙/对比载荷原料；ABM/root 真链） ──────

def _multi_source_setup(monkeypatch, db, rows, boards):
    """多源集成夹具：root 树 + 板块 plate join + 窗内离线护栏 + 缓存清理（前后）；
    还原 env 级 ABM mock 为真实现（本夹具专测真板籍链）。"""
    monkeypatch.setattr(L.ABM, "resolve_leader_board", _REAL_RESOLVE)
    from backend.services.jev import jiuyan_board, jiuyan_industry_root
    jiuyan_board.reset_jiuyan_board_cache()
    jiuyan_industry_root.reset_jiuyan_industry_root_cache()
    for board, codes in boards.items():
        db["jiuyan_industry_stocks"].docs[f"node:{board}"] = {
            "_id": f"node:{board}", "name": board, "stockN": len(codes),
            "batchDate": "2026-10-25", "stocks": [{"code": c} for c in codes]}
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    # 评审 P1（2026-11-15）：窗内竞价补源与试盘采集同门控——未 mock 会真连
    # qt.gtimg.cn（红线 9 频控预算）；离线确定性返回，补源缺席不阻断选龙
    monkeypatch.setattr(L, "get_auction_snapshot_tencent",
                        lambda codes: {"ok": False, "items": {}, "missing": list(codes)})
    # §7.17 raw 整集合退役：试盘行种子=官方序列档（单主链）
    _seed_series(db, _series_doc(DATE, rows))
    # 判据 pct0925 单主链=MBL 撮合终值：matched 种子随夹具补齐
    _seed_matched(db, DATE, rows)
    # derive bk_name 板块 join 单源=MBL raw col11（手动源线索/对比载荷板籍原料）
    db["kpl_morning_bidding_raw"].docs[DATE] = {
        "_id": DATE, "state": "ok", "n_rows": len(rows),
        "rows": {c: {"plate": b} for b, cs in boards.items() for c in cs}}
    yield
    jiuyan_board.reset_jiuyan_board_cache()
    jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def _srow(jj_percent=7.0, jj_amount=6e7, first=1e7, last=2e7, pct0915=None):
    row = {"jj_percent": jj_percent, "jj_amount": jj_amount,
           "max_amount": (2e7 + (jj_percent - 6.5) * 0.055e7) if jj_percent else None,
           "first_amount": first, "last_amount": last,
           "start_time": "09:15:00", "end_time": "09:25:05"}
    if pct0915 is not None:
        # 09:15 首帧竞价涨幅（缺省=撮合终值，即一字板形态；非一字板用例显式给值）
        row["pct0915"] = pct0915
    return row


def _series_doc(date, rows):
    """§7.17 raw 退役：试盘行种子→官方序列档（首/末两帧 + amt 原料帧）。

    2026-11-20 晚裁决夹具升级：补 09:19:00/09:22:00/09:24:05 三原料帧——
    pct 首帧 10.01（曾涨停）→ 09:24:05 跌破 9.87（打开事件）→ 末帧 jj_percent
    （撮合终值语义由 _seed_matched 承担）；委买 zl 末帧=last_amount、打开帧
    =last×1.05（撤幅 5%≤10）；竞价额 09:19=0.25×jj_amount → 09:22=0.42×jj
    → 末帧=jj_amount；amt 时间线供过程判据原料。
    jj_percent=10.0 行 → 撮合涨停（涨幅不参与判据，仅 pct0925 取值不同）；
    None/无 matched → pct0925 缺 → None。
    first/last 帧时点不变（first_add/max_amount/叙事断言兼容）。"""
    from datetime import datetime, timedelta, timezone
    tz = timezone(timedelta(hours=8))

    def ts(hm):
        h, m, s = (int(x) for x in str(hm).split(":"))
        return datetime.strptime(date, "%Y-%m-%d").replace(
            hour=h, minute=m, second=s, tzinfo=tz).timestamp()
    frames = {}
    for c, r in rows.items():
        jj = r.get("jj_percent")
        amt = r.get("jj_amount") or 0.0
        last_zl = r.get("last_amount")
        for hm, zkey in ((r.get("start_time") or "09:15:00", "first_amount"),
                         (r.get("end_time") or "09:25:05", "last_amount")):
            frames.setdefault(hm, []).append(
                {"s": c, "zt_buy_amount": r.get(zkey),
                 # 首帧=09:15 竞价涨幅（pct0915 覆盖），末帧=撮合终值
                 "bidding_pct": (r.get("pct0915", jj)
                                 if zkey == "first_amount" else jj),
                 # 真实 pid8 tick 同带 pct（末帧观测涨幅，2026-11-20 起
                 # 为强度输入）；夹具补齐协议形态
                 "pct": jj,
                 "bidding_amount": amt})
        if amt:   # amt 原料帧（过程判据时间线；缺 amt 行跳过不污染）
            last_zl_v = last_zl if last_zl is not None else 0.0
            first_zl_v = r.get("first_amount")
            for hm, pv, zv, av in (("09:19:00", 10.01,
                                    first_zl_v if first_zl_v is not None else last_zl_v * 1.2,
                                    amt * 0.25),
                                   ("09:22:00", 10.01,
                                    max(last_zl_v * 0.75, last_zl_v - amt * 0.25), amt * 0.42),
                                   ("09:24:05", 9.87,
                                    max(last_zl_v * 1.05, r.get("max_amount") or 0.0),
                                    amt * 0.47)):
                frames.setdefault(hm, []).append(
                    {"s": c, "zt_buy_amount": zv, "bidding_pct": pv,
                     "pct": pv, "bidding_amount": av})
    # 2026-11-20 单主链裁决：jj_percent 终值链=MBL 撮合终值（TDX 应急退役）；
    # 序列档不再带 open_pct（字段已归档删除），终值种子走 _seed_matched。
    return {"_id": date, "ticks": [{"ts": ts(hm), "it": its}
                                   for hm, its in sorted(frames.items())],
            "updated_at": f"{date}T09:25:30+08:00"}


def _seed_matched(db, date, rows):
    """MBL 撮合终值档种子（kpl_auction_matched，单主链唯一权威）。"""
    db["kpl_auction_matched"].docs[date] = {
        "_id": date, "state": "ok", "source": "kpl_mbl_postmatch_terminal",
        "rows": {c: {"pct": r.get("jj_percent"), "price": None,
                     "amount": r.get("jj_amount"), "turnover": None,
                     "end_time": None}
                 for c, r in rows.items() if r.get("jj_percent") is not None}}


def _seed_article(db, *, code, name, concept, title="机会文", hhmm="08:31",
                  msg_id="a1"):
    """机会源文章种子：kpl_article 窗内正文锚点（形态=kpl-article 探针样本）。"""
    import datetime as _dt
    from backend.operations.kpl_article_store import article_window_epochs
    s, _e = article_window_epochs(DATE)
    tz = _dt.timezone(_dt.timedelta(hours=8))
    h, m = (int(x) for x in hhmm.split(":"))
    ts = int(_dt.datetime.strptime(DATE, "%Y-%m-%d").replace(
        hour=h, minute=m, tzinfo=tz).timestamp())
    assert s < ts, "文章种子必须落在消费窗内"
    db["kpl_article"].docs[f"{DATE}:{msg_id}"] = {
        "_id": f"{DATE}:{msg_id}", "msgId": msg_id, "title": title,
        "ctimeDate": DATE, "ctimeHHMM": hhmm, "createTime": ts,
        "contentHtml": (
            f'<p><a onclick="kplarticle.redirect(1, \'9\',\'{concept}\')">【{concept}】</a>'
            f'{concept}题材段</p>'
            f'<p><a data-id="{code}" data-name="{name}">{name}</a>，测试说明文本</p>')}


def test_trial_peer_payloads_board_ranks(env, monkeypatch):
    """同板对比载荷单源直测：板归属=board_attribution 多归属；排位池=当日全
    试盘行（pct/jj 独立降序序位）；缺值行不计池。"""
    db, calls = env
    rows = {"600100": {**_srow(jj_percent=7.0), "pct0925": 7.0},
            "600101": {**_srow(jj_percent=9.0), "pct0925": 9.0}}
    gen = _multi_source_setup(monkeypatch, db, rows, {"机器人": ["600100", "600101"]})
    next(gen)
    try:
        pop = [{"code": "600100"}, {"code": "600101"}]
        payload = L._trial_peer_payloads(db, DATE, rows, pop, "2026-11-12")
        d1 = payload["600101"]
        assert d1["board"] == "机器人" and d1["pct0925"] == 9.0
        assert d1["pctRank"] == 1 and d1["pctBoardN"] == 2   # 9.0 > 7.0 降序第 1
        d0 = payload["600100"]
        assert d0["pctRank"] == 2
        assert d0["boardOpenMean"] == 8.0
        assert d0["lastAmount"] == 2e7
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_evaluate_selection_source_breakdown():
    """pilot eval 按主来源披露构成（primary_source 互斥优先级，登记源＞历史档）。"""
    E = _load_eval_module()
    db = FakeDb()
    col = db[E.COLLECTION]
    base = {"tradingDate": DATE, "docKind": "leader", "status": "ok",
            "questionSetVersion": "vA7", "auctionSealToday": "mid_45_65"}
    col.docs[f"{DATE}:600001"] = {**base, "_id": f"{DATE}:600001",
                                  "outcomeSealedToday": True,
                                  "selectionSources": ["auction_trial_strength"]}
    col.docs[f"{DATE}:600002"] = {**base, "_id": f"{DATE}:600002",
                                  "outcomeSealedToday": False,
                                  "selectionSources": ["auction_push", "auction_trial_strength"]}
    col.docs[f"{DATE}:600003"] = {**base, "_id": f"{DATE}:600003",
                                  "outcomeSealedToday": True,
                                  "selectionSources": ["auction_push"]}
    res = E.evaluate(db, DATE)
    bs = res["bySelectionSource"]
    assert bs["auction_trial_strength"]["settledDocs"] == 1
    assert bs["auction_trial_strength"]["sealedRate"] == 100.0
    assert bs["auction_push"]["settledDocs"] == 2
    assert bs["auction_push"]["sealedRate"] == 50.0
    # 锚按主来源分桶披露
    assert "baseRateAnchors" in res and "baseRateAnchor" not in res


# ── 板块档覆盖/自愈（多源人群形态） ─────────────────────────────────────

def test_codes_rerun_degraded_sector_rebuilt_full_membership(env):
    """降级板块档随单股重跑自愈：by_board_all=人群全成员，segmentRows 不缩水
    （11-27 国产算力 segmentN=1 案守卫）。"""
    db, calls = env
    _push(db, stocks=[{"code": "603135", "name": "中重科技", "pct": 3.0,
                       "board": "机器人", "boardRaw": "机器人"},
                      {"code": "603906", "name": "另一股", "pct": 2.0,
                       "board": "机器人", "boardRaw": "机器人"}])
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    assert len(col.docs[f"{DATE}:board:机器人"]["segmentRows"]) == 2
    col.docs[f"{DATE}:board:机器人"]["status"] = "degraded"
    n = len(calls)
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    assert len(calls) == n + 2          # 降级板块档全成员重建 + 个股档
    sec = col.docs[f"{DATE}:board:机器人"]
    assert sec["status"] == "ok" and len(sec["segmentRows"]) == 2


def test_codes_rerun_selfheals_missing_sector_doc(env):
    """codes+force 重跑自愈：缺档板块档以人群全成员重建（不随单股缩水），
    龙头判答注入。"""
    db, calls = env
    _push(db, stocks=[{"code": "603135", "name": "中重科技", "pct": 3.0,
                       "board": "机器人", "boardRaw": "机器人"},
                      {"code": "603906", "name": "另一股", "pct": 2.0,
                       "board": "机器人", "boardRaw": "机器人"}])
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    assert col.docs[f"{DATE}:board:机器人"]["status"] == "ok"
    n = len(calls)
    del col.docs[f"{DATE}:board:机器人"]
    res = L.run(DATE, confirm_budget=True, codes={"603135"}, force=True)
    assert res["ok"]
    sec = col.docs[f"{DATE}:board:机器人"]
    assert sec["status"] == "ok"
    # 板块档成员资格不随单股重跑缩水（人群全成员）
    assert {r["code"] for r in sec["segmentRows"]} == {"603135", "603906"}
    d = col.docs[f"{DATE}:603135"]
    assert d["sectorJudgmentState"] == "injected"
    assert "板块判定：" in d["narrative"]
    assert len(calls) == n + 2          # 1 板块档 + 1 个股


def test_rerun_freezes_degraded_morning_narrative_not_rebuilt(env):
    """降级晨间档叙事同为晨间真值：重跑冻结复用（判答重烧恢复 ok）；盘后重建档
    （非晨间原件）不冻结，重跑照旧重算叙事。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    d = col.docs[f"{DATE}:603135"]
    d["status"] = "degraded"
    d["computedAt"] = f"{DATE}T09:26:30.000"
    morning_narrative = d["narrative"]
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    d2 = col.docs[f"{DATE}:603135"]
    assert d2["corpusFrozen"] is True and d2["narrative"] == morning_narrative
    assert d2["status"] == "ok"
    # 盘后重建档：非晨间原件 → 重跑不冻结（叙事照旧重算，不二次冻结污染链）
    d2["status"] = "degraded"
    d2["corpusFrozen"] = False
    d2["computedAt"] = f"{DATE}T14:00:00.000"
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    d3 = col.docs[f"{DATE}:603135"]
    assert not d3.get("corpusFrozen")
    assert d3["status"] == "ok"


# ══════ 竞价三字段投影接线（2026-11-19 用户裁决彻底版）══════

def test_bid_line_projection_dropped_stock(env):
    """掉池股语料：净额段整段缺席、额=col10 掉池前观测、换手派生；
    doc 增 bidLine/bidLineState 结构化字段（rebuild 路径 A 定位锚）；
    corpusState.bidTrio 留痕。零 jev 真实调用（env fake dispatch）。"""
    db, calls = env
    import datetime as _dt
    tz = _dt.timezone(_dt.timedelta(hours=8))
    t0 = _dt.datetime.fromisoformat(f"{DATE}T09:15:35+08:00").timestamp()
    t1 = _dt.datetime.fromisoformat(f"{DATE}T09:23:23+08:00").timestamp()
    t2 = _dt.datetime.fromisoformat(f"{DATE}T09:24:51+08:00").timestamp()
    raw = ["603135", "中重科技", "", "", "", "", 0, 0, 0, 0, 120000000,
           "", 2000000000, "", 0, 0, ""]
    db["kpl_mbl_series"].docs[DATE] = {"_id": DATE, "frames": [
        {"ts": f"{DATE}T09:15:35+08:00", "rows": [raw]},
        {"ts": f"{DATE}T09:23:23+08:00", "rows": [raw]},
        {"ts": f"{DATE}T09:24:51+08:00", "rows": []}]}
    db["kpl_daban_pool"].docs[DATE] = {"_id": DATE, "bid_ts": t2, "bid_items": [
        {"stock_id": "603135", "name": "中重科技", "bidding_pct": 10.0,
         "bidding_net": 0.0, "bidding_turnover": 0.0, "bidding_amount": 0.0,
         "zt_buy_amount": 9e6, "real_float": 2000000000.0, "last_seen_ts": t1}]}
    res = L.run(DATE, confirm_budget=True)
    assert res["okCount"] >= 1
    doc = db["hotlist_jev_auction_leader_labels"].docs[f"{DATE}:603135"]
    ln = doc["bidLine"]
    assert ln and ln.startswith("竞价（09:25 匹配价）：")
    assert "竞价净额" not in ln                 # 缺位整段缺席（红线 8）
    assert "竞价成交额 1.20亿" in ln            # col10 掉池前观测
    assert "竞价换手 6.00%" in ln                  # 派生 120000000/2e9*100=6
    assert "实际流通 20.00亿" in ln             # bid 日档 quotas 列 15 自带（元）
    assert ln in doc["narrative"].split("\n")
    st = doc["bidLineState"]["codes"]["603135"]
    assert st["trio_state"] == "dropped_pre_match"
    assert st["net_state"] == "missing"
    assert st["amount_src"] == "mbl_col10_preexit"
    assert doc["corpusState"]["bidTrio"]["bidding_net"] is None
    assert doc["bidLineState"]["census"]["net_missing_n"] >= 1


def test_bid_line_projection_true_zero_kept(env):
    """留池真 0（公布后终态）：净额 0 照出（状态门而非值门）。"""
    db, calls = env
    import datetime as _dt
    tz = _dt.timezone(_dt.timedelta(hours=8))
    t_pub = _dt.datetime.fromisoformat(f"{DATE}T09:26:20+08:00").timestamp()
    raw = ["603135", "中重科技", "", "", "", "", 0, 0, 0, 0, 0,
           "", 2000000000, "", 0, 0, ""]
    db["kpl_mbl_series"].docs[DATE] = {"_id": DATE, "frames": [
        {"ts": f"{DATE}T09:26:20+08:00", "rows": [raw]}]}
    # 公布锚需沪市非零额+任意净额非零 → 加 603030 公布行
    raw2 = ["603030", "全筑股份", "", "", "", "", 11109148, 1.07, 26669214, 0,
            26669214, "", 2499813743, "", 0, 0, ""]
    db["kpl_mbl_series"].docs[DATE]["frames"][0]["rows"].append(raw2)
    db["kpl_daban_pool"].docs[DATE] = {"_id": DATE, "bid_ts": t_pub, "bid_items": [
        {"stock_id": "603135", "name": "中重科技", "bidding_pct": 10.0,
         "bidding_net": 0.0, "bidding_turnover": 0.0, "bidding_amount": 0.0,
         "zt_buy_amount": 9e6, "last_seen_ts": t_pub}]}
    L.run(DATE, confirm_budget=True)
    doc = db["hotlist_jev_auction_leader_labels"].docs[f"{DATE}:603135"]
    assert "竞价净额 0.0万" in doc["bidLine"]
    assert doc["bidLineState"]["codes"]["603135"]["net_state"] == "published"


# ── 冻结档（C，2026-11-19 裁决 D3；多源后只含 auto 源） ──────────────────

def test_freeze_persisted_before_jev_labeling(env, monkeypatch):
    """硬约束：龙头 09:26 前选出——冻结档在首个 jev 标注调用前已落库。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    seen = {}
    orig = L._label_one

    def spy(db_, col_, date_, b, **kw):
        if "freeze_at_first_label" not in seen:
            seen["freeze_at_first_label"] = dict(
                db[L.SELECTION_FREEZE_COLLECTION].docs)
        return orig(db_, col_, date_, b, **kw)

    monkeypatch.setattr(L, "_label_one", spy)
    res = L.run(DATE, confirm_budget=True)   # env 默认推送股 603135
    assert res["ok"] and res["selectionFrozen"]
    assert DATE in seen.get("freeze_at_first_label", {}), \
        "冻结必须先于 jev 叙事（选择段立即冻结）"


def test_dry_run_no_gate_sleep(env, monkeypatch):
    """dry_run 不进锁（抢锁即视为违规）、不睡等待（纯库读确定性）。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)

    def _forbidden_lock():
        raise AssertionError("dry_run 不得进入运行锁")

    monkeypatch.setattr(L, "_acquire_run_lock", _forbidden_lock)
    res = L.run(DATE, dry_run=True)
    assert res["ok"] and res["dryRun"]


def test_freeze_empty_roundtrip(env):
    """空 rows 冻结合同可往返（读口 selection_out 空行也透传）。"""
    db, calls = env
    sel = {"sources": {}, "unionN": 0}
    st = L.save_frozen_selection(db, DATE, [], sel)
    assert st["state"] == "ok" and st["rows"] == 0
    doc, fst = L.load_frozen_selection(db, DATE)
    assert fst["state"] == "frozen_hit"
    assert doc["rows"] == [] and doc["unionN"] == 0


# ── 派发并发/异常隔离（2026-11-24 延迟优化 + 用户裁决）──────────────────

def _mk_leader(code: str, board: str = "机器人") -> dict:
    return {"docKind": L.DOC_KIND_LEADER, "row": {"code": code, "board": board},
            "narrative": "\n".join(["龙序行", f"板块归属：{board}"]), "chars": 8}


def test_label_pipeline_bounded_concurrency(env, monkeypatch):
    """_label_pipeline 有界并发派发：多 doc 同窗执行（并发不增 token 只压墙钟）；
    env=1 退回串行。"""
    import time as _t
    db, calls = env
    active = {"n": 0, "max": 0}

    def fake_label(db_, col_, date_, b, **kw):
        active["n"] += 1
        active["max"] = max(active["max"], active["n"])
        _t.sleep(0.05)
        active["n"] -= 1
        return True, 1

    monkeypatch.setattr(L, "_label_one", fake_label)
    monkeypatch.setenv(L._LABEL_CONCURRENCY_ENV, "4")   # 专项用例自设覆盖夹具默认串行
    sectors = [{"docKind": L.DOC_KIND_SECTOR, "board": f"板{i}", "narrative": "x"}
               for i in range(4)]
    leaders = [_mk_leader(f"60010{i}") for i in range(4)]
    r = L._label_pipeline(db, None, DATE, sectors, leaders, "backfill",
                          sector_answers={}, inject=lambda b, sa: None)
    assert r["okN"] == 8 and r["leaderOkN"] == 4 and r["leaderDispatchedN"] == 4
    assert r["tokens"] == 8 and active["max"] >= 2
    assert r["sectorLabelS"] > 0 and r["leaderLabelS"] > 0
    monkeypatch.setenv(L._LABEL_CONCURRENCY_ENV, "1")
    active2 = {"n": 0, "max": 0}

    def fake_label_serial(db_, col_, date_, b, **kw):
        active2["n"] += 1
        active2["max"] = max(active2["max"], active2["n"])
        active2["n"] -= 1
        return True, 1

    monkeypatch.setattr(L, "_label_one", fake_label_serial)
    L._label_pipeline(db, None, DATE, sectors, leaders, "backfill",
                      sector_answers={}, inject=lambda b, sa: None)
    assert active2["max"] == 1


def test_label_pipeline_exception_isolated(env, monkeypatch, capsys):
    """单 doc 派发异常不炸流水线（11-24 run1 崩溃教训）：该 doc degraded，其余照常。"""
    db, calls = env

    def fake_label(db_, col_, date_, b, **kw):
        if (b.get("row") or {}).get("code") == "600101":
            raise RuntimeError("boom")
        return True, 1

    monkeypatch.setattr(L, "_label_one", fake_label)
    leaders = [_mk_leader(c) for c in ("600100", "600101", "600102")]
    errors: dict = {}
    r = L._label_pipeline(db, None, DATE, [], leaders, "backfill", errors,
                          sector_answers={}, inject=lambda b, sa: None)
    assert r["okN"] == 2 and r["degradedN"] == 1 and r["leaderOkN"] == 2
    assert "boom" in capsys.readouterr().err   # traceback 留痕 fail-visible
    # 异常身份进 errors（随 run 结果落 attemptHistory，不依赖 stderr，2026-11-25）
    assert errors == {"600101": "RuntimeError: boom"}


def test_label_pipeline_dependency_order(env, monkeypatch):
    """板块→个股判答依赖序（以板为粒度，判答注入先于派发）：
    ① 板块档不涉入的个股（无板块档/未归属）不等板块相即时派发；
    ② 涉入个股等该板块判答 ok 后携判答行派发（sectorJudgmentState=injected）；
    ③ 板块档非 ok → 该板个股 sector_missing 剖行，不占坑不等。"""
    import time as _t
    db, calls = env
    order: list[str] = []

    def fake_label(db_, col_, date_, b, **kw):
        order.append(((b.get("row") or {}).get("code") or b.get("board"),
                      b.get("sectorJudgmentState"),
                      "板块判定：" in b["narrative"]))
        if b.get("docKind") == L.DOC_KIND_SECTOR:
            _t.sleep(0.1)   # 板块慢 → 即时组个股先行派发的时窗可观测
            if b["board"] == "坏板":
                return False, 0
            b["answers"] = {"theme_speculation_depth": {"choice": "deep"}}
        return True, 1

    monkeypatch.setattr(L, "_label_one", fake_label)
    monkeypatch.setenv(L._LABEL_CONCURRENCY_ENV, "4")   # 并发窗内即时组先于板块档完成

    def inject(b, sa):
        sa = sa or {}
        if sa:
            b["narrative"] = b["narrative"] + "\n板块判定：deep"
            b["sectorJudgmentState"] = "injected"
        else:
            b["sectorJudgmentState"] = "sector_missing"

    sectors = [{"docKind": L.DOC_KIND_SECTOR, "board": "机器人", "narrative": "x"},
               {"docKind": L.DOC_KIND_SECTOR, "board": "坏板", "narrative": "x"}]
    leaders = [_mk_leader("600100", "机器人"),      # 依赖板：判答后派发
               _mk_leader("600101", "无档板"),       # 无板块档：即时派发
               _mk_leader("600102", "未归属"),        # 未归属：即时派发
               _mk_leader("600103", "坏板")]          # 板块非 ok：sector_missing
    r = L._label_pipeline(db, None, DATE, sectors, leaders, "backfill",
                          sector_answers={}, inject=inject)
    assert r["okN"] == 5 and r["leaderOkN"] == 4 and r["degradedN"] == 1
    dispatched = {code: (state, has_line) for code, state, has_line in order
                  if code != "坏板"}
    # 无档板/未归属先于板块档完成（板块睡 0.1s，即时组不等）
    assert dispatched["600101"] == ("sector_missing", False)
    assert dispatched["600102"] == ("sector_missing", False)
    # 依赖板个股派发时已携判答行
    assert dispatched["600100"] == ("injected", True)
    # 坏板个股派发时判答行已剔（sector_missing）
    assert dispatched["600103"] == ("sector_missing", False)
    # 板块判答回填进 sector_answers（供依赖板个股注入读，run 级同引用）


def test_label_concurrency_env_cap(env, monkeypatch):
    """并发 env 超上限截断到 16（typesafe 官方限流 100k tok/s + 80 req/s 内的
    安全余量，防误配触发 429）；非法值回退默认。"""
    monkeypatch.setenv(L._LABEL_CONCURRENCY_ENV, "100")
    assert L._label_concurrency() == L._LABEL_CONCURRENCY_MAX == 16
    monkeypatch.setenv(L._LABEL_CONCURRENCY_ENV, "abc")
    assert L._label_concurrency() == L._LABEL_CONCURRENCY_DEFAULT


def test_run_doc_errors_persisted_in_result(env, monkeypatch):
    """单 doc 异常身份进 run 结果 docErrors（→attemptHistory 永久落库）：
    11-25 晨间个股相全灭真凶不可考（stderr 被丢弃）的根治断言。"""
    db, calls = env

    def fake_label(db_, col_, date_, b, **kw):
        if (b.get("row") or {}).get("code") == "603135":
            raise AttributeError("'str' object has no attribute 'get'")
        return True, 1

    monkeypatch.setattr(L, "_label_one", fake_label)
    res = L.run(DATE, confirm_budget=True)
    assert res["docErrors"] and "603135" in res["docErrors"]
    assert "AttributeError" in res["docErrors"]["603135"]


# ── ok 语义：失败 doc 快速重试（2026-11-25 用户裁决）─────────────────────────

def test_run_zero_ok_leaders_is_failure(env, monkeypatch):
    """个股相有开火且零 ok → run ok=False（交调度 90s 快速重试，幂等只补失败 doc）。
    板块 ok 不掩盖个股全灭（11-25 晨间 okCount=7 全板块、个股 0 落库病案）。"""
    db, calls = env

    def fake_label(db_, col_, date_, b, **kw):
        if b.get("docKind") == L.DOC_KIND_LEADER:
            return False, 0   # 个股全降级（通道故障/异常）
        return True, 1

    monkeypatch.setattr(L, "_label_one", fake_label)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] is False
    assert res["leaderDispatched"] >= 1 and res["leaderOkCount"] == 0


def test_run_partial_leader_degraded_stays_ok(env, monkeypatch):
    """部分个股降级仍 ok=True（既有语义不变，不触发全量重试）。"""
    db, calls = env
    _push(db, stocks=[{"code": "603135", "name": "中重科技", "pct": 3.0,
                       "board": "机器人", "boardRaw": "机器人"},
                      {"code": "600100", "name": "另一股", "pct": 2.0,
                       "board": "机器人", "boardRaw": "机器人"}])
    seen = {"n": 0}

    def fake_label(db_, col_, date_, b, **kw):
        if b.get("docKind") == L.DOC_KIND_LEADER:
            seen["n"] += 1
            return (seen["n"] != 1), 1   # 第一只降级，其余 ok
        return True, 1

    monkeypatch.setattr(L, "_label_one", fake_label)
    res = L.run(DATE, confirm_budget=True)
    assert res["leaderDispatched"] >= 2
    assert res["ok"] is True and res["leaderOkCount"] >= 1


def test_run_malformed_upstream_writes_degraded_not_crash(env, monkeypatch):
    """2026-11-25 真凶端到端：上游畸形 answers（list）经真实 parse → degraded 档
    落库（responseRaw 可审计）+ ok=False（交 90s 重试），而非旧版 AttributeError
    崩溃→零落库零 token。"""
    from backend.services.jev.jev_client import parse_jev_response as real_parse
    db, calls = env
    malformed = {"success": True, "result": {"state": "Completed",
                 "result": {"answers": [{"type": "choice"}], "model": "jev-x",
                            "usage": {"input_tokens": 100, "output_tokens": 10}}}}
    monkeypatch.setattr(L, "_dispatch_jev", lambda n, q: (malformed, 5))
    monkeypatch.setattr(L, "parse_jev_response", real_parse)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] is False                      # 个股全灭 → 失败交重试
    col = db[L.COLLECTION]
    leaders = [d for d in col.docs.values() if d.get("docKind") == L.DOC_KIND_LEADER]
    assert leaders, "畸形响应必须落 degraded 档（fail-visible），不得零写入"
    for d in leaders:
        assert d["status"] == "degraded"
        assert d["errorCode"] == "malformed_answers"
        assert d["responseRaw"] is not None        # 原始响应留档可审计


def test_run_retry_only_refires_failed_docs(env, monkeypatch):
    """恢复流（review P2-3）：run1 个股一 ok 一 degraded → run2（非 force）幂等
    跳过 ok 档、只重烧 degraded 档 → ok=True。锁定 90s 快速重试「只补失败 doc」。"""
    db, calls = env
    _push(db, stocks=[{"code": "603135", "name": "中重科技", "pct": 3.0,
                       "board": "机器人", "boardRaw": "机器人"},
                      {"code": "600100", "name": "另一股", "pct": 2.0,
                       "board": "机器人", "boardRaw": "机器人"}])
    col = db[L.COLLECTION]
    col.docs[f"{DATE}:603135"] = {"_id": f"{DATE}:603135", "tradingDate": DATE,
                                  "docKind": L.DOC_KIND_LEADER, "code": "603135",
                                  "status": "ok"}
    col.docs[f"{DATE}:600100"] = {"_id": f"{DATE}:600100", "tradingDate": DATE,
                                  "docKind": L.DOC_KIND_LEADER, "code": "600100",
                                  "status": "degraded"}
    fired: list[str] = []

    def fake_label(db_, col_, date_, b, **kw):
        if b.get("docKind") == L.DOC_KIND_LEADER:
            fired.append((b.get("row") or {}).get("code"))
        return True, 1

    monkeypatch.setattr(L, "_label_one", fake_label)
    res = L.run(DATE, confirm_budget=True)
    assert fired == ["600100"]          # ok 档跳过，只重烧 degraded
    assert res["ok"] is True and res["leaderOkCount"] == 1


def test_run_malformed_dict_value_writes_degraded(env, monkeypatch):
    """P1 回归：answers 是 dict 但值非 dict（str/list）——写侧值过滤后 degraded 档
    落库（非旧版 seal.get 崩溃零写入），ok=False 交重试。"""
    from backend.services.jev.jev_client import parse_jev_response as real_parse
    db, calls = env
    malformed = {"success": True, "result": {"state": "Completed",
                 "result": {"answers": {"auction_leader_seal_today": "high_ge65"},
                            "model": "jev-x", "usage": {"input_tokens": 100, "output_tokens": 10}}}}
    monkeypatch.setattr(L, "_dispatch_jev", lambda n, q: (malformed, 5))
    monkeypatch.setattr(L, "parse_jev_response", real_parse)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] is False
    leaders = [d for d in db[L.COLLECTION].docs.values()
               if d.get("docKind") == L.DOC_KIND_LEADER]
    assert leaders
    for d in leaders:
        assert d["status"] == "degraded" and d["responseRaw"] is not None


def test_is_abm_trial_caliber_predicate():
    """口径谓词全分支（历史冻结档 peers 隔离）：ABM 三支（t1_group/push_bridge/
    group_size）→ True；root 回退两支 + 旧 trial_root_strength + 缺 boardMapping
    → False；非 trial → False。"""
    def t(picked):
        return {"boardSource": L.BOARD_SOURCE_TRIAL,
                "boardMapping": {"pickedBy": picked}}
    for abm in ("t1_group", "push_bridge", "group_size"):
        assert L._is_abm_trial(t(abm)) is True
    for root in ("t1_final_missing", "push_fallback", "trial_root_strength", None):
        assert L._is_abm_trial(t(root)) is False
    assert L._is_abm_trial({"boardSource": L.BOARD_SOURCE_TRIAL}) is False  # 缺 boardMapping
    assert L._is_abm_trial({"boardSource": "jiuyan_action_t1",
                            "boardMapping": {"pickedBy": "t1_group"}}) is False  # 非 trial


# ── vA8：KPL 题材库兜底板块归属 + 证据门收窄（预登记 auction-leader-vA8-kpl-theme-fallback-preregistration-20261202）──

def _seed_kpl_library(db, *, themes, mappings):
    for i, t in enumerate(themes):
        db["themes"].docs[f"t{i}"] = dict(t)
    for i, m in enumerate(mappings):
        db["theme_stock_mappings"].docs[f"m{i}"] = dict(m)


def _seed_opportunity_no_anchor(db, *, code, name, title="机会文", hhmm="08:31",
                                msg_id="ka1"):
    """机会文章种子：正文只有个股锚、无【题材】锚（boardHint=None，走兜底）。"""
    import datetime as _dt
    from backend.operations.kpl_article_store import article_window_epochs
    s, _e = article_window_epochs(DATE)
    tz = _dt.timezone(_dt.timedelta(hours=8))
    h, m = (int(x) for x in hhmm.split(":"))
    ts = int(_dt.datetime.strptime(DATE, "%Y-%m-%d").replace(
        hour=h, minute=m, tzinfo=tz).timestamp())
    assert s < ts, "文章种子必须落在消费窗内"
    db["kpl_article"].docs[f"{DATE}:{msg_id}"] = {
        "_id": f"{DATE}:{msg_id}", "msgId": msg_id, "title": title,
        "ctimeDate": DATE, "ctimeHHMM": hhmm, "createTime": ts,
        "contentHtml": f'<p><a data-id="{code}" data-name="{name}">{name}</a>，说明文本</p>'}


def test_kpl_theme_fallback_resolves_board_and_narrative_line(env, monkeypatch):
    """线索为空 + 不在 T−1 分组 → 题材库兜底选主板块；题材库归属行入叙事；
    板块档照建；直播源线索在场股不受影响（不出题材库归属行）。"""
    db, calls = env
    monkeypatch.setattr(L.ABM, "resolve_leader_board", _REAL_RESOLVE)
    monkeypatch.setattr(L, "trading_dates_before", lambda *a, **k: ["2026-11-11", "2026-11-12"])
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["entries"] = []
    _seed_opportunity_no_anchor(db, code="600520", name="机会股")
    _seed_kpl_library(
        db,
        themes=[{"id": "99", "name": "稀土永磁"}, {"id": "100", "name": "涨价概念"}],
        mappings=[{"themeId": "99", "stockCode": "600520", "stockHot": 5,
                   "updatedAt": "2026-11-13 00:30:00"},
                  {"themeId": "100", "stockCode": "600520", "stockHot": 5,
                   "updatedAt": "2026-11-13 00:30:00"}])
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    d = db[L.COLLECTION].docs[f"{DATE}:600520"]
    assert d["board"] == "涨价概念"           # 同成员数 → 名称升序（④ kpl_smallest）
    assert d["boardSource"] == "kpl_theme"
    assert d["boardMapping"]["pickedBy"] == "kpl_theme_fallback"
    assert d["boardMapping"]["kplPickedBy"] == "kpl_smallest"
    assert d["boardMapping"]["kplState"] == "ok"
    assert sorted(d["boardMapping"]["kplThemes"]) == ["涨价概念", "稀土永磁"]
    assert d["boardMapping"]["kplUpdatedAt"] == "2026-11-13 00:30:00"
    assert "题材库归属：涨价概念；另属：稀土永磁" in d["narrative"]
    sec = db[L.COLLECTION].docs[f"{DATE}:board:涨价概念"]
    assert sec["docKind"] == "sector" and sec["boardSources"] == ["kpl_theme"]


def test_kpl_library_unavailable_records_state_and_not_block(env, monkeypatch):
    """题材库读口不可用：兜底跳过不阻断人群，board=None + kplState 留痕。"""
    import backend.services.kpl_daban_archiver as ARCH
    db, calls = env
    monkeypatch.setattr(L.ABM, "resolve_leader_board", _REAL_RESOLVE)
    monkeypatch.setattr(L, "trading_dates_before", lambda *a, **k: ["2026-11-11", "2026-11-12"])
    monkeypatch.setattr(ARCH, "load_theme_library",
                        lambda _db: {"ok": False, "reason": "read_error:OSError"})
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["entries"] = []
    _seed_opportunity_no_anchor(db, code="600520", name="机会股")
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    d = db[L.COLLECTION].docs[f"{DATE}:600520"]
    assert d["board"] is None and d["boardSource"] == "kpl_theme"
    assert d["boardMapping"]["pickedBy"] == "kpl_unresolved"
    assert d["boardMapping"]["kplState"] == "read_error:OSError"
    assert "题材库归属" not in d["narrative"]


def test_gate_narrowed_to_hardness_only(env, monkeypatch):
    """个股档证据门只强制催化硬度题，封板/形态/续板基础交模型；板块档仍门深度/延续两题。"""
    db, calls = env
    from backend.analysis.hotlist.theme_leader_ammo import apply_evidence_gate as real_gate
    monkeypatch.setattr(L, "apply_evidence_gate", real_gate)
    monkeypatch.setattr(L.digest, "build_theme_evidence_block",
                        lambda *a, **k: {"text": "题材证据块：测试", "state": {},
                                         "events": [], "news": [],
                                         "evidenceMissing": True,
                                         "evidenceMissingReason": "corpus_not_collected"})
    L.run(DATE, confirm_budget=True)
    d = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert d["gate"]["forcedKeys"] == ["leader_catalyst_hardness"]
    assert d["answers"]["auction_leader_seal_today"]["choice"] == "mid_45_65"
    assert d["answers"]["auction_process_shape"]["choice"] == "steady_strong"
    assert d["answers"]["leader_carry_base"]["choice"] == "carry_strong"
    assert d["leaderCatalystHardness"] == "insufficient"
    sec = db[L.COLLECTION].docs[f"{DATE}:board:机器人"]
    assert set(sec["gate"]["forcedKeys"]) <= {"theme_speculation_depth", "theme_continuation"}


# ── 试盘池门禁（2026-12-04 裁决专项；还原真门禁实现 + 种当日池档） ─────────

def _restore_gate(monkeypatch):
    """还原 env 级门禁离线 mock 为真实现。"""
    import backend.operations.auction_trial_gate as G
    monkeypatch.setattr(L, "apply_trial_gate", G.apply_trial_gate)
    monkeypatch.setattr(L, "load_trial_pool", G.load_trial_pool)


def _seed_mbl_raw(db, codes):
    db["kpl_auction_trial_frozen"].docs[DATE] = {
        "_id": DATE, "rows": {c: {"plate": "机器人"} for c in codes}}


def test_mbl_gate_drops_unpooled_auto_rows(env, monkeypatch):
    """受门禁源入选股未入过当日试盘池 → 剔除不投喂（零调用、不冻结），
    selection.trialGate 结构化披露被剔名单。"""
    db, calls = env
    _restore_gate(monkeypatch)
    _seed_mbl_raw(db, ["603135"])
    _push(db, stocks=[
        {"code": "603135", "name": "中重科技", "pct": 3.0, "board": "机器人",
         "boardRaw": "机器人"},
        {"code": "600999", "name": "池外股", "pct": 5.0, "board": "机器人",
         "boardRaw": "机器人"}])
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and "skippedReason" not in res
    gate = res["selection"]["trialGate"]
    assert gate["excludedN"] == 1 and gate["state"] == "frozen_only"
    assert gate["excluded"][0]["code"] == "600999"
    assert len(calls) == 2   # 入池股 603135 个股档 + 机器人板块档
    assert f"{DATE}:600999" not in db[L.COLLECTION].docs
    fz = db[L.SELECTION_FREEZE_COLLECTION].docs[DATE]
    assert [r["code"] for r in fz["rows"]] == ["603135"]
    assert fz["selection"]["trialGate"]["excluded"][0]["code"] == "600999"


def test_trial_gate_excluded_all_terminal_without_freeze(env, monkeypatch):
    """池核实但全剔（冻结档在场但空=证实当日无试盘池成员）→
    skippedReason=trial_gate_excluded_all 终态：零调用、不冻结、不重试自愈。"""
    db, calls = env
    _restore_gate(monkeypatch)
    db["kpl_auction_trial_frozen"].docs[DATE] = {"_id": DATE, "rows": {}}
    import backend.operations.auction_trial_derive as TD
    monkeypatch.setattr(TD, "derive_trial_rows_from_series",
                        lambda db_, d: ({}, {"state": "absent",
                                             "reason": "no_series_archive"}))
    _push(db, stocks=[
        {"code": "603135", "name": "中重科技", "pct": 3.0, "board": "机器人",
         "boardRaw": "机器人"}])
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["skippedReason"] == "trial_gate_excluded_all"
    assert res["selection"]["trialGate"]["state"] == "frozen_only"
    assert calls == [] and db[L.COLLECTION].docs == {}
    assert db[L.SELECTION_FREEZE_COLLECTION].docs == {}


def test_trial_gate_derived_only_supplies_pool(env, monkeypatch):
    """09:25 run 时序保障（冻结档未落库）：序列在库观测派生行独立供池，
    入派生池股正常过门打标（真派生路径，零外呼）。"""
    db, calls = env
    _restore_gate(monkeypatch)
    # _multi_source_setup 已种当日序列档（_seed_series）——不种试盘冻结档，
    # 池=derived_only（派生行=序列股 603135）
    gen = _multi_source_setup(monkeypatch, db, {"603135": _srow(jj_percent=-2.36, pct0915=-4.86)},
                              {"机器人": ["603135"]})
    next(gen)
    try:
        _push(db, stocks=[
            {"code": "603135", "name": "中重科技", "pct": 3.0, "board": "机器人",
             "boardRaw": "机器人"},
            {"code": "600999", "name": "池外股", "pct": 5.0, "board": "机器人",
             "boardRaw": "机器人"}])
        res = L.run(DATE, confirm_budget=True)
        assert res["ok"] and "skippedReason" not in res
        gate = res["selection"]["trialGate"]
        assert gate["state"] == "derived_only" and gate["poolN"] >= 1
        assert f"{DATE}:603135" in db[L.COLLECTION].docs
        assert f"{DATE}:600999" not in db[L.COLLECTION].docs
    finally:
        next(gen, None)


def test_mbl_gate_unverifiable_skips_run_without_freeze(env, monkeypatch):
    """池不可得（序列档与冻结档均无）→ 受门禁源整批剔除：skippedReason=
    trial_gate_unverifiable，零调用零冻结（交调度重试自愈）。"""
    db, calls = env
    _restore_gate(monkeypatch)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["skippedReason"] == "trial_gate_unverifiable"
    assert res["selection"]["trialGate"]["state"] == "unverifiable"
    assert calls == []
    assert db[L.COLLECTION].docs == {}
    assert db[L.SELECTION_FREEZE_COLLECTION].docs == {}


def test_mbl_gate_manual_exempt_on_unverifiable_day(env, monkeypatch):
    """池不可得日手动源豁免：picks 照常打标（手动股入池与否不受门禁）。"""
    db, calls = env
    _restore_gate(monkeypatch)
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["entries"] = []
    rows = {"600100": _srow(jj_percent=7.0, pct0915=4.5)}
    gen = _multi_source_setup(monkeypatch, db, rows, {"机器人": ["600100"]})
    next(gen)
    try:
        ASS.add_picks(db, DATE, [{"code": "600100", "name": "手动股"}])
        db["kpl_morning_bidding_raw"].docs.clear()   # 三字段/matched 读口同撤（原测试语义）
        # 池不可得（unverifiable 池直桩：run 派生/试盘链保持原样，不连带 trial_rows）
        monkeypatch.setattr(L, "load_trial_pool",
                            lambda db_, d, **kw: {"codes": set(), "frozenPresent": False,
                                                  "derivedRowN": 0, "state": "unverifiable",
                                                  "reasons": ["no_trial_pool_archive"]})
        res = L.run(DATE, confirm_budget=True)
        assert res["ok"] and "skippedReason" not in res
        assert res["selection"]["trialGate"]["state"] == "unverifiable"
        # 直播源已清空：603135 不在人群，无被剔行；仅手动股 600100 豁免入链
        assert res["selection"]["trialGate"]["excluded"] == []
        assert len(calls) == 1, list(db[L.COLLECTION].docs.keys())
        assert db[L.COLLECTION].docs[f"{DATE}:600100"]["selectionSources"] == ["manual_pick"]
        assert db[L.COLLECTION].docs[f"{DATE}:600100"]["primarySource"] == "manual_pick"
    finally:
        next(gen, None)


def test_mbl_gate_frozen_hit_not_regated(env, monkeypatch):
    """冻结命中全日跑不重复门禁（冻结档=门禁后快照）：selection.trialGate 随
    冻结档原样透传；池档被撤也不影响冻结人群。"""
    db, calls = env
    _restore_gate(monkeypatch)
    _seed_mbl_raw(db, ["603135"])
    L.run(DATE, confirm_budget=True)   # 首跑过门禁并冻结
    n = len(calls)
    db["kpl_morning_bidding_raw"].docs.clear()   # 池档消失也不重判
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and "skippedReason" not in res
    assert res["selectionFrozen"] is True
    assert res["selection"]["trialGate"]["excludedN"] == 0
    assert len(calls) == n   # 幂等：ok 档不重烧


def test_mbl_gate_extended_codes_gated(env, monkeypatch):
    """冻结外 codes 扩展行过当日门禁：未入池扩展股只披露不投喂。"""
    db, calls = env
    _restore_gate(monkeypatch)
    _seed_mbl_raw(db, ["603135"])
    L.run(DATE, confirm_budget=True)   # 首跑冻结=[603135]
    n = len(calls)
    _push(db, stocks=[
        {"code": "603135", "name": "中重科技", "pct": 3.0, "board": "机器人",
         "boardRaw": "机器人"},
        {"code": "600999", "name": "池外扩展股", "pct": 5.0, "board": "机器人",
         "boardRaw": "机器人"}])
    res = L.run(DATE, confirm_budget=True, codes={"600999"})
    assert res["ok"]
    gate = res["selection"]["trialGate"]
    assert gate["scope"] == "extended_codes"
    # 冻结档原披露保留可见（review minor-3），扩展被剔嵌套在 extended 下
    assert gate["extended"]["excludedN"] == 1
    assert gate["extended"]["excluded"][0]["code"] == "600999"
    assert len(calls) == n   # 被剔股零调用
    assert f"{DATE}:600999" not in db[L.COLLECTION].docs


def test_trial_gate_loads_from_trial_frozen_archive():
    """门禁池读口接线：load_trial_pool 读试盘冻结档（2026-12-04 二次裁决，
    覆盖 12-03 初版 MBL 池口径；门禁前置 MBL 加等已随之取消）。"""
    assert L.load_trial_pool.__module__ == "backend.operations.auction_trial_gate"
    import backend.operations.auction_trial_gate as G
    pool = G.load_trial_pool(_gate_db(["603135"]), DATE)
    assert "603135" in pool["codes"] and pool["frozenPresent"] is True


def _gate_db(codes):
    class _C:
        def __init__(self, rows):
            self.rows = rows

        def find_one(self, query, projection=None):
            return {"_id": DATE, "rows": {c: {} for c in self.rows}}

    class _Db:
        def __getitem__(self, name):
            return _C(codes)
    return _Db()


# ── 撮合涨幅三类终值来源（单主链收口；2026-12-04 覆盖面：在册无试盘行 25 份、
#    supplement_rows 14 份、runner 补源 16 份） ──────────────────────────────

def test_matched_pcts_terminal_sources_end_to_end(env, monkeypatch):
    """三类终值来源端到端：在册无试盘行取撮合档 rows（mbl_terminal）；补源行取
    supplement_rows（tencent_open）；runner 窗内补源取 tencent_auction；
    皆缺者段缺席。池档快照列任何情况不出场。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    _push(db, stocks=[
        {"code": "600120", "name": "浙江东方", "pct": 3.0, "board": "量子科技",
         "boardRaw": "量子科技"},
        {"code": "600198", "name": "大唐电信", "pct": 3.0, "board": "量子科技",
         "boardRaw": "量子科技"},
        {"code": "603135", "name": "中重科技", "pct": 3.0, "board": "机器人",
         "boardRaw": "机器人"}])
    db["kpl_daban_pool"].docs[DATE] = {
        "_id": DATE, "bid_date": DATE,
        "bid_items": [{"stock_id": "600120", "name": "浙江东方",
                       "bidding_pct": 19.99, "bidding_amount": 5.0e7},
                      {"stock_id": "600198", "name": "大唐电信",
                       "bidding_pct": 19.99, "bidding_amount": 5.0e7}]}
    db["kpl_auction_matched"].docs[DATE] = {
        "_id": DATE, "rows": {"600120": {"pct": 4.92}},
        "supplement_rows": {"600198": {"pct": 2.90}}}
    monkeypatch.setattr(L, "get_auction_snapshot_tencent", lambda codes: {
        "ok": True, "items": {"603135": {"source": "tencent_auction",
                                         "bidding_pct": 3.00,
                                         "bidding_amount": 11e6}},
        "missing": []})
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["matchedReady"] is True
    for code, src, pct in (("600120", "mbl_terminal", 4.92),
                           ("600198", "tencent_open", 2.90),
                           ("603135", "tencent_auction", 3.00)):
        d = db[L.COLLECTION].docs[f"{DATE}:{code}"]
        assert d["auctionPct"] == pct
        assert d["corpusState"]["matchedPctSrc"] == src
        assert f"竞价涨幅 +{pct:.2f}%" in d["narrative"]
        assert "竞价涨幅 +19.99%" not in d["narrative"], "池档快照列不出场"
    cs = db[L.COLLECTION].docs[f"{DATE}:600120"]["corpusState"]
    assert cs["bidLanePct"] == 19.99 and cs["trialJJSource"] is None


def test_run_without_matched_doc_live_rows_degrades(env):
    """晨跑缺席分支全链回放（撮合终值档缺席、腾讯实时行在场=12-03 晨间形态）：
    叙事零「竞价涨幅／撮合涨幅」段，matchedReady=False，matchedPctSrc/auctionPct
    =None，trialJJSource=tencent_live 留痕，未就绪产出计入 degraded。"""
    db, calls = env
    _rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                        "first_amount": 1e7, "last_amount": 2e7,
                        "jj_percent": 3.0, "jj_amount": 6e7}}
    _seed_series(db, _series_doc(DATE, _rows))
    db["kpl_tencent_supplement_live"].docs[DATE] = {
        "_id": DATE, "state": "ok", "snapshotAt": f"{DATE}T09:25:47+08:00",
        "rows": {"603135": {"pct": 9.61, "price": 10.5}}}
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["matchedReady"] is False
    assert res["degraded"] >= res["docs"] > 0, "未就绪产出计入 degraded"
    leader = db[L.COLLECTION].docs[f"{DATE}:603135"]
    sector = db[L.COLLECTION].docs[f"{DATE}:board:机器人"]
    for doc in (leader, sector):
        assert "竞价涨幅" not in doc["narrative"]
        assert "撮合涨幅" not in doc["narrative"]
    cs = leader["corpusState"]
    assert cs["matchedPctSrc"] is None and cs["matchedReady"] is False
    assert cs["trialJJSource"] == "tencent_live"
    assert cs["trialState"]["open0925LiveN"] == 1, "非终值兜底行来源可辨"
    assert leader["auctionPct"] is None
    assert (leader.get("trialStrength") or {}).get("pct0925") is None
    assert sector["corpusState"]["matchedReady"] is False


def test_struct_anchor_doc_fields_no_matched(env):
    """结构锚档落库（撮合档缺席日）：anchorState=no_matched_pct 降级态、
    level None 不伪装档位、shapeRule insufficient；structFacts 完整判档载荷；
    板块档字段一律 None；叙事整行缺席。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["structAnchorState"] == "no_matched_pct"
    assert doc["structAnchorLevel"] is None and doc["structAnchorRate"] is None
    assert doc["structAnchorN"] is None and doc["structInPool"] is None
    assert doc["structT1Active"] == 0 and doc["structFadeKnown"] is False
    assert doc["shapeRule"] == "insufficient"
    fa = doc["structFacts"]
    assert isinstance(fa, dict) and fa["matchPct"] is None
    assert fa["anchorState"] == "no_matched_pct"
    assert "结构锚档" not in doc["narrative"]
    sec = db[L.COLLECTION].docs[f"{DATE}:board:机器人"]
    for k in ("structAnchorLevel", "structAnchorRate", "structAnchorN",
              "structInPool", "structT1Active", "structFadeKnown", "shapeRule",
              "structAnchorState", "structFacts"):
        assert sec[k] is None, k


def test_struct_anchor_level_l2_in_pool_low_active(env):
    """撮合终值档在池（mbl_terminal）→ 锚档 ok：低开未回落+在池+零活跃=L2，
    叙事出「结构锚档」行（ladder 之后、基础率之前由构建器行序保证）。"""
    db, calls = env
    _rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                        "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                        "pct0915": -4.86, "jj_percent": -2.36, "jj_amount": 3_310_000.0}}
    _seed_series(db, _series_doc(DATE, _rows))
    _seed_matched(db, DATE, _rows)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["structAnchorState"] == "ok" and doc["structAnchorLevel"] == 2
    assert doc["structInPool"] is True and doc["shapeRule"] == "low_flat"
    fa = doc["structFacts"]
    assert fa["matchPct"] == -2.36 and fa["inPool"] is True
    assert fa["trialSurvive"] is True and fa["t1Active"] == 0
    assert "结构锚档：L2 低" in doc["narrative"]
    assert "撮合时竞价榜内" in doc["narrative"]


def test_struct_anchor_level_l1_out_of_pool(env, monkeypatch):
    """榜外（runner 腾讯竞价补源终值 tencent_auction）+ 零活跃 → L1；
    在池=False 与补源留痕入 structFacts。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    _rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                        "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                        "pct0915": -4.86, "jj_percent": -2.36, "jj_amount": 3_310_000.0}}
    _seed_series(db, _series_doc(DATE, _rows))
    monkeypatch.setattr(L, "get_auction_snapshot_tencent", lambda codes: {
        "ok": True, "items": {"603135": {"source": "tencent_auction",
                                         "bidding_pct": -2.36,
                                         "bidding_amount": 11e6}},
        "missing": []})
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["structAnchorState"] == "ok" and doc["structAnchorLevel"] == 1
    assert doc["structInPool"] is False and doc["shapeRule"] == "low_flat"
    fa = doc["structFacts"]
    assert fa["matchPct"] == -2.36 and fa["inPool"] is False
    assert fa["t1Active"] == 0
    assert "结构锚档：L1 极低" in doc["narrative"]
    assert "撮合时竞价榜外" in doc["narrative"], "L1=榜外，不在池标注"


def test_struct_anchor_l5_with_high_matched(env):
    """高开未回落（≥限制一半）→ L5；涨停委买额读数随竞价行载荷进 structFacts。"""
    db, calls = env
    _rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                        "first_amount": 3e6, "last_amount": 3e6,
                        "pct0915": 6.7, "jj_percent": 9.2, "jj_amount": 3_310_000.0}}
    _seed_series(db, _series_doc(DATE, _rows))
    _seed_matched(db, DATE, _rows)
    db["kpl_daban_pool"].docs[DATE] = {
        "_id": DATE, "date": DATE, "bid_empty": False,
        "bid_items": [{"stock_id": "603135", "name": "中重科技",
                       "zt_buy_amount": 1.5e8}]}
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["structAnchorLevel"] == 5 and doc["structAnchorRate"] == 0.789
    assert doc["structAnchorN"] == 19 and doc["shapeRule"] == "steady_strong"
    fa = doc["structFacts"]
    assert fa["matchPct"] == 9.2 and fa["high"] is True
    assert fa["ztBuyGe1Yi"] is True and fa["ztBuyLt01Yi"] is False
    assert "结构锚档：L5 极高" in doc["narrative"]


def test_struct_anchor_fields_follow_narrative_on_rerun(env, monkeypatch):
    """结构锚档字段与封板审计同源于模型所见叙事里的锚档：冻结重跑复用晨间叙事 →
    沿用晨间判档载荷（现算结果不入场）；非冻结重跑叙事重算 → 判档随叙事重算。"""
    db, calls = env
    _rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                        "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                        "pct0915": -4.86, "jj_percent": -2.36, "jj_amount": 3_310_000.0}}
    _seed_series(db, _series_doc(DATE, _rows))
    _seed_matched(db, DATE, _rows)
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    doc = col.docs[f"{DATE}:603135"]
    assert doc["structAnchorLevel"] == 2
    morning_facts = dict(doc["structFacts"])
    morning_narrative = doc["narrative"]
    _real = L.struct_anchor
    # 现算若入场必与晨间判档不同（L5）
    monkeypatch.setattr(L, "struct_anchor", lambda **kw: {**_real(**kw), "level": 5})
    doc["computedAt"] = f"{DATE}T09:26:00.000"      # 晨间原件 → 冻结重跑
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    d2 = col.docs[f"{DATE}:603135"]
    assert d2["corpusFrozen"] is True and d2["narrative"] == morning_narrative
    assert d2["structAnchorLevel"] == 2 and d2["structFacts"] == morning_facts
    # 非冻结重跑（盘后改写档）：叙事重算，判档随叙事取同一现算载荷
    col.docs[f"{DATE}:603135"]["computedAt"] = f"{DATE}T15:00:00.000"
    col.docs[f"{DATE}:603135"]["corpusFrozen"] = False
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    d3 = col.docs[f"{DATE}:603135"]
    assert d3["corpusFrozen"] is False
    assert d3["structAnchorLevel"] == 5 and d3["structFacts"]["level"] == 5
    assert "结构锚档：L5 极高" in d3["narrative"]


def test_label_doc_seal_anchor_audit_fields_and_rerun_recalc(env, monkeypatch):
    """vA10 封板五档审计落库：sealAnchorGap/Prohibition/MoveSupported/
    shapeRuleMismatch 随每次判答写入（板块档一律 None）；sealShapeMismatch 恒
    None；冻结重跑判答变化 → 四字段随新判答、对晨间锚档重算（现算锚档不入场）。"""
    db, calls = env
    _rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                        "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                        "pct0915": -4.86, "jj_percent": -2.36, "jj_amount": 3_310_000.0}}
    _seed_series(db, _series_doc(DATE, _rows))
    _seed_matched(db, DATE, _rows)

    def parse_pick(seal_choice, shape_choice):
        def _p(env_, ms, expected_keys=None):
            pick = {"auction_leader_seal_today": seal_choice,
                    "auction_process_shape": shape_choice,
                    "leader_carry_base": "carry_strong",
                    "leader_catalyst_hardness": "hard_fact"}
            return {"ok": True, "model": "fake", "usage": {},
                    "answers": {k: {"choice": pick.get(k, "fermenting"),
                                    "confidence": 0.7}
                                for k in (expected_keys or ())}}
        return _p

    monkeypatch.setattr(L, "parse_jev_response", parse_pick("low_8_15", "low_flat"))
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    d = col.docs[f"{DATE}:603135"]
    # 锚档 L2（低开未回落+在池+零活跃）；判答同档 → gap 0、无移档可言、无禁令
    assert d["structAnchorLevel"] == 2 and d["shapeRule"] == "low_flat"
    assert d["auctionSealToday"] == "low_8_15"
    assert d["sealAnchorGap"] == 0
    assert d["sealAnchorProhibition"] is False
    assert d["sealMoveSupported"] is None
    assert d["shapeRuleMismatch"] is False
    assert d["sealShapeMismatch"] is None
    sec = col.docs[f"{DATE}:board:机器人"]
    for k in ("sealAnchorGap", "sealAnchorProhibition", "sealMoveSupported",
              "shapeRuleMismatch", "sealShapeMismatch"):
        assert sec[k] is None, k

    # 冻结重跑（复用晨间叙事）：判答改为相对锚档上移一档（无清单证据）→ 四审计
    # 字段对晨间锚档 L2 重算；现算载荷改为 L5 亦不入场（否则偏移为 −1）
    morning_facts = dict(d["structFacts"])
    _real = L.struct_anchor
    monkeypatch.setattr(L, "struct_anchor", lambda **kw: {**_real(**kw), "level": 5})
    d["computedAt"] = f"{DATE}T09:26:00.000"
    import time as _t
    _t.sleep(0.005)
    monkeypatch.setattr(L, "parse_jev_response", parse_pick("mid_15_35", "low_flat"))
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    d2 = col.docs[f"{DATE}:603135"]
    assert d2["corpusFrozen"] is True
    assert d2["structAnchorLevel"] == 2 and d2["structFacts"] == morning_facts
    assert d2["auctionSealToday"] == "mid_15_35"
    assert d2["sealAnchorGap"] == 1
    assert d2["sealAnchorProhibition"] is False
    assert d2["sealMoveSupported"] is False, "无清单证据的移档判 False（不伪装已支撑）"
    assert d2["shapeRuleMismatch"] is False
    assert d2["sealShapeMismatch"] is None


# ── 一字板闸（2026-12-08 用户裁决）────────────────────────────────────────

def _seed_open_lock_trial(monkeypatch, trial):
    """种当日试盘派生行（终值来源留痕，过 terminal_match_view 不被置 None）。
    打桩打在 L 命名空间（run 以 from-import 直取该名）。"""
    monkeypatch.setattr(L, "derive_trial_rows_from_series",
                        lambda db_, d: (trial, {"state": "derived_only"}))


def test_open_lock_gate_excludes_locked_before_freeze(env, monkeypatch):
    """一字板闸：竞价涨幅==开盘涨幅股先于试盘池门禁与冻结剔除——零调用、不入
    冻结档与档库，selection.openLockGate 逐股披露；涨幅缺席股不可判照常投喂。"""
    db, calls = env
    _restore_gate(monkeypatch)
    _seed_open_lock_trial(monkeypatch, {
        "603135": {"pct0915": 10.02, "pct0925": 10.02,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"},
        "600100": {"pct0915": 3.0, "pct0925": 3.4,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"},
        "600101": {"pct0915": 5.0, "pct0925": None,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"}})
    _seed_mbl_raw(db, ["600100", "600101"])   # 池不含 603135：锁定且池外
    _push(db, stocks=[
        {"code": "603135", "name": "一字板股", "pct": 10.02, "board": "机器人",
         "boardRaw": "机器人"},
        {"code": "600100", "name": "正常股", "pct": 3.4, "board": "机器人",
         "boardRaw": "机器人"},
        {"code": "600101", "name": "缺开盘涨幅股", "pct": 5.0, "board": "机器人",
         "boardRaw": "机器人"}])
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and "skippedReason" not in res
    # 闸先于试盘池门禁：锁定且池外的股只出现在 openLockGate.excluded，
    # 不再进 trialGate.excluded（同一股不被两道闸重复记账）
    assert res["selection"]["trialGate"]["excludedN"] == 0
    gate = res["selection"]["openLockGate"]
    assert gate["scope"] == "population" and gate["excludedN"] == 1
    assert gate["excluded"] == [{"code": "603135", "name": "一字板股",
                                 "jjPct": 10.02, "openPct": 10.02}]
    assert gate["unjudgedN"] == 1 and gate["keptN"] == 2
    assert f"{DATE}:603135" not in db[L.COLLECTION].docs
    assert f"{DATE}:600100" in db[L.COLLECTION].docs
    freeze_codes = {r["code"] for r in db[L.SELECTION_FREEZE_COLLECTION].docs[DATE]["rows"]}
    assert freeze_codes == {"600100", "600101"}   # 被剔者不入冻结档


def test_open_lock_gate_excluded_all_skips_run(env, monkeypatch):
    """全人群一字板 → open_lock_excluded_all 终态：零调用、不冻结、不重试自愈。"""
    db, calls = env
    _restore_gate(monkeypatch)
    _seed_open_lock_trial(monkeypatch, {
        "603135": {"pct0915": 10.02, "pct0925": 10.02,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"}})
    _push(db, stocks=[
        {"code": "603135", "name": "一字板股", "pct": 10.02, "board": "机器人",
         "boardRaw": "机器人"}])
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["skippedReason"] == "open_lock_excluded_all"
    assert res["selection"]["openLockGate"]["excludedN"] == 1
    assert calls == [] and db[L.COLLECTION].docs == {}
    assert db[L.SELECTION_FREEZE_COLLECTION].docs == {}


def test_open_lock_gate_extended_codes(env, monkeypatch):
    """冻结外 codes 扩展行过一字板闸：被剔者披露在 openLockGate.extended（不投喂）。"""
    db, calls = env
    _restore_gate(monkeypatch)
    _seed_open_lock_trial(monkeypatch, {
        "603135": {"pct0915": 3.0, "pct0925": 3.2,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"},
        "600999": {"pct0915": 10.02, "pct0925": 10.02,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"}})
    L.run(DATE, confirm_budget=True)   # 首跑冻结=[603135]
    n = len(calls)
    _push(db, stocks=[
        {"code": "603135", "name": "中重科技", "pct": 3.0, "board": "机器人",
         "boardRaw": "机器人"},
        {"code": "600999", "name": "一字板扩展股", "pct": 10.02, "board": "机器人",
         "boardRaw": "机器人"}])
    res = L.run(DATE, confirm_budget=True, codes={"600999"})
    assert res["ok"]
    gate = res["selection"]["openLockGate"]
    assert gate["extended"]["excludedN"] == 1
    assert gate["extended"]["excluded"][0]["code"] == "600999"
    assert len(calls) == n   # 被剔股零调用
    assert f"{DATE}:600999" not in db[L.COLLECTION].docs


def test_open_lock_gate_supplement_manual_exempt(env, monkeypatch):
    """冻结命中日收尾补投行过一字板闸：manual_pick 行按豁免语义保留（补投行全手动，
    excluded 恒空），manualExemptN 披露在 openLockGate.supplement，补投股照常打标。"""
    db, calls = env
    _restore_gate(monkeypatch)
    _seed_open_lock_trial(monkeypatch, {
        "603135": {"pct0915": 3.0, "pct0925": 3.2,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"},
        "600100": {"pct0915": 10.02, "pct0925": 10.02,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"}})
    _seed_mbl_raw(db, ["603135", "600100"])
    _push(db, stocks=[
        {"code": "603135", "name": "中重科技", "pct": 3.0, "board": "机器人",
         "boardRaw": "机器人"}])
    L.run(DATE, confirm_budget=True)   # 首跑冻结=[603135]
    n = len(calls)
    ASS.add_picks(db, DATE, [{"code": "600100", "name": "手动一字板股"}])
    res = L.run(DATE, confirm_budget=True)   # 冻结命中全日跑：收尾补投 600100
    assert res["ok"]
    sup = res["selection"]["openLockGate"]["supplement"]
    assert sup["manualExemptN"] == 1 and sup["excludedN"] == 0
    d = db[L.COLLECTION].docs[f"{DATE}:600100"]
    assert d["selectionSources"] == ["manual_pick"] and d["primarySource"] == "manual_pick"


def test_open_lock_gate_dry_run_discloses(env, monkeypatch):
    """dry_run 同样过闸并披露（预估人群=真实人群）：零调用、零写库、不冻结。"""
    db, calls = env
    _restore_gate(monkeypatch)
    _seed_open_lock_trial(monkeypatch, {
        "603135": {"pct0915": 10.02, "pct0925": 10.02,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"},
        "600100": {"pct0915": 3.0, "pct0925": 3.2,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"}})
    _push(db, stocks=[
        {"code": "603135", "name": "一字板股", "pct": 10.02, "board": "机器人",
         "boardRaw": "机器人"},
        {"code": "600100", "name": "正常股", "pct": 3.2, "board": "机器人",
         "boardRaw": "机器人"}])
    res = L.run(DATE, dry_run=True)
    assert res["ok"] and res["dryRun"]
    gate = res["selection"]["openLockGate"]
    assert gate["scope"] == "population" and gate["excludedN"] == 1
    assert gate["excluded"][0]["code"] == "603135" and gate["keptN"] == 1
    assert calls == [] and db[L.COLLECTION].docs == {}
    assert db[L.SELECTION_FREEZE_COLLECTION].docs == {}


def test_open_lock_gate_manual_exempt(env, monkeypatch):
    """一字板闸手动源豁免（2026-12-08 二次裁决）：手动勾选的一字板股照常投喂打标，
    manualExemptN 计数披露；auto 受门禁源一字板股同日仍被剔。"""
    db, calls = env
    _restore_gate(monkeypatch)
    _seed_open_lock_trial(monkeypatch, {
        "603135": {"pct0915": 10.02, "pct0925": 10.02,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"},
        "600100": {"pct0915": 10.02, "pct0925": 10.02,
                   "jjSource": "mbl_terminal", "open0925Src": "mbl_terminal"}})
    _seed_mbl_raw(db, ["603135", "600100"])   # 两股均在当日试盘池
    _push(db, stocks=[
        {"code": "603135", "name": "一字板股", "pct": 10.02, "board": "机器人",
         "boardRaw": "机器人"}])
    ASS.add_picks(db, DATE, [{"code": "600100", "name": "手动一字板股"}])
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and "skippedReason" not in res
    gate = res["selection"]["openLockGate"]
    assert gate["manualExemptN"] == 1 and gate["excludedN"] == 1
    assert gate["excluded"][0]["code"] == "603135"
    assert f"{DATE}:603135" not in db[L.COLLECTION].docs
    d = db[L.COLLECTION].docs[f"{DATE}:600100"]
    assert d["selectionSources"] == ["manual_pick"] and d["primarySource"] == "manual_pick"
    # auto 行全被闸后剩余人群无 auto 行 → 按「零 auto 人群日不冻结」不冻结（手动名单独立单写者）
    assert db[L.SELECTION_FREEZE_COLLECTION].docs == {}
