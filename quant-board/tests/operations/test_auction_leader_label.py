# -*- coding: utf-8 -*-
"""竞价龙头 runner 测试（vA2；零真实 jev / 零网络，AGENTS §1.2-7）。

锁定口径：dry-run 零调用零写入；无 --confirm-budget 实跑被预算护栏挡（SystemExit）；
幂等（ok 档不重烧）；推送缺席 → skippedReason + 零调用（不兜底选龙）；
单只 force 重跑只重建命中股；锚行随已结算样本滚动（防 look-ahead）。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_leader_label as L
from tests.series_fake import FakeSeriesCol, seed_series_legacy

DATE = "2026-11-13"
# env 级 mock 前捕获真实现（_trial_strength_setup 专项真链用例还原用）
_REAL_RESOLVE = L.ABM.resolve_leader_board
_REAL_ROSTER = L.trial_strength_roster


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
    # MBL 审计线程离线化（review 2026-11-30 P2）：窗内用例仍走真线程生命周期
    # （join/parallel_pending 语义），但地板睡眠与直采外呼不进测试（零网络纪律）；
    # 审计采集专项用例自行覆盖还原
    monkeypatch.setattr(L, "_sleep_until_mbl_floor", lambda: None)
    monkeypatch.setattr(L, "collect_auction_bidding_direct",
                        lambda db_, d: {"state": "skipped_offline_guard"})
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
                                            else ("anchor_aligned" if k == "seal_deviation_basis"
                                                  else "fermenting"))),
                                "confidence": 0.7,
                                "probabilities": {"mid_45_65": 0.6}}
                            for k in (expected_keys or ())}}

    monkeypatch.setattr(L, "_dispatch_jev", fake_dispatch)
    monkeypatch.setattr(L, "parse_jev_response", fake_parse)

    # 人群换轨（2026-11-28 裁决 trial 单源）：env 默认人群=603135 试盘出榜股
    # （板 机器人 与推送种子一致，板籍断言不变）；资格链真链与 root 回退语义由
    # _trial_strength_setup 专项用例覆盖（该夹具负责还原真实现）
    def _fake_roster(db, date, trial_rows, **kw):
        cal = kw.get("caliber") or "process"
        return ([{"code": "603135", "name": "中重科技", "board": "机器人",
                  "trialStrength": {"rank": 1, "boardTrialN": 1, "caliber": cal,
                                    "peakRatio": 66.67, "boardAmt": 2e8,
                                    "btier": "中热 1-5亿", "pct0925": 3.0,
                                    "open0925Src": "mbl_terminal", "endTime": "09:25:05",
                                    "boardOpenMean": 3.0, "lastAmount": 2.4e8}}],
                {"state": "ok", "date": date, "mappedN": 1, "unmappedN": 0,
                 "selectedN": 1, "caliber": cal})
    monkeypatch.setattr(L, "trial_strength_roster", _fake_roster)
    # ABM 解析默认命中 T−1 分组（t1_group → ABM 口径 → 板块 doc 照建）
    monkeypatch.setattr(L.ABM, "resolve_leader_board",
                        lambda ctx, code, push_board: {
                            "board": push_board, "boardSource": "jiuyan_action_t1",
                            "pickedBy": "t1_group", "pushBoard": push_board,
                            "candidates": ([{"name": push_board, "n": 1}]
                                           if push_board else []),
                            "t1Final": True})
    return db, calls


def test_dry_run_zero_calls(env):
    db, calls = env
    res = L.run(DATE, dry_run=True)
    assert res["ok"] and res["dryRun"]
    assert calls == []
    assert db[L.COLLECTION].docs == {}


def test_budget_guard_blocks_real_run(env):
    db, calls = env
    with pytest.raises(SystemExit):
        L.run(DATE)
    assert calls == []


def test_push_missing_still_labels_via_trial(env):
    """推送源退出选股（2026-11-28 裁决）：推送缺席不阻断选股（trial 单源）。"""
    db, calls = env
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["entries"] = []
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and "skippedReason" not in res
    assert db[L.COLLECTION].docs[f"{DATE}:603135"]["status"] == "ok"


def test_fire_writes_docs_and_idempotent(env):
    db, calls = env
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["okCount"] == 2      # 1 板块 + 1 个股
    col = db[L.COLLECTION]
    leader = col.docs[f"{DATE}:603135"]
    sector = col.docs[f"{DATE}:board:机器人"]
    assert leader["docKind"] == "leader" and leader["status"] == "ok"
    assert leader["auctionSealToday"] == "mid_45_65"
    assert leader["questionSetVersion"] == "vA7"
    assert leader["outcomeSealedToday"] is None
    assert "竞价看龙头推送（09:15 试盘价）：" in leader["narrative"]
    assert sector["docKind"] == "sector"
    assert sector["themeSpeculationDepth"] == "fermenting"
    n = len(calls)
    res2 = L.run(DATE, confirm_budget=True)
    assert len(calls) == n                        # 幂等：ok 档不重烧
    assert res2["leaders"] == 0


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

def test_push_fetch_failure_does_not_block_trial_labeling(env, monkeypatch):
    """推送源退出选股（2026-11-28 裁决）：取数失败仅降级叙事推送行，选股照常。"""
    db, calls = env
    monkeypatch.setattr(L, "roster_for", lambda db, date, fetch_missing=True: (
        None, {"pushState": "fetch_failed", "reason": "fetch_failed: boom"}))
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and "skippedReason" not in res
    assert db[L.COLLECTION].docs[f"{DATE}:603135"]["status"] == "ok"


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
    """review minor：证据门强制 insufficient 时封板题概率分布与 gate 元数据不失真。"""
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
    seal = doc["answers"]["auction_leader_seal_today"]
    assert seal["choice"] == "insufficient"
    assert seal["probabilities"] == {"insufficient": 1.0}
    assert doc["gate"]["modelChoice"] == "mid_45_65"
    assert doc["auctionSealProbabilities"] == {"insufficient": 1.0}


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


def test_board_mapping_jiuyan_override(env, monkeypatch):
    """2026-11-13 用户裁决（二次修订）：trial 行板块归属取 T−1 涨停分组名
    （ABM 同口径）；多归属推桥优先于组大小。"""
    db, calls = env
    monkeypatch.setattr(L.ABM, "resolve_leader_board", _REAL_RESOLVE)
    monkeypatch.setattr(L, "trading_dates_before", lambda *a, **k: ["2026-11-11", "2026-11-12"])
    db["jiuyan_action"].docs["2026-11-12:final"] = {
        "_id": "2026-11-12:final",
        "fields": [{"name": "机器人", "stocks": [{"code": "603135"}, {"code": "600001"}]},
                   {"name": "大消费", "stocks": [{"code": "603135"}]}]}
    L.run(DATE, confirm_budget=True)
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["board"] == "机器人" and doc["pushBoard"] is None   # trial 行无推送概念
    assert doc["boardSource"] == "jiuyan_root_trial"
    assert doc["boardMapping"]["pickedBy"] == "push_bridge"   # 推送桥优先于组大小
    assert doc["boardMapping"]["t1Date"] == "2026-11-12"
    assert "板块归属：机器人" in doc["narrative"]
    assert f"{DATE}:board:机器人" in db[L.COLLECTION].docs
    sec = db[L.COLLECTION].docs[f"{DATE}:board:机器人"]
    assert sec["boardSources"] == ["jiuyan_root_trial"]
    assert sec["segmentRows"][0]["code"] == "603135"


def test_board_mapping_t1_missing_fallback(env, monkeypatch):
    """T−1 final 缺席 → 回退 root 映射板 + pickedBy=t1_final_missing 留痕（不伪造）。"""
    db, calls = env
    monkeypatch.setattr(L.ABM, "resolve_leader_board", _REAL_RESOLVE)
    monkeypatch.setattr(L, "trading_dates_before", lambda *a, **k: ["2026-11-11", "2026-11-12"])
    L.run(DATE, confirm_budget=True)
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["board"] == "机器人" and doc["boardSource"] == "jiuyan_root_trial"
    assert doc["boardMapping"]["pickedBy"] == "t1_final_missing"
    assert doc["boardMapping"]["t1Final"] is False
    # 板块覆盖不分口径：root 板名同建板块档，判答注入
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


def test_bid_supplement_tencent_in_window(env, monkeypatch):
    """A4d：竞价榜外码 09:25–09:30 窗内经腾讯补源入叙事；bidSource/bidSupplement 留痕。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    # 离线护栏：闸门睡眠依赖墙钟（凌晨跑全量会睡到 09:25:40 挂起），测试 no-op
    monkeypatch.setattr(L, "_sleep_until_terminal_gate", lambda: None)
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
# ── vA4 选龙（2026-11-15 用户裁决：退役 jiuyan 龙序第二源，实测封板概率极低）───
# 选龙人群=竞价强度单源（2026-11-28 裁决：推送源退出选股，仅语料/披露）；
# jiuyan_dragon_roster/龙序叙事/韭研龙徽章已删。


def test_trial_only_population_push_not_in_union(env, monkeypatch):
    """推送源退役（2026-11-28 裁决）：人群=trial 出榜股，推送股不并入并集。"""
    db, calls = env
    rows = {"600100": _srow(), "600101": _srow(), "600102": _srow()}
    boards = {"机器人": ["600100", "600101", "600102", "603135"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        res = L.run(DATE, confirm_budget=True)
        assert res["ok"]
        assert res["selection"]["trialN"] == 3
        assert res["selection"]["unionN"] == 3   # 推送股 603135 不再并入
        assert f"{DATE}:603135" not in db[L.COLLECTION].docs
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_max_leaders_truncates_union(env, monkeypatch):
    """N5：max_leaders 截断对 推送∪trial 并集生效（其余记账 fail-visible）。"""
    db, calls = env
    rows = {"600100": _srow(), "600101": _srow(), "600102": _srow()}
    boards = {"机器人": ["600100", "600101", "600102"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        res = L.run(DATE, confirm_budget=True, max_leaders=1)
        assert res["leaders"] == 1
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_source_bucket_retires_jiuyan():
    """source_bucket（2026-11-28 裁决翻转）：trial 存活 > 推送（退役）> 退役 jiuyan；
    含 trial 的重叠历史档归 trial 桶，推送/jiuyan 单源档归退役桶（锚不计入）。"""
    assert L.source_bucket(["auction_trial_strength"]) == "auction_trial_strength"
    assert L.source_bucket(["auction_push", "auction_trial_strength"]) == "auction_trial_strength"
    assert L.source_bucket(["jiuyan_dragon_t1", "auction_trial_strength"]) == "auction_trial_strength"
    assert L.source_bucket(["auction_push", "jiuyan_dragon_t1"]) == "auction_push"
    assert L.source_bucket(["jiuyan_dragon_t1"]) == "jiuyan_dragon_t1"
    assert L.source_bucket(None) == "auction_push"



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


def test_auction_pct_from_bid_lane_not_push(env):
    """2026-11-14 修复：auctionPct=bid 通道 bidding_pct（真竞价）；
    trial 行无推送 pct → realtimePct=None（不冒充）。"""
    db, calls = env
    # bid 通道日档：603135 竞价涨幅 5.5（≠trial 撮合终值 3.0）
    db["kpl_daban_pool"].docs[DATE] = {
        "_id": DATE, "bid_date": DATE,
        "bid_items": [{"stock_id": "603135", "name": "中重科技",
                       "bidding_pct": 5.5, "pct": 3.0}]}
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    d603 = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert d603["auctionPct"] == 5.5        # 真竞价值（bid 通道）
    assert d603["realtimePct"] is None      # trial 行无推送实时 pct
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


def test_frozen_rerun_reuses_morning_narrative(env):
    """2026-11-14b 〇：单只重跑（codes+force）复用晨间原件叙事（防盘后重跑用
    当日 final 重建注入 look-ahead）；判答仍重烧（2 调用），computedAt 真更新。"""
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
    build_one 直传载荷 → trialState=ok + 交叉留痕字段，叙事出试盘行。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["corpusState"]["trialState"] == {"state": "skipped_out_of_window"}
    assert "竞价试盘" not in doc["narrative"]
    # 第三源选龙账随档落库（fail-visible 持久化，2026-11-16 复盘代办⑤）
    assert doc["corpusState"]["trialStrengthState"]["state"] == "ok"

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
    i_trial = built["narrative"].index("竞价试盘（09:15:01–09:18:13）")
    assert "首开 756万" in built["narrative"]
    assert "撮合涨幅 +4.78%（09:18:13 时点）" in built["narrative"]


def test_run_wires_trial_in_window(env, monkeypatch):
    """官方序列试盘行 → 叙事出试盘行 + trialState=ok/derived（§7.17 单主链）。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    monkeypatch.setattr(L, "_sleep_until_terminal_gate", lambda: None)  # 墙钟护栏
    _rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                        "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                        "jj_percent": -2.36, "jj_amount": 3_310_000.0}}
    _seed_series(db, _series_doc(DATE, _rows))
    _seed_matched(db, DATE, _rows)   # 单主链：终值=MBL 撮合终值档
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert "竞价试盘（09:15:00–09:25:00）：首开 211.6万" in doc["narrative"]
    assert "撮合涨幅 -2.36%（竞价全程匹配）" in doc["narrative"]
    ts = doc["corpusState"]["trialState"]
    assert ts["state"] == "ok" and ts["source"] == "kpl_bidding_series_derived"
    assert ts["n_rows"] == 1


def test_b2_series_diff_anchor_and_board_bridge(env, monkeypatch):
    """B2 竞价事实行整理：过程事实行撮合锚取值序（bid 通道 bidding_pct 优先、
    试盘行 jj_percent 兜底）+ 板块归属口径桥（trialStrength.board/产业树名异名出轨）。"""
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
                     "first_amount": 1.0e7, "jj_percent": 4.0}}
    # ① bid 通道优先：bidding_pct=6.14 为撮合锚 → 首帧 7.20 回落 1.06 个百分点；桥双轨
    built = L.build_one(
        db, DATE, "2026-11-12", row, t1_row=None,
        pool_prev={"items": {}, "degraded": None},
        lanes={"bid": {"000889": {"bidding_pct": 6.14}}},
        gene_corpus={}, notice_corpus={}, heat_corpus={}, reason_corpus={},
        lhb_facts=None, base_rate_stats=None, sector_judgment=None,
        board_codes=[row], trial=trial,
        trial_strength={"board": "算力", "rank": 1, "pct0925": 6.14})
    n = built["narrative"]
    assert "首帧涨幅 7.20%" in n and "首帧→撮合回落 1.06 个百分点" in n
    assert "板块归属：国产算力（试盘板块：算力；产业树：国产算力芯片）" in n
    # ② bid 通道缺 → 试盘行 jj_percent 兜底（首帧 7.20 − 撮合 4.00 = 回落 3.20）
    built2 = L.build_one(
        db, DATE, "2026-11-12", row, t1_row=None,
        pool_prev={"items": {}, "degraded": None}, lanes={},
        gene_corpus={}, notice_corpus={}, heat_corpus={}, reason_corpus={},
        lhb_facts=None, base_rate_stats=None, sector_judgment=None,
        board_codes=[row], trial=trial)
    assert "首帧→撮合回落 3.20 个百分点" in built2["narrative"]
    assert "板块归属：国产算力（产业树：国产算力芯片）" in built2["narrative"]


def test_run_out_of_window_trial_skipped(env, monkeypatch):
    """窗外：零外呼（fetch 不被调）、试盘行缺席、trialState=skipped_out_of_window。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: False)
    L.run(DATE, confirm_budget=True)   # Wzs 已出链：无任何外呼路径可触发
    doc = db[L.COLLECTION].docs[f"{DATE}:603135"]
    assert "竞价试盘" not in doc["narrative"]
    assert doc["corpusState"]["trialState"] == {"state": "skipped_out_of_window"}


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


# ── 第三源：竞价试盘强度板块前三（2026-11-15 预登记，严格档并集补充）─────────

def _trial_strength_setup(monkeypatch, db, rows, boards):
    """第三源集成夹具：root 树 + 窗内 fetch mock + 缓存清理（前后）；
    还原 env 级 roster/ABM mock 为真实现（本夹具专测真资格链）。"""
    monkeypatch.setattr(L, "trial_strength_roster", _REAL_ROSTER)
    monkeypatch.setattr(L.ABM, "resolve_leader_board", _REAL_RESOLVE)
    from backend.services.jev import jiuyan_board, jiuyan_industry_root
    jiuyan_board.reset_jiuyan_board_cache()
    jiuyan_industry_root.reset_jiuyan_industry_root_cache()
    for board, codes in boards.items():
        db["jiuyan_industry_stocks"].docs[f"node:{board}"] = {
            "_id": f"node:{board}", "name": board, "stockN": len(codes),
            "batchDate": "2026-10-25", "stocks": [{"code": c} for c in codes]}
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    monkeypatch.setattr(L, "_sleep_until_terminal_gate", lambda: None)  # 墙钟护栏
    # 评审 P1（2026-11-15）：窗内竞价补源与试盘采集同门控——未 mock 会真连
    # qt.gtimg.cn（红线 9 频控预算）；离线确定性返回，补源缺席不阻断选龙
    monkeypatch.setattr(L, "get_auction_snapshot_tencent",
                        lambda codes: {"ok": False, "items": {}, "missing": list(codes)})
    # §7.17 raw 整集合退役：试盘行种子=官方序列档（单主链）
    _seed_series(db, _series_doc(DATE, rows))
    # 判据 pct0925 单主链=MBL 撮合终值：matched 种子随夹具补齐
    #（jj_percent 即撮合 pct 语义）
    _seed_matched(db, DATE, rows)
    yield
    jiuyan_board.reset_jiuyan_board_cache()
    jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def _srow(jj_percent=7.0, jj_amount=6e7, first=1e7, last=2e7):
    # max_amount（峰值额）随 jj_percent 正比窄带差异化：jj 越高 max 越大
    # →ratio=jj/max 越低→peakRatio 升序（裁决③）rank 越前；上限 2.165e7
    # 保撤幅 (max-last)/last≤10%（absorb 原料不破）。9.5→rank1、6.5→末位
    return {"jj_percent": jj_percent, "jj_amount": jj_amount,
            "max_amount": (2e7 + (jj_percent - 6.5) * 0.055e7) if jj_percent else None,
            "first_amount": first, "last_amount": last,
            "start_time": "09:15:00", "end_time": "09:25:05"}


def _series_doc(date, rows):
    """§7.17 raw 退役：试盘行种子→官方序列档（首/末两帧 + amt 原料帧）。

    2026-11-20 晚裁决夹具升级：补 09:19:00/09:22:00/09:24:05 三原料帧——
    pct 首帧 10.01（曾涨停）→ 09:24:05 跌破 9.87（打开事件）→ 末帧 jj_percent
    （撮合终值语义由 _seed_matched 承担）；委买 zl 末帧=last_amount、打开帧
    =last×1.05（撤幅 5%≤10）；竞价额 09:19=0.25×jj_amount → 09:22=0.42×jj
    → 末帧=jj_amount；amt 时间线供 peakFrame f3/f4 判据原料。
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
                 "bidding_pct": jj,
                 # 真实 pid8 tick 同带 pct（末帧观测涨幅，2026-11-20 起为
                 # 第三源强度输入）；夹具补齐协议形态
                 "pct": jj,
                 "bidding_amount": amt})
        if amt:   # amt 原料帧（peakFrame 判据时间线；缺 amt 行跳过不污染）
            last_zl_v = last_zl if last_zl is not None else 0.0
            first_zl_v = r.get("first_amount")
            for hm, pv, zv, av in (("09:19:00", 10.01,
                                    first_zl_v if first_zl_v is not None else last_zl_v * 1.2,
                                    amt * 0.25),
                                   # 保底 75%（2026-11-21 硬剔层 cliff：夹具单帧
                                   # 归零撤会被 f2≥100 瞬崖误剔，非真实协议形态）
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


def test_trial_strength_third_source_new_leader(env, monkeypatch):
    """第三源出榜股：selectionSources/boardSource/boardMapping/trialStrength
    载荷 + 强度入选叙事行 + 板块档覆盖不分口径（root 板名同建板块档并注入）。"""
    db, calls = env
    rows = {"600100": _srow(jj_percent=7.0), "600101": _srow(jj_percent=8.0),
            "600102": _srow(jj_percent=9.0), "600103": _srow(jj_percent=6.5)}
    boards = {"机器人": ["600100", "600101", "600102", "600103"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        res = L.run(DATE, confirm_budget=True)
        assert res["ok"]
        col = db[L.COLLECTION]
        # 人群=trial 单源（2026-11-28 裁决）：3 trial 新股（每板前三：
        # 600103 ratio 300 板内第 4）；推送股 603135 不再并入
        assert res["selection"]["trialN"] == 3
        assert res["selection"]["unionN"] == 3
        ts_state = res["trialStrengthState"]
        assert ts_state["state"] == "ok" and ts_state["selectedN"] == 3
        assert ts_state["mappedN"] == 4 and ts_state["unmappedN"] == 0
        d = col.docs[f"{DATE}:600102"]   # peakRatio 升序（280.7 最低）→ rank 1
        assert d["selectionSources"] == ["auction_trial_strength"]
        assert d["boardSource"] == "jiuyan_root_trial"
        assert d["board"] == "机器人" and d["realtimePct"] is None
        # §22：第三源板块同过 ABM——T−1 final 缺席→回退 root 映射板留痕
        assert d["boardMapping"]["pickedBy"] == "t1_final_missing"
        assert d["boardMapping"]["rootBoard"] == "机器人"
        assert d["trialStrength"]["rank"] == 1
        assert d["trialStrength"]["pct0925"] == 9.0
        assert d["sectorJudgmentState"] == "injected"   # root 板名同建板块档
        assert "板块判定：" in d["narrative"]
        # 旧板块强度叙事行退役（boardAmt/btier 仅 trialStrength 载荷字段保留）；
        # 强度入选叙事行（纯数据事实）
        assert "板块竞价强度" not in d["narrative"]
        assert "竞价强度入选：撮合 +9%" in d["narrative"]
        assert "全局升序第 1" in d["narrative"]
        # 推送股不在人群（无 doc）；root 板名板块档全成员建档（覆盖不分口径）
        assert f"{DATE}:603135" not in col.docs
        sec = col.docs[f"{DATE}:board:机器人"]
        assert sec["docKind"] == L.DOC_KIND_SECTOR
        assert sec["boardSources"] == ["jiuyan_root_trial"]
        assert {r["code"] for r in sec["segmentRows"]} == {"600100", "600101", "600102"}
        assert len(calls) == 4                          # 3 个股 + 1 板块档
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_trial_strength_board_t1_group_priority(env, monkeypatch):
    """§22（2026-11-24 用户裁决，001266 反例）：第三源板块 T−1 涨停分组
    优先（与双源行同口径）；分组 miss 股回退 root 映射板。"""
    db, calls = env
    monkeypatch.setattr(L, "trading_dates_before",
                        lambda *a, **k: ["2026-11-11", "2026-11-12"])
    db["jiuyan_action"].docs["2026-11-12:final"] = {
        "_id": "2026-11-12:final", "tradingDate": "2026-11-12",
        "fields": [{"name": "物理AI", "stocks": [{"code": "600102"}]}]}
    rows = {"600100": _srow(jj_percent=7.0), "600101": _srow(jj_percent=8.0),
            "600102": _srow(jj_percent=9.0)}
    boards = {"机器人": ["600100", "600101", "600102"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        res = L.run(DATE, confirm_budget=True)
        assert res["ok"]
        col = db[L.COLLECTION]
        d = col.docs[f"{DATE}:600102"]
        assert d["board"] == "物理AI"                  # T−1 分组命中优先
        assert d["boardSource"] == "jiuyan_root_trial"   # 源桶口径不变
        assert d["boardMapping"]["pickedBy"] == "t1_group"
        assert d["boardMapping"]["rootBoard"] == "机器人"
        assert d["boardMapping"]["t1Date"] == "2026-11-12"
        d0 = col.docs[f"{DATE}:600100"]
        assert d0["board"] == "机器人"                 # 分组 miss 回退 root
        assert d0["boardMapping"]["pickedBy"] == "push_fallback"
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_trial_source_doc_payload(env, monkeypatch):
    """trial 出榜股 doc：单源标签 + trialStrength 载荷 + root 板籍；推送股不入人群。"""
    db, calls = env
    rows = {"603135": _srow(jj_percent=9.5), "600101": _srow(jj_percent=8.0),
            "600102": _srow(jj_percent=9.0), "600103": _srow(jj_percent=6.5)}
    boards = {"机器人": ["603135", "600101", "600102", "600103"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        res = L.run(DATE, confirm_budget=True)
        col = db[L.COLLECTION]
        d603 = col.docs[f"{DATE}:603135"]
        assert d603["selectionSources"] == ["auction_trial_strength"]
        assert d603["boardSource"] == "jiuyan_root_trial"
        assert d603["realtimePct"] is None
        assert d603["trialStrength"]["rank"] == 1   # peakRatio 升序最低（9.5 max 最大）
        assert "板块竞价强度" not in d603["narrative"]
        assert res["selection"]["trialN"] == 3
        assert res["selection"]["unionN"] == 3          # 603135+600102+600101；600103 板内第 4
        assert col.docs[f"{DATE}:600101"]["boardSource"] == "jiuyan_root_trial"
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_trial_strength_peers_isolated_by_board_source(env, monkeypatch):
    """同板竞价对比 peers 限同板：trial 股互为 peers（板内出榜股）。"""
    db, calls = env
    rows = {"600100": _srow(jj_percent=7.0), "600101": _srow(jj_percent=8.0),
            "600102": _srow(jj_percent=9.0), "600103": _srow(jj_percent=6.5)}
    boards = {"机器人": ["600100", "600101", "600102", "600103"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        for c, n in (("600100", "甲"), ("600101", "乙"), ("600102", "丙"),
                     ("600103", "丁")):
            db["stock_names"].docs[c] = {"code": c, "name": n}
        db["kpl_daban_pool"].docs[DATE] = {
            "_id": DATE, "bid_date": DATE,
            "bid_items": [{"stock_id": c, "name": n, "bidding_pct": jp,
                           "bidding_amount": 6e7}
                          for c, n, jp in (("600100", "甲", 7.0), ("600101", "乙", 8.0),
                                           ("600102", "丙", 9.0), ("600103", "丁", 6.5))]}
        L.run(DATE, confirm_budget=True)
        col = db[L.COLLECTION]
        n_trial = col.docs[f"{DATE}:600100"]["narrative"]
        cmp_seg = next(ln for ln in n_trial.split("\n") if ln.startswith("竞价（09:25 匹配价）"))
        assert "乙" in cmp_seg and "丙" in cmp_seg
        assert "丁" not in cmp_seg               # 600103 ratio 300 板内第 4 不出榜不入 peers
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_trial_strength_dry_run_reads_series(env, monkeypatch):
    """历史日 dry-run：窗采集缺席 → 序列档派生（纯库读零外呼），
    第三源候选出现；零 jev 零写。"""
    db, calls = env
    monkeypatch.setattr(L, "trial_strength_roster", _REAL_ROSTER)
    from backend.services.jev import jiuyan_board, jiuyan_industry_root
    jiuyan_board.reset_jiuyan_board_cache()
    jiuyan_industry_root.reset_jiuyan_industry_root_cache()
    db["jiuyan_industry_stocks"].docs["node:机器人"] = {
        "_id": "node:机器人", "name": "机器人", "stockN": 4, "batchDate": "2026-10-25",
        "stocks": [{"code": c} for c in ("600100", "600101", "600102", "600103")]}
    _dr_rows = {"600100": _srow(jj_percent=7.0), "600101": _srow(jj_percent=8.0),
                "600102": _srow(jj_percent=9.0), "600103": _srow(jj_percent=6.5)}
    _seed_series(db, _series_doc(DATE, _dr_rows))
    _seed_matched(db, DATE, _dr_rows)   # 判据 pct0925 单主链=MBL 撮合终值
    # 单主链纯库读：dry-run 天然零外呼
    try:
        res = L.run(DATE, dry_run=True)
        assert res["ok"] and res["dryRun"]
        assert calls == []                              # dry-run 零外呼零写
        assert res["selection"]["trialN"] == 3          # 每板前三：600103 板内第 4
        assert res["trialStrengthState"]["state"] == "ok"
        assert res["leaders"] == 3                      # 人群=trial 单源
    finally:
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_trial_strength_absent_fail_visible(env, monkeypatch):
    """trial 缺（窗外+无日档）→ 第三源整源缺席 → 当日跳过（零调用零写）。"""
    db, calls = env
    monkeypatch.setattr(L, "trial_strength_roster", _REAL_ROSTER)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    assert res["skippedReason"] == "auction_trial_absent"
    assert res["trialStrengthState"]["state"] == "absent"
    assert res["trialStrengthState"]["reason"] == "no_trial_rows"
    assert res["selection"]["trialN"] == 0
    assert calls == []
    assert db[L.COLLECTION].docs == {}


def test_trial_strength_no_global_cap(env, monkeypatch):
    """全局软上限已拆除（2026-11-28 裁决）：9 候选全出榜，无 cap/truncatedN 记账。"""
    db, calls = env
    rows, boards = {}, {}
    for bi, board in enumerate(["板A", "板B", "板C"]):
        codes = [f"6{bi}{i:02d}00" for i in range(3)]
        boards[board] = codes
        ratios = [[90, 80, 70], [85, 75, 65], [94, 60, 55]][bi]
        for c, jp in zip(codes, ratios):
            rows[c] = _srow(jj_percent=jp / 10.0, jj_amount=8e7)
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        res = L.run(DATE, confirm_budget=True)
        assert res["selection"]["trialN"] == 9, f"ST={res.get('trialStrengthState')}"
        st = res["trialStrengthState"]
        assert st["selectedN"] == 9 and "cap" not in st and "truncatedN" not in st
        assert res["leaders"] == 9                      # 人群=trial 单源
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_trial_strength_non_theme_excluded(env, monkeypatch):
    """非题材行政桶剔除对全人群适用（root 板「其他」）。"""
    db, calls = env
    rows = {"600100": _srow(jj_amount=1e8), "600101": _srow(jj_percent=8.0, jj_amount=1e8),
            "600102": _srow(jj_percent=9.0, jj_amount=1e8)}
    boards = {"其他": ["600100", "600101", "600102"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        res = L.run(DATE, confirm_budget=True)
        col = db[L.COLLECTION]
        assert f"{DATE}:600100" not in col.docs
        assert res["selection"]["trialN"] == 3          # roster 选中 3
        assert res["selection"]["unionN"] == 0          # 行政桶剔除后零人群
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_base_rate_anchor_third_bucket_priority(env):
    """锚人群桶（2026-11-28 裁决翻转）：trial 存活单桶；推送/jiuyan 单源历史档均不计入。"""
    db, calls = env
    col = db[L.COLLECTION]
    base = {"tradingDate": "2026-11-13", "docKind": "leader", "status": "ok",
            "sampleOrigin": "live", "outcomeSealedToday": True}
    col.docs["2026-11-13:600001"] = {**base, "_id": "2026-11-13:600001",
                                     "selectionSources": ["auction_push", "auction_trial_strength"]}
    col.docs["2026-11-13:600002"] = {**base, "_id": "2026-11-13:600002",
                                     "selectionSources": ["jiuyan_dragon_t1", "auction_trial_strength"]}
    col.docs["2026-11-13:600003"] = {**base, "_id": "2026-11-13:600003",
                                     "selectionSources": ["auction_trial_strength"]}
    col.docs["2026-11-13:600004"] = {**base, "_id": "2026-11-13:600004"}   # vA1 旧档按推送→退役
    col.docs["2026-11-13:600005"] = {**base, "_id": "2026-11-13:600005",
                                     "selectionSources": ["jiuyan_dragon_t1"]}   # 退役单源→不计入
    stats = L.auction_seal_base_rate(db, before="2026-11-14")
    assert stats["n"] == 3
    assert "nPush" not in stats and "nJiuyan" not in stats
    from backend.analysis.hotlist import auction_leader_ammo as AL
    ln = AL.auction_base_rate_line(stats)
    assert "推送" not in ln and "韭研龙" not in ln and "3 样本" in ln


def test_evaluate_selection_source_breakdown():
    """pilot eval 按 selectionSources 披露构成（互斥优先级同锚，trial 存活单桶）。"""
    E = _load_eval_module()
    db = FakeDb()
    col = db[E.COLLECTION]
    base = {"tradingDate": DATE, "docKind": "leader", "status": "ok",
            "questionSetVersion": "vA4", "auctionSealToday": "mid_45_65"}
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
    assert bs["auction_trial_strength"]["settledDocs"] == 2
    assert bs["auction_trial_strength"]["sealedRate"] == 50.0
    assert bs["auction_push"]["settledDocs"] == 1
    assert bs["auction_push"]["sealedRate"] == 100.0


# ── 评审修复 2026-11-15（review-contract P1-2 / review-correctness P2-1/4 / tests-docs P2）──

def test_trial_strength_codes_rerun_trial_only(env, monkeypatch):
    """P1-2：trial-only 股单只重跑（codes 过滤）不得被并集前早退截断。"""
    db, calls = env
    rows = {"600100": _srow(jj_percent=7.0, jj_amount=8e7),
            "600101": _srow(jj_percent=8.0, jj_amount=8e7),
            "600102": _srow(jj_percent=9.0, jj_amount=8e7)}
    boards = {"机器人": ["600100", "600101", "600102"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        res = L.run(DATE, confirm_budget=True, force=True, codes={"600102"})
        assert res["ok"] and "skippedReason" not in res
        assert res["leaders"] == 1
        assert res["selection"]["trialN"] == 3      # 全日 roster 口径
        assert res["selection"]["unionN"] == 1      # codes 过滤后
        col = db[L.COLLECTION]
        d = col.docs[f"{DATE}:600102"]
        assert d["selectionSources"] == ["auction_trial_strength"]
        assert d["boardSource"] == "jiuyan_root_trial"
        assert f"{DATE}:603135" not in col.docs     # codes 语义：双源股不重判
        # 缺档 root 板块档随跑重建（人群全成员，不随 codes 缩水）+ 1 个股
        sec = col.docs[f"{DATE}:board:机器人"]
        assert {r["code"] for r in sec["segmentRows"]} == {"600100", "600101", "600102"}
        assert len(calls) == 2
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_codes_rerun_no_match_still_skips(env, monkeypatch):
    """codes 未命中任何源（双源/trial）→ 保持 skip 语义（零调用零写）。"""
    db, calls = env
    rows = {"600100": _srow(jj_percent=7.0, jj_amount=8e7),
            "600101": _srow(jj_percent=8.0, jj_amount=8e7),
            "600102": _srow(jj_percent=9.0, jj_amount=8e7)}
    boards = {"机器人": ["600100", "600101", "600102"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        res = L.run(DATE, confirm_budget=True, force=True, codes={"999999"})
        assert res["ok"] and res["skippedReason"] == "no_leaders"
        assert res["trialStrengthState"]["selectedN"] == 3
        assert calls == []
        assert db[L.COLLECTION].docs == {}
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_codes_rerun_population_from_freeze_not_roster(env, monkeypatch):
    """盘后重跑恢复（2026-11-30 裁决）：codes+force 人群取冻结档快照
    （板籍/来源/强度原样），roster 不重算——盘后终值数据不进人群（000158 案）。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)   # 首跑冻结人群=[603135]
    assert db[L.SELECTION_FREEZE_COLLECTION].docs[DATE]["rows"]

    def _boom(db_, date, trial_rows, **kw):
        raise ValueError("frozen rerun must not recompute roster")

    monkeypatch.setattr(L, "trial_strength_roster", _boom)
    res = L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    assert res["ok"] and res["selection"]["selectionFrozen"] is True


def test_codes_rerun_outside_frozen_population_no_refire(env):
    """窗外人群外 code：冻结档过滤后空 → no_leaders skip + forcedOutsideSelection
    披露（零新调用；盘后重算出榜会拿终值数据——路由层已先行拒绝，此处锁 runner 兜底）。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    n = len(calls)
    res = L.run(DATE, confirm_budget=True, force=True, codes={"999999"})
    assert res["ok"] and res["skippedReason"] == "no_leaders"
    assert res["forcedOutsideSelection"] == ["999999"]
    assert len(calls) == n


def test_codes_rerun_in_window_outside_frozen_falls_back_recompute(env, monkeypatch):
    """窗内人群外补标回退当日重算（09:25-09:30 数据仍处竞价冻结态）。"""
    db, calls = env
    L.run(DATE, confirm_budget=True)
    n = len(calls)
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    res = L.run(DATE, confirm_budget=True, force=True, codes={"999999"})
    assert res["ok"] and res["skippedReason"] == "no_leaders"   # roster 无此股
    assert not res["selection"].get("selectionFrozen")
    assert len(calls) == n


def test_codes_rerun_degraded_sector_rebuilt_full_membership(env, monkeypatch):
    """降级板块档随单股重跑自愈：by_board_all=人群全成员，segmentRows 不缩水
    （11-27 国产算力 segmentN=1 案守卫）。"""
    db, calls = env

    def _roster2(db_, date, trial_rows, **kw):
        cal = kw.get("caliber") or "process"
        return ([{"code": "603135", "name": "中重科技", "board": "机器人",
                  "trialStrength": {"rank": 1, "boardTrialN": 2, "caliber": cal,
                                    "peakRatio": 60.0, "boardAmt": 2e8, "pct0925": 3.0}},
                 {"code": "603906", "name": "另一股", "board": "机器人",
                  "trialStrength": {"rank": 2, "boardTrialN": 2, "caliber": cal,
                                    "peakRatio": 70.0, "boardAmt": 2e8, "pct0925": 2.0}}],
                {"state": "ok", "date": date, "mappedN": 2, "unmappedN": 0,
                 "selectedN": 2, "caliber": cal})

    monkeypatch.setattr(L, "trial_strength_roster", _roster2)
    L.run(DATE, confirm_budget=True)
    col = db[L.COLLECTION]
    assert len(col.docs[f"{DATE}:board:机器人"]["segmentRows"]) == 2
    col.docs[f"{DATE}:board:机器人"]["status"] = "degraded"
    n = len(calls)
    L.run(DATE, confirm_budget=True, force=True, codes={"603135"})
    assert len(calls) == n + 2          # 降级板块档全成员重建 + 个股档
    sec = col.docs[f"{DATE}:board:机器人"]
    assert sec["status"] == "ok" and len(sec["segmentRows"]) == 2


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


def test_trial_strength_roster_failure_skips_day(env, monkeypatch):
    """人群=trial 单源（2026-11-28 裁决）：roster 异常 → absent/roster_failed
    留痕，当日无人群可标（零调用零写，fail-visible）。"""
    db, calls = env

    def boom(*a, **k):
        raise RuntimeError("roster boom")

    monkeypatch.setattr(L, "trial_strength_roster", boom)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    assert res["skippedReason"] == "auction_trial_absent"
    assert res["trialStrengthState"]["state"] == "absent"
    assert "roster boom" in res["trialStrengthState"]["reason"]
    assert db[L.COLLECTION].docs == {}
    assert calls == []


def test_trial_strength_derive_error_skips_day(env, monkeypatch):
    """§7.17 无回退：派生异常 → 派生失败留痕，当日无人群跳过（trial 单源）。"""
    db, calls = env
    monkeypatch.setattr(L, "trial_strength_roster", _REAL_ROSTER)

    def boom(*a, **k):
        raise RuntimeError("derive boom")

    monkeypatch.setattr(L, "derive_trial_rows_from_series", boom)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    assert res["skippedReason"] == "auction_trial_absent"
    assert res["trialStrengthState"]["state"] == "absent"
    assert db[L.COLLECTION].docs == {}
    assert calls == []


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
    assert "竞价换手 6%" in ln                  # 派生 120000000/2e9*100=6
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


# ── 09:25:40 硬闸门 + 分层出榜 + 冻结前移（2026-11-20 用户裁决任务 C）──

def test_terminal_gate_caliber_terminal(env, monkeypatch):
    """终值到（matched 覆盖在场）→ 终值口径榜 + terminalGate=terminal_arrived。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    monkeypatch.setattr(L, "_sleep_until_terminal_gate", lambda: None)
    rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                       "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                       "jj_percent": 7.0, "jj_amount": 3_310_000.0}}
    _seed_series(db, _series_doc(DATE, rows))
    _seed_matched(db, DATE, rows)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    assert res["selection"]["caliber"] == "terminal"
    g = res["selection"]["terminalGate"]
    assert g["state"] == "terminal_arrived" and g["coveredN"] == 1
    assert res["trialStrengthState"]["caliber"] == "terminal"
    fz = db[L.SELECTION_FREEZE_COLLECTION].docs[DATE]
    assert fz["selection"]["caliber"] == "terminal"


def test_terminal_gate_absent_process_caliber_disclosure(env, monkeypatch):
    """终值未到 → 过程口径榜（试盘强度）+ 显式「终值未到，X 只缺席」，不回退替代源。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    monkeypatch.setattr(L, "_sleep_until_terminal_gate", lambda: None)
    rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                       "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                       "jj_percent": 7.0, "jj_amount": 3_310_000.0}}
    _seed_series(db, _series_doc(DATE, rows))   # 无 matched 种子
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    assert res["selection"]["caliber"] == "process"
    g = res["selection"]["terminalGate"]
    assert g["state"] == "terminal_absent" and g["absentN"] == 1
    assert "终值未到" in g["note"]
    assert res["trialStrengthState"]["caliber"] == "process"


def test_freeze_persisted_before_jev_labeling(env, monkeypatch):
    """硬约束：龙头 09:26 前选出——冻结档在首个 jev 标注调用前已落库。"""
    db, calls = env
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    monkeypatch.setattr(L, "_sleep_until_terminal_gate", lambda: None)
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


def test_gate_sleep_skipped_dry_run(env, monkeypatch):
    """dry_run 不睡闸门（纯库读确定性判口径）。"""
    db, calls = env
    slept = []
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    monkeypatch.setattr(L, "_sleep_until_terminal_gate",
                        lambda: slept.append(1))
    res = L.run(DATE, dry_run=True)
    assert res["ok"] and slept == []


def test_freeze_empty_rows_roundtrip(env):
    """零龙头日冻结合同——空 rows 落冻结档可往返，读口 selection_out 空行也透传
    （温度计退役 §21：selection 不再携带 marketRegime）。"""
    db, calls = env
    sel = {"pushN": 0, "unionN": 0}
    st = L.save_frozen_selection(db, DATE, [], sel)
    assert st["state"] == "ok" and st["rows"] == 0
    doc, fst = L.load_frozen_selection(db, DATE)
    assert fst["state"] == "frozen_hit"
    assert doc["rows"] == [] and doc["unionN"] == 0
    assert "marketRegime" not in doc["selection"]


# ── 派发并发/硬截止/异常隔离（2026-11-24 延迟优化 + 用户裁决）──────────────

def test_label_pool_bounded_concurrency(env, monkeypatch):
    """_label_pool 有界并发派发：默认并发下多 doc 同窗执行（并发不增 token
    只压墙钟）；env=1 退回串行。"""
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
    items = [{"row": {"code": f"60010{i}"}} for i in range(4)]
    r = L._label_pool(db, None, DATE, items, "backfill")
    assert all(ok for ok, _ in r) and active["max"] >= 2
    monkeypatch.setenv(L._LABEL_CONCURRENCY_ENV, "1")
    active2 = {"n": 0, "max": 0}

    def fake_label_serial(db_, col_, date_, b, **kw):
        active2["n"] += 1
        active2["max"] = max(active2["max"], active2["n"])
        active2["n"] -= 1
        return True, 1

    monkeypatch.setattr(L, "_label_one", fake_label_serial)
    L._label_pool(db, None, DATE, items, "backfill")
    assert active2["max"] == 1


def test_label_pool_exception_isolated(env, monkeypatch, capsys):
    """单 doc 派发异常不炸池（11-24 run1 崩溃教训）：该 doc degraded，其余照常。"""
    db, calls = env

    def fake_label(db_, col_, date_, b, **kw):
        if (b.get("row") or {}).get("code") == "600101":
            raise RuntimeError("boom")
        return True, 1

    monkeypatch.setattr(L, "_label_one", fake_label)
    items = [{"row": {"code": c}} for c in ("600100", "600101", "600102")]
    errors: dict = {}
    r = L._label_pool(db, None, DATE, items, "backfill", errors)
    assert r == [(True, 1), (False, 0), (True, 1)]
    assert "boom" in capsys.readouterr().err   # traceback 留痕 fail-visible
    # 异常身份进 errors（随 run 结果落 attemptHistory，不依赖 stderr，2026-11-25）
    assert errors == {"600101": "RuntimeError: boom"}


def test_label_concurrency_env_cap(env, monkeypatch):
    """并发 env 超上限截断到 8（防误配打爆 jev endpoint）；非法值回退默认。"""
    monkeypatch.setenv(L._LABEL_CONCURRENCY_ENV, "100")
    assert L._label_concurrency() == 8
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
    rows = {"603135": _srow(jj_percent=7.0, jj_amount=8e7),
            "600100": _srow(jj_percent=8.0, jj_amount=8e7)}
    boards = {"机器人": ["603135", "600100"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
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
    rows = {"603135": _srow(jj_percent=7.0, jj_amount=8e7),
            "600100": _srow(jj_percent=8.0, jj_amount=8e7)}
    boards = {"机器人": ["603135", "600100"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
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


def test_trial_all_calibers_get_sector_judgment(env, monkeypatch):
    """板块覆盖不分口径（2026-11-30 用户裁决，§3/§23 root 隔离解除）：ABM 口径
    （t1_group）与 root 回退（push_fallback）trial 板都建板块档，龙头
    sectorJudgmentState=injected（题材深度/延续性读口可 join）。"""
    db, calls = env
    monkeypatch.setattr(L, "trading_dates_before",
                        lambda *a, **k: ["2026-11-11", "2026-11-12"])
    db["jiuyan_action"].docs["2026-11-12:final"] = {
        "_id": "2026-11-12:final", "tradingDate": "2026-11-12",
        "fields": [{"name": "物理AI", "stocks": [{"code": "600102"}]}]}
    rows = {"600100": _srow(jj_percent=7.0), "600102": _srow(jj_percent=9.0)}
    boards = {"机器人": ["600100", "600102"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        res = L.run(DATE, confirm_budget=True)
        assert res["ok"]
        col = db[L.COLLECTION]
        # ABM 口径 trial（600102→物理AI t1_group）：trial-only 板建板块档
        sec = col.docs.get(f"{DATE}:board:物理AI")
        assert sec is not None and sec["docKind"] == L.DOC_KIND_SECTOR
        d = col.docs[f"{DATE}:600102"]
        assert d["boardMapping"]["pickedBy"] == "t1_group"
        assert d["sectorJudgmentState"] == "injected"     # 不再一刀切 sector_missing
        assert "板块判定：" in d["narrative"]
        # root 回退 trial（600100→机器人 push_fallback）：root 板名同建板块档
        d0 = col.docs[f"{DATE}:600100"]
        assert d0["boardMapping"]["pickedBy"] == "push_fallback"
        assert d0["sectorJudgmentState"] == "injected"
        assert "板块判定：" in d0["narrative"]
        assert d0["sectorJudgmentSnapshot"]["depth"] == "fermenting"
        sec0 = col.docs[f"{DATE}:board:机器人"]
        assert sec0["boardSources"] == ["jiuyan_root_trial"]
        assert [r["code"] for r in sec0["segmentRows"]] == ["600100"]
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_frozen_rerun_abm_trial_backfills_sector_judgment(env, monkeypatch):
    """冻结重跑残留修复：晨间 trial-only ABM 板无板块档→冻结叙事缺板块判定行、
    sectorJudgmentState=sector_missing；codes+force 重跑重建板块档后，冻结叙事幂等
    补入板块判定行 + 状态重判 injected（状态与冻结解耦，不再留陈旧 sector_missing）。"""
    db, calls = env
    monkeypatch.setattr(L, "trading_dates_before",
                        lambda *a, **k: ["2026-11-11", "2026-11-12"])
    db["jiuyan_action"].docs["2026-11-12:final"] = {
        "_id": "2026-11-12:final", "tradingDate": "2026-11-12",
        "fields": [{"name": "物理AI", "stocks": [{"code": "600102"}]}]}
    rows = {"600100": _srow(jj_percent=7.0), "600102": _srow(jj_percent=9.0)}
    boards = {"机器人": ["600100", "600102"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        col = db[L.COLLECTION]
        assert L.run(DATE, confirm_budget=True)["ok"]
        # 模拟晨间缺陷冻结档：删 trial-only 板块档，叙事剔板块判定行、状态置 sector_missing
        del col.docs[f"{DATE}:board:物理AI"]
        d = col.docs[f"{DATE}:600102"]
        d["computedAt"] = f"{DATE}T09:26:00.000"   # 晨间原件时刻（is_morning_original 判据）
        d["narrative"] = "\n".join(ln for ln in d["narrative"].split("\n")
                                   if not ln.startswith("板块判定："))
        d["sectorJudgmentState"] = "sector_missing"
        assert "板块判定：" not in d["narrative"]
        # codes+force 重跑：复用冻结叙事 + 重建板块档 + 幂等补入
        res = L.run(DATE, confirm_budget=True, codes={"600102"}, force=True)
        assert res["ok"]
        assert col.docs.get(f"{DATE}:board:物理AI") is not None
        d2 = col.docs[f"{DATE}:600102"]
        assert d2["corpusFrozen"] is True            # 冻结语料复用
        assert d2["sectorJudgmentState"] == "injected"  # 状态重判不再陈旧
        assert "板块判定：" in d2["narrative"]        # 幂等补入派生判答行
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_codes_rerun_selfheals_missing_root_sector_doc(env, monkeypatch):
    """codes+force 重跑自愈：缺档 root 板块档以人群全成员重建（不随单股缩水），
    龙头判答注入（与 ABM 板自愈语义一致）。"""
    db, calls = env
    rows = {"600100": _srow(jj_percent=7.0), "600101": _srow(jj_percent=8.0)}
    boards = {"机器人": ["600100", "600101"]}
    gen = _trial_strength_setup(monkeypatch, db, rows, boards)
    next(gen)
    try:
        col = db[L.COLLECTION]
        assert L.run(DATE, confirm_budget=True)["ok"]
        assert col.docs[f"{DATE}:board:机器人"]["status"] == "ok"
        n = len(calls)
        del col.docs[f"{DATE}:board:机器人"]
        res = L.run(DATE, confirm_budget=True, codes={"600100"}, force=True)
        assert res["ok"]
        sec = col.docs[f"{DATE}:board:机器人"]
        assert sec["status"] == "ok"
        # 板块档成员资格不随单股重跑缩水（人群全成员）
        assert {r["code"] for r in sec["segmentRows"]} == {"600100", "600101"}
        d = col.docs[f"{DATE}:600100"]
        assert d["sectorJudgmentState"] == "injected"
        assert "板块判定：" in d["narrative"]
        assert len(calls) == n + 2          # 1 板块档 + 1 个股
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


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
    """口径谓词全分支：ABM 三支（t1_group/push_bridge/group_size）→ True；
    root 回退两支 + 旧 trial_root_strength + 缺 boardMapping → False；非 trial → False。"""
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
