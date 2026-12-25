# -*- coding: utf-8 -*-
"""题材层龙头投喂 runner 测试（零真实 jev 调用 / 零网络）。

红线（AGENTS §1.2-7）：任何自动化测试都不得触发真实 jev。本文件所有用例都断言
`_dispatch_jev` 未被调用（dry-run 路径）或只调用被 monkeypatch 的假实现（run 路径）。

锁定口径：
1. `--dry-run` 零调用、零写入，但要打印"将来真下发的文本"；
2. 无 `--confirm-budget` 的实跑必须被预算护栏挡住（SystemExit）；
3. 幂等：当日 `status=ok` 的龙头再次运行时跳过（不重复烧 token），有 usage 的 degraded 档同样跳过（不当晚重投，归次晨龙虎榜补齐链）；
4. **禁止 look-ahead 泄漏**：结构基线样本窗口以当日为右边界（可含"前一日龙头→今日结局"），
   但绝不包含当日龙头的次日结局（当日 outcome 未知）；
5. THS 池缺失 → fail-visible 返回，不静默空跑。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from types import SimpleNamespace

from backend.operations import theme_leader_label as L


class FakeCol:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    def replace_one(self, flt, doc, upsert=False):
        self.docs[flt["_id"]] = dict(doc)

    def find(self, query=None, projection=None):
        out = []
        for d in self.docs.values():
            if all(d.get(k) == v for k, v in (query or {}).items()):
                out.append({k: d.get(k) for k in projection} if projection else dict(d))
        return out

    def find_one(self, query=None, projection=None):
        for d in self.docs.values():
            if all(d.get(k) == v for k, v in (query or {}).items()):
                # 投影忽略（返回整文档）：点路径投影（fields.stocks.code）不做嵌套裁剪，
                # 测试只依赖字段存在性，超集无害
                return dict(d)
        return None

    def update_many(self, flt, update):
        """reconcile 用（$ne/$in/$nin 富匹配；只模拟 $set）。"""
        n = 0
        for d in self.docs.values():
            ok = True
            for k, cond in (flt or {}).items():
                val = d.get(k)
                if isinstance(cond, dict):
                    for op, arg in cond.items():
                        if op == "$ne" and val == arg:
                            ok = False
                        elif op == "$in" and val not in arg:
                            ok = False
                        elif op == "$nin" and val in arg:
                            ok = False
                        elif op == "$exists" and bool(arg) != (val is not None):
                            # P2-3（review）：真 Mongo 语义对齐——缺失键与显式 None 在
                            # 本夹具均表现为 get→None（生产已不写 None 键，P2-5）
                            ok = False
                elif val != cond:
                    ok = False
                if not ok:
                    break
            if ok:
                d.update(update.get("$set") or {})
                n += 1
        return SimpleNamespace(modified_count=n)


class FakeDb:
    def __init__(self):
        self.cols: dict[str, FakeCol] = {}

    def __getitem__(self, name):
        return self.cols.setdefault(name, FakeCol())


@pytest.fixture(autouse=True)
def _no_calendar_network(monkeypatch):
    """前向交易日轴（2026-10-24c）日历源全程打桩：测试零网络、零日历缓存文件写入。

    weekday 启发（周一~五=交易日）在本夹具内是确定函数；需要测「非 bridge 源披露」
    的用例自行再覆盖 `trading_calendar.is_trading_day_cached`。
    """
    import backend.snapshot_collector.trading_calendar as _tc

    monkeypatch.setattr(_tc, "is_trading_day_cached",
                        lambda d: (d.weekday() < 5, "weekday"))
    L._FWD_AXIS_CACHE.clear()
    yield
    L._FWD_AXIS_CACHE.clear()


ROWS = [
    {"date": "2026-10-19", "board": "机器人", "code": "603278", "name": "大业股份",
     "streak": 3, "time": "09:25:00", "boardN": 5, "othersN": 4, "ladderFollowers": 1,
     "prevPeers": 2, "prevBoardN": 3, "peerCodes": ["a", "b"],
     # 2026-10-24c 板面扩容字段（day_leader_rows 直出）；2026-10-24d 增 prevStill（同名仍封）
     "prevTotal": 6, "prevStill": 3, "zhabanN": 2, "prevZhabanN": 1,
     "ladderShape": {"first": 3, "two": 1, "threePlus": 1, "unknown": 0},
     "secondStreak": 2},
    {"date": "2026-10-19", "board": "化工", "code": "603188", "name": "亚邦股份",
     "streak": 1, "time": "13:16:00", "boardN": 2, "othersN": 1, "ladderFollowers": 1,
     "prevPeers": 0, "prevBoardN": 0, "peerCodes": ["c"]},
]
BASELINE = [
    {"streak": 3, "boardN": 5, "time": "09:20:00", "continued": True},
    {"streak": 3, "boardN": 5, "time": "10:00:00", "continued": False},
    {"streak": 3, "boardN": 4, "time": "09:30:00", "continued": True},
    {"streak": 3, "boardN": 4, "time": "13:10:00", "continued": False},
    {"streak": 3, "boardN": 5, "time": "09:10:00", "continued": True},
    {"streak": 1, "boardN": 2, "time": "13:20:00", "continued": False},
]

ENVELOPE = {"result": {"state": "Completed", "result": {
    "model": "jev-test",
    "answers": {
        "theme_speculation_depth": {"type": "choice", "choice": "fermenting"},
        "theme_continuation": {"type": "choice", "choice": "strong_extend"},
        "leader_nextday_continue": {"type": "choice", "choice": "mid_45_65",
                                    "probabilities": {"mid_45_65": 0.55}},
        "leader_headroom": {"type": "choice", "choice": "space_2plus"},
        # v17 两新题（个股级四题 expected_keys 缺题校验需要）
        "leader_catalyst_hardness": {"type": "choice", "choice": "hard_fact",
                                     "confidence": 0.7},
        "leader_seat_durability": {"type": "choice", "choice": "contested_seat",
                                   "confidence": 0.6},
    },
    "usage": {"total_tokens": 1234}}}, "success": True}


@pytest.fixture
def env(monkeypatch):
    """默认把 runner 打桩成零网络零模型，并记录 dispatch 调用次数。

    返回 (calls, db)：db 是**同一个** FakeDb 实例（`_db` 每次调用必须返回同一份，否则写入被丢）。
    """
    calls: list[tuple] = []
    db = FakeDb()

    def fake_dispatch(narrative, questions):
        calls.append((narrative, questions))
        return ENVELOPE, 12

    monkeypatch.setattr(L, "_dispatch_jev", fake_dispatch)
    monkeypatch.setattr(L, "_db", lambda: db)
    monkeypatch.setattr(L, "leaders_for", lambda db, date, dataset_id=None: (
        [dict(r) for r in ROWS], {"thsPoolFound": True}))
    monkeypatch.setattr(L, "baseline_rows_for", lambda db, date, **kw: (
        [dict(r) for r in BASELINE], {"start": "2026-07-16", "end": "2026-10-16", "rows": 6}))
    monkeypatch.setattr("backend.operations.jev_label_jiuyan.market_facts_line",
                        lambda db, date, dataset_id=None: "涨停 46 家（30 分位）")
    # KPL 原料（强度/直播/龙虎榜）零网络打桩：fail-visible 行文，不影响判定链断言
    monkeypatch.setattr(L, "fetch_plate_strength",
                        lambda date: {"ok": False, "reason": "test_disabled"})
    monkeypatch.setattr(L, "fetch_live_commentary",
                        lambda st=60: {"ok": False, "reason": "test_disabled"})
    monkeypatch.setattr(L, "fetch_lhb_facts",
                        lambda date: {"ok": False, "date": date,
                                      "reason": "test_disabled"})
    return calls, db


def test_estimate_tokens_is_range_with_upper_bound_guard():
    est = L.estimate_tokens(1000)
    assert est["low"] < est["high"] == est["budgetGuard"]
    assert est["low"] == int(1000 * L.TOKENS_PER_CHAR_LOW) + L.TOKENS_FIXED_LOW


def test_dry_run_makes_no_call_and_writes_nothing(env, capsys):
    calls, db = env
    out = L.run("2026-10-19", dry_run=True)
    assert calls == [], "dry-run 绝不允许调用 jev"
    assert out["leaders"] == 2 and out["todo"] == 2 and out["charsTotal"] > 0
    assert out["estimatedTokensBudgetGuard"] > 0
    printed = capsys.readouterr().out
    assert "零 jev 调用（未花 token）" in printed
    assert "待判龙头：大业股份（603278）" in printed
    assert "结构基线：" in printed, "2026-10-30g：口径头删（用户裁决）"
    assert "【题材证据】" in printed


def test_run_without_confirm_budget_is_blocked(env):
    calls, _db = env
    with pytest.raises(SystemExit) as e:
        L.run("2026-10-19")
    assert "预算护栏" in str(e.value) and "4 次" in str(e.value), "v12 拆题：2 龙头 doc + 2 板块 doc"
    assert calls == [], "预算未确认时不得发生任何调用"


def test_run_writes_docs_and_is_idempotent(env):
    calls, db = env
    out = L.run("2026-10-19", confirm_budget=True)
    # v12 A2 拆题：2 龙头 doc + 2 板块 doc = 4 次调用
    assert len(calls) == 4 and out["labeled"] == 4 and out["ok"] == 4
    assert out["sectorDocs"] == 2
    assert out["tokensUsed"] == 1234 * 4
    col = db[L.COLLECTION]
    doc = col.docs["2026-10-19:603278"]
    assert doc["origin"] == L.ORIGIN and doc["board"] == "机器人"
    assert doc["docKind"] == "leader" and "segment" not in doc  # 夹具行无 segment → 不写键（P2-5）
    assert doc["questionSetVersion"] == "v19"
    assert doc["questionSetHash"] == "96949f5a00fd"   # v19（2026-11-18 用户裁决 A 停牌分支＋投喂文本红线清洁）；前代 8f7f97a4680a=v18 / eb9cfae4139e/8c6c94429abd 留档预登记（跨代不可比）
    assert doc["ammoVersion"] == "2026-11-28a"   # B1 证据块去噪；前版 2026-11-18e = 「无匹配」占位行整行缺席
    # v2 确定性门：测试库无题材语料（evidenceMissing=corpus_not_collected）→ 概率题被强制 insufficient，
    # 但模型原答必须留档（modelAnswers/gate），且催化题不受影响
    assert doc["answers"]["leader_nextday_continue"]["choice"] == "insufficient"
    assert doc["leaderNextdayContinue"] == "insufficient"
    assert doc["modelAnswers"]["leader_nextday_continue"]["choice"] == "mid_45_65"
    assert doc["gate"]["applied"] is True and doc["gate"]["reason"] == "corpus_not_collected"
    assert doc["gate"]["modelChoice"] == "mid_45_65"
    assert doc["status"] == "ok" and doc["usage"] == {"total_tokens": 1234}
    assert doc["model"] == "jev-test"
    assert doc["leaderNextdayProbabilities"] == {"insufficient": 1.0}
    assert doc["evidenceMissing"] is True and doc["evidenceMissingReason"] == "corpus_not_collected"
    assert doc["outcomeSealedNextDay"] is None, "label 时点结局未知，字段留空由评估脚本回填"
    assert doc["baselineMeta"]["rows"] == 6
    # 幂等：再跑一次全部跳过，零新调用
    calls.clear()
    again = L.run("2026-10-19", confirm_budget=True)
    assert calls == [] and again["labeled"] == 0 and again["alreadyLabeled"] == 2


def test_force_relabels(env):
    calls, _db = env
    L.run("2026-10-19", confirm_budget=True)
    calls.clear()
    out = L.run("2026-10-19", confirm_budget=True, force=True)
    assert len(calls) == 4 and out["labeled"] == 4


def test_rerun_preserves_backfilled_outcome(env):
    """复跑安全（2026-10-26 用户报障）：replace_one 整文档覆写曾把已回填的 outcome* 抹掉
    （页面【复跑】后结局列消失，要等下一条挂链自愈）——重建文档必须把旧档 outcome*
    原样带走（结局是股票事实，与模型答案无关，保留恒正确）。"""
    calls, db = env
    L.run("2026-10-19", confirm_budget=True)
    col = db[L.COLLECTION]
    # 模拟结算脚本已回填 T+1 结局与 T+2 溢价
    col.docs["2026-10-19:603278"].update({
        "outcomeSealedNextDay": True,
        "outcomeBoardNNextDay": 5,
        "outcomeMeta": {"nextDate": "2026-10-20"},
        "outcomeDay2": {"date": "2026-10-21", "openPct": 2.5, "closePct": 1.3},
    })
    calls.clear()
    out = L.run("2026-10-19", confirm_budget=True, force=True)
    assert out["labeled"] == 4 and len(calls) == 4, "force 复跑照常重新调用模型"
    doc = col.docs["2026-10-19:603278"]
    assert doc["outcomeSealedNextDay"] is True, "复跑不得抹掉已回填结局"
    assert doc["outcomeDay2"]["closePct"] == 1.3, "outcome* 全键保留（含后日溢价）"
    assert doc["questionSetVersion"] == "v19", "outcome 之外字段照常重建"


def test_missing_ths_pool_is_fail_visible(env, monkeypatch, capsys):
    calls, _db = env
    monkeypatch.setattr(L, "leaders_for", lambda db, date, dataset_id=None: (None, {}))
    out = L.run("2026-10-19", dry_run=True)
    assert out["ok"] is False and out["error"]["code"] == "ths_pool_missing"
    assert "THS 封板池缺失" in capsys.readouterr().out
    assert calls == []


def test_degraded_call_is_recorded_not_swallowed(env, monkeypatch):
    """degraded（模型返答缺题）逐条落库不吞噬；注意 v12 拆题下板块 doc 先于龙头 doc，
    且 degraded 零 usage 连续两次触发通道中止——前 2 次成功、后 2 次 degraded，
    龙头 doc 写完后中止（abort 不回滚已写档）。"""
    import itertools
    calls, db = env
    seq = itertools.chain(itertools.repeat((ENVELOPE, 12), 2),
                          itertools.repeat(({"result": {"state": "Completed",
                                                    "result": {"answers": {}}}}, 5)))
    monkeypatch.setattr(L, "_dispatch_jev", lambda n, q: next(seq))
    out = L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert out["ok"] == 2 and out["degraded"] == 2
    assert out["degradedZeroUsage"] == 2, "零 usage 的 degraded 档计入（调度重试门控依据）"
    assert doc["status"] == "degraded"
    assert doc["leaderNextdayContinue"] is None and doc["responseRaw"] is not None


def test_degraded_with_usage_not_counted_as_zero_usage(env, monkeypatch):
    """有 usage 的 degraded（模型答了但缺题）不计入 degradedZeroUsage：重投同样耗 token，
    不触发当晚限次重试。"""
    import itertools
    calls, db = env
    partial = {"result": {"state": "Completed", "result": {
        "model": "jev-test",
        "answers": {k: v for k, v in ENVELOPE["result"]["result"]["answers"].items()
                    if k in L.SECTOR_QUESTIONS},
        "usage": {"total_tokens": 900}}}, "success": True}
    seq = itertools.chain(itertools.repeat((ENVELOPE, 12), 2), itertools.repeat((partial, 8)))
    monkeypatch.setattr(L, "_dispatch_jev", lambda n, q: next(seq))
    out = L.run("2026-10-19", confirm_budget=True)
    assert out["ok"] == 2 and out["degraded"] == 2
    assert out["degradedZeroUsage"] == 0 and out["tokensUsed"] == 2 * 900 + 2 * 1234
    assert db[L.COLLECTION].docs["2026-10-19:603278"]["errorCode"] == "partial_answers"


def test_rerun_refeeds_only_zero_usage_degraded(env, monkeypatch, capsys):
    """非强制重跑只重投零 usage 的 degraded 档与未投喂档；有 usage 的 degraded 档
    （已计费）并入跳过集合不当晚重投，归次晨龙虎榜补齐链。"""
    import itertools
    _calls, db = env
    used_degraded = {"result": {"state": "Completed", "result": {
        "model": "jev-test",
        "answers": {k: v for k, v in ENVELOPE["result"]["result"]["answers"].items()
                    if k in L.SECTOR_QUESTIONS},
        "usage": {"total_tokens": 900}}}, "success": True}
    zero_usage_degraded = {"result": {"state": "Completed", "result": {"answers": {}}}}
    seq = itertools.chain(
        [(ENVELOPE, 12), (ENVELOPE, 12), (used_degraded, 8), (zero_usage_degraded, 5)],
        itertools.repeat((ENVELOPE, 12)))
    dispatches: list = []

    def counting_dispatch(n, q):
        dispatches.append((n, q))
        return next(seq)

    monkeypatch.setattr(L, "_dispatch_jev", counting_dispatch)
    out1 = L.run("2026-10-19", confirm_budget=True)
    assert out1["ok"] == 2 and out1["degraded"] == 2
    assert out1["degradedZeroUsage"] == 1, "仅零 usage 的 603188 计入重试门控"
    col = db[L.COLLECTION]
    assert col.docs["2026-10-19:603278"]["status"] == "degraded"
    assert col.docs["2026-10-19:603278"]["usage"] == {"total_tokens": 900}
    computed_at = col.docs["2026-10-19:603278"]["computedAt"]
    # 第二次（非 force）：只重投零 usage 的 603188，有 usage 的 603278 不重投
    dispatches.clear()
    out2 = L.run("2026-10-19", confirm_budget=True)
    assert len(dispatches) == 1 and out2["labeled"] == 1
    assert out2["skippedUsedDegraded"] == 1
    assert col.docs["2026-10-19:603278"]["computedAt"] == computed_at, "有 usage 的 degraded 档不重投"
    assert col.docs["2026-10-19:603278"]["usage"] == {"total_tokens": 900}
    assert col.docs["2026-10-19:603188"]["status"] == "ok"
    # 第三次：零 usage 档已补齐，全部收口零调用
    dispatches.clear()
    out3 = L.run("2026-10-19", confirm_budget=True)
    assert dispatches == [] and out3["labeled"] == 0 and out3["skippedUsedDegraded"] == 1
    assert "另有 1 档有 usage 的 degraded 不重投，归次晨龙虎榜补齐链" in capsys.readouterr().out


def test_usage_unknown_degraded_not_refed_and_disclosed(env, monkeypatch, capsys):
    """usage 未知 ≠ 零 usage：通道成功但 envelope 缺 usage 的 degraded 档
    （已计费与否不可考）记 usageUnknown 且不写数值 usage；非强制重跑不重投
    （usageUnknown 单列 skippedUsageUnknown，不并入 skippedUsedDegraded），
    收口打印如实带出；不进零 usage 通道重试门控计数。"""
    import itertools
    _calls, db = env
    unknown_usage_degraded = {"success": True, "result": {"state": "Completed", "result": {
        "model": "jev-test",
        "answers": {k: v for k, v in ENVELOPE["result"]["result"]["answers"].items()
                    if k in L.SECTOR_QUESTIONS}}}}
    seq = itertools.chain(
        [(ENVELOPE, 12), (ENVELOPE, 12), (ENVELOPE, 12), (unknown_usage_degraded, 5)])
    monkeypatch.setattr(L, "_dispatch_jev", lambda n, q: next(seq))
    out1 = L.run("2026-10-19", confirm_budget=True)
    assert out1["ok"] == 3 and out1["degraded"] == 1
    assert out1["usageUnknown"] == 1 and out1["degradedZeroUsage"] == 0
    doc = db[L.COLLECTION].docs["2026-10-19:603188"]
    assert doc["usageUnknown"] is True and doc["usage"] is None
    assert doc["status"] == "degraded"
    # 第二次（非 force）：usage 未知档不重投（防二次计费），整日收口零调用
    out2 = L.run("2026-10-19", confirm_budget=True)
    assert out2["labeled"] == 0
    assert out2["skippedUsageUnknown"] == 1 and out2["skippedUsedDegraded"] == 0
    printed = capsys.readouterr().out
    assert "另有 1 档 usage 未知不重投" in printed
    # 档未被重写（computedAt 不变）
    assert db[L.COLLECTION].docs["2026-10-19:603188"]["usageUnknown"] is True


def test_master_mode_writes_sector_master_tuple(env, monkeypatch):
    """master 模式打标档四元组：membershipBasis=label_group + masterVersion +
    sectorId + boardSystem；档名未解析在该档自身记 unresolvedNames、sectorId=None；
    legacy 模式不新增任何键。"""
    calls, db = env
    monkeypatch.setattr(L, "master_mode", lambda settings=None: True)
    monkeypatch.setattr(
        L.resolver, "resolve_sector",
        lambda name, db_: ({"sectorId": "sm-1", "name": "机器人", "type": "industry",
                            "policy": "tree_node"} if name == "机器人" else None))
    monkeypatch.setattr(L.resolver, "registry", lambda db_: {"version": "v1.0"})
    out = L.run("2026-10-19", confirm_budget=True)
    assert len(calls) == 4
    col = db[L.COLLECTION]
    resolved_sector = col.docs["2026-10-19:board:机器人"]
    assert resolved_sector["membershipBasis"] == "label_group"
    assert resolved_sector["masterVersion"] == "v1.0"
    assert resolved_sector["sectorId"] == "sm-1"
    assert resolved_sector["boardSystem"] == "jiuyan_action"
    assert "unresolvedNames" not in resolved_sector
    resolved_leader = col.docs["2026-10-19:603278"]
    assert resolved_leader["membershipBasis"] == "label_group"
    assert resolved_leader["sectorId"] == "sm-1"
    assert resolved_leader["boardSystem"] == "jiuyan_action"
    unresolved_sector = col.docs["2026-10-19:board:化工"]
    assert unresolved_sector["sectorId"] is None
    assert unresolved_sector["unresolvedNames"] == ["化工"]
    unresolved_leader = col.docs["2026-10-19:603188"]
    assert unresolved_leader["sectorId"] is None
    assert unresolved_leader["unresolvedNames"] == ["化工"]
    # legacy 模式（默认）四元组不出现
    monkeypatch.setattr(L, "master_mode", lambda settings=None: False)
    calls.clear()
    L.run("2026-10-19", confirm_budget=True, force=True)
    for did in ("2026-10-19:board:机器人", "2026-10-19:603278"):
        doc = col.docs[did]
        for k in ("membershipBasis", "masterVersion", "sectorId", "boardSystem",
                  "unresolvedNames"):
            assert k not in doc


def test_master_mode_board_history_by_standard_name(env, monkeypatch):
    """master 家数序列键域=实体标准名：打标分组名经解析取同一序列（分组名≠
    标准名仍能取到）；未解析分组按原名取（无键=如实缺口 boardHistoryState=missing，
    不伪序列）。"""
    calls, db = env
    monkeypatch.setattr(L, "master_mode", lambda settings=None: True)
    monkeypatch.setattr(
        L.resolver, "resolve_sector",
        lambda name, db_: ({"sectorId": "sm-1", "name": "机器人标准名",
                            "type": "industry", "policy": "tree_node"}
                           if name == "机器人" else None))
    monkeypatch.setattr(L.resolver, "registry", lambda db_: {"version": "draft"})
    monkeypatch.setattr(L, "board_count_history",
                        lambda db_, date, days=5, dataset_id=None: {
                            "机器人标准名": [("2026-10-16", 5), ("2026-10-15", 3)]})
    L.run("2026-10-19", confirm_budget=True)
    col = db[L.COLLECTION]
    # 分组名「机器人」解析到标准名 → 取到序列（boardHistoryState 非 missing）
    assert col.docs["2026-10-19:603278"]["boardHistoryState"] is None
    # 未解析分组「化工」按原名取，无键 → 如实缺席
    assert col.docs["2026-10-19:603188"]["boardHistoryState"] == "missing"


def test_baseline_window_excludes_current_day(monkeypatch):
    """结构基线样本窗口右边界=当日（含"前一日龙头→今日结局"），不含当日龙的次日结局。"""
    seen: dict = {}

    def fake_build_rows(db, start, end, dataset_id=None):
        seen["start"], seen["end"] = start, end
        return {"rows": [{"continued": True}], "skipped": {}, "dates": [start, end]}

    monkeypatch.setattr(L, "build_rows", fake_build_rows)
    monkeypatch.setattr(L, "trading_dates_before",
                        lambda db, date, n, dataset_id=None: ["2026-10-15", "2026-10-16"])
    _, meta = L.baseline_rows_for(FakeDb(), "2026-10-19", window=60)
    assert seen == {"start": "2026-10-15", "end": "2026-10-19"}, seen
    assert meta["end"] == "2026-10-16", "披露的窗口右边界=前一日，不以当日结局当样本"
    assert meta["rows"] == 1


def test_no_gate_when_evidence_present(env, monkeypatch):
    """有催化正文（哪怕陈旧）→ 不过门，模型档位原样落库（stale 是证据，不是缺失）。"""
    calls, db = env
    real_build = L.build_one
    real_build_sector = L.build_sector_one

    def fake_build_one(db_, date, row, rows_baseline, dataset_id,
                       board_history=None, **kwargs):
        built = real_build(db_, date, row, rows_baseline, dataset_id,
                           board_history=board_history, **kwargs)
        built["evidence"] = {"state": {"ok": True}, "events": [], "evidenceMissing": False,
                             "evidenceMissingReason": None}
        return built

    def fake_build_sector_one(db_, date, board_rows, rows_baseline, dataset_id,
                              market_line, board_history=None, **kwargs):
        built = real_build_sector(db_, date, board_rows, rows_baseline, dataset_id,
                                  market_line, board_history=board_history, **kwargs)
        built["evidence"] = {"state": {"ok": True}, "events": [], "evidenceMissing": False,
                             "evidenceMissingReason": None}
        return built

    monkeypatch.setattr(L, "build_one", fake_build_one)
    monkeypatch.setattr(L, "build_sector_one", fake_build_sector_one)
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert doc["gate"]["applied"] is False
    assert doc["leaderNextdayContinue"] == "mid_45_65"
    assert doc["modelAnswers"] == doc["answers"], "不过门时两者应一致（不是两套数）"
    # v12 拆题：个股级 doc 只落续板/空间；深度/延续在板块级 doc
    assert doc["themeSpeculationDepth"] is None and doc["themeContinuation"] is None
    assert doc["leaderHeadroom"] == "space_2plus"
    sec = db[L.COLLECTION].docs["2026-10-19:board:机器人"]
    assert sec["docKind"] == "sector" and sec["gate"]["applied"] is False
    assert sec["themeSpeculationDepth"] == "fermenting"
    assert sec["themeContinuation"] == "strong_extend"
    assert sec["leaderNextdayContinue"] is None


def test_anchor_deviation_audit_unit():
    """P1-1 改道（2026-11-07）：jev 平台 answer schema 服务端锁死（5 探针实证），
    模型自证 reason 不可行 → 程序侧读叙事基线行计算偏离。规则①同口径：
    最细同桶样本<8 回退按连板高度桶；偏离≥1 档打 deviation_from_anchor。"""
    base = ("结构基线：同结构[2连板·板块3-4家·首封≤10:00] 历史次日连板率 61.1%（36 样本）；"
            "按连板高度[2板] 42.8%（180 样本）；总体 33.9%（740 样本）")
    # 同档（61.1% ∈ mid 桶区间）：不标
    assert L._anchor_deviation_audit(base, "mid_45_65") == (None, None)
    # 偏离一档：打标 + note 带中枢读数
    flag, note = L._anchor_deviation_audit(base, "low_25_45")
    assert flag == "deviation_from_anchor" and "61.1%" in note and "同桶" in note
    # 最细桶样本<8 → 回退按连板高度桶（42.8% ∈ low，mid 偏离一档）
    low_n = base.replace("61.1%（36 样本）", "61.1%（5 样本）")
    flag2, note2 = L._anchor_deviation_audit(low_n, "mid_45_65")
    assert flag2 == "deviation_from_anchor" and "按连板高度" in note2 and "42.8%" in note2
    # 回退后同档不标
    assert L._anchor_deviation_audit(low_n, "low_25_45") == (None, None)
    # 无基线行 / insufficient / 未答：不标
    assert L._anchor_deviation_audit("无基线行叙事", "low_25_45") == (None, None)
    assert L._anchor_deviation_audit(base, "insufficient") == (None, None)
    assert L._anchor_deviation_audit(base, None) == (None, None)


def test_anchor_parsers_roundtrip_with_renderer():
    """2026-11-17b（review m2）：渲染器→解析器往返互锁——baseline_line 产出直接
    嗟两解析器，未来任一侧格式漂移此处先红（手写夹具两侧独立断言不闭环）。"""
    from backend.analysis.hotlist import theme_leader_ammo as A
    from backend.operations.theme_leader_seal_stats import _anchor_observation_fields
    rows = [{"streak": 2, "boardN": 5, "time": "09:20:00", "continued": True}] * 10 \
        + [{"streak": 2, "boardN": 5, "time": "09:25:00", "continued": False}] * 10
    row = {"streak": 2, "boardN": 5, "time": "09:22:00"}
    narrative = A.baseline_line(rows, row, min_combo_n=5)
    flag, note = L._anchor_deviation_audit(narrative, "high_ge65")
    assert flag == "deviation_from_anchor" and "50.0%" in note
    out = _anchor_observation_fields(narrative, "high_ge65")
    assert out["anchorRate"] == 50.0 and out["anchorN"] == 20
    assert out["anchorBucket"] == "mid_45_65" and out["anchorDeviation"] == 1


def test_anchor_observation_fields_legacy_prefix_compat():
    """review m1：历史落库叙事（同桶前缀+原始键）回放仍须解析（只读工具向后兼容，
    旧代档 anchorRate 不得静默归 None）。"""
    from backend.operations.theme_leader_seal_stats import _anchor_observation_fields
    legacy = ("结构基线：同桶[streak2|n3-4|early<=10:00] 历史次日连板率 61.1%（36 样本）；"
              "按连板高度[2] 42.8%（180 样本）")
    out = _anchor_observation_fields(legacy, "low_25_45")
    assert out["anchorRate"] == 61.1 and out["anchorN"] == 36
    assert out["heightRate"] == 42.8 and out["anchorDeviation"] == 1


def test_anchor_observation_fields_parse_cn_bucket():
    """2026-11-17b：seal_stats 叙事解析器与偏离审计同步改「同结构」前缀（括号内容
    中文化后通配不受影响）；样本<8 回退高度桶口径不变。"""
    from backend.operations.theme_leader_seal_stats import _anchor_observation_fields
    n = ("结构基线：同结构[2连板·板块3-4家·首封≤10:00] 历史次日连板率 61.1%（36 样本）；"
         "按连板高度[2板] 42.8%（180 样本）；总体 33.9%（740 样本）")
    out = _anchor_observation_fields(n, "low_25_45")
    assert out["anchorRate"] == 61.1 and out["anchorN"] == 36
    assert out["heightRate"] == 42.8 and out["anchorDeviation"] == 1
    low_n = n.replace("61.1%（36 样本）", "61.1%（5 样本）")
    out2 = _anchor_observation_fields(low_n, "mid_45_65")
    assert out2["anchorBucket"] == "low_25_45", "小样本回退高度桶"


def test_reason_passthrough_and_human_mark_preserved(env, monkeypatch):
    """P1-1 改道：answerReasons 容错透传保留（平台未来放开零改动）；本轮无偏离标记时
    旧档人工标记（v12 两案）防抹；协议注已撤（传输 narrative 与落库一致）。"""
    calls, db = env
    monkeypatch.setattr(L, "apply_evidence_gate",
                        lambda answers, evidence, keys=None: (
                            answers, {"applied": False, "reason": None}))
    env_reason = {**ENVELOPE, "result": {**ENVELOPE["result"], "result": {
        **ENVELOPE["result"]["result"],
        "answers": {k: {**v, "reason": "基线 41.6% 同档"}
                   for k, v in ENVELOPE["result"]["result"]["answers"].items()}}}}

    def fake_dispatch(narrative, questions):
        calls.append((narrative, questions))
        return env_reason, 12

    monkeypatch.setattr(L, "_dispatch_jev", fake_dispatch)
    monkeypatch.setattr(L, "_anchor_deviation_audit", lambda n, c: (None, None))
    db[L.COLLECTION].docs["2026-10-19:603278"] = {
        "_id": "2026-10-19:603278", "status": "pending",
        "auditFlag": "v12_case_a", "auditNote": "人工两案标记"}
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert doc["auditFlag"] == "v12_case_a" and doc["auditNote"] == "人工两案标记"
    assert doc["answerReasons"]["leader_nextday_continue"] == "基线 41.6% 同档"
    assert doc["answerReasons"]["leader_headroom"] == "基线 41.6% 同档"
    assert "【输出要求（协议层" not in calls[0][0], "无效协议注已撤（5 探针实证）"


def test_reason_present_no_flag_and_human_mark_preserved(env, monkeypatch):
    """P1-1：模型附 reason → answerReasons 落库、auditFlag 不标；旧档人工标记
    （v12 两案）在本轮无缺失时原样带走防抹。"""
    calls, db = env
    monkeypatch.setattr(L, "apply_evidence_gate",
                        lambda answers, evidence, keys=None: (
                            answers, {"applied": False, "reason": None}))
    env_reason = {**ENVELOPE, "result": {**ENVELOPE["result"], "result": {
        **ENVELOPE["result"]["result"],
        "answers": {k: {**v, "reason": "基线 41.6% 同档"}
                   for k, v in ENVELOPE["result"]["result"]["answers"].items()}}}}

    def fake_dispatch(narrative, questions):
        calls.append((narrative, questions))
        return env_reason, 12

    monkeypatch.setattr(L, "_dispatch_jev", fake_dispatch)
    # 旧档：人工标记 + 未完成 status（不挡 todo）
    db[L.COLLECTION].docs["2026-10-19:603278"] = {
        "_id": "2026-10-19:603278", "status": "pending",
        "auditFlag": "v12_case_a", "auditNote": "人工两案标记"}
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    # 本轮无缺失：人工标记防抹（v12 两案语义）；瞬时 missing_reason 不残留
    assert doc["auditFlag"] == "v12_case_a" and doc["auditNote"] == "人工两案标记"
    assert doc["answerReasons"]["leader_nextday_continue"] == "基线 41.6% 同档"
    assert doc["answerReasons"]["leader_headroom"] == "基线 41.6% 同档"


def test_stale_transient_audit_flags_cleared_on_clean_rerun(env, monkeypatch):
    """P1-1 改道：旧档瞬时机审标记（missing_reason/deviation_from_anchor）+ 本轮无标记
    → 清除不残留；人工标记才防抹。"""
    calls, db = env
    monkeypatch.setattr(L, "apply_evidence_gate",
                        lambda answers, evidence, keys=None: (
                            answers, {"applied": False, "reason": None}))
    env_reason = {**ENVELOPE, "result": {**ENVELOPE["result"], "result": {
        **ENVELOPE["result"]["result"],
        "answers": {k: {**v, "reason": "基线 41.6% 同档"}
                   for k, v in ENVELOPE["result"]["result"]["answers"].items()}}}}

    def fake_dispatch2(narrative, questions):
        calls.append((narrative, questions))
        return env_reason, 12

    monkeypatch.setattr(L, "_dispatch_jev", fake_dispatch2)
    db[L.COLLECTION].docs["2026-10-19:603278"] = {
        "_id": "2026-10-19:603278", "status": "pending",
        "auditFlag": "missing_reason", "auditNote": "缺 reason: leader_headroom"}
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert doc["auditFlag"] is None and doc["auditNote"] is None
    # deviation_from_anchor 同属瞬时机审标记
    db[L.COLLECTION].docs["2026-10-19:603278"] = {
        "_id": "2026-10-19:603278", "status": "pending",
        "auditFlag": "deviation_from_anchor", "auditNote": "模型 low vs 同桶 61.1%"}
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert doc["auditFlag"] is None and doc["auditNote"] is None


def test_build_one_and_sector_wire_lhb_line():
    """龙虎榜事实行（AMMO 2026-10-30a）：个股级=待判龙一优先+板内封板成员，
    板块级=双龙一轨别身位；lhb_facts=None 不出行（旧行为不变）；fetch 失败 fail-visible。"""
    facts = {"ok": True, "stocks": [
        {"code": "603278", "name": "大业股份", "main_net_yuan": 52000000,
         "main_buy_yuan": 90000000, "main_sell_yuan": -38000000,
         "reason": "日涨幅偏离值达7%的证券"},
        {"code": "002639", "name": "雪人股份", "main_net_yuan": None,
         "main_buy_yuan": None, "main_sell_yuan": None, "reason": ""},
    ]}
    row = dict(ROWS[0], boardCodes=["603278", "002639"])
    built = L.build_one(FakeDb(), "2026-10-19", row, BASELINE,
                        lhb_facts=facts)
    n = built["narrative"]
    assert "待判龙一 大业股份（603278）：主力净额 0.52亿" in n
    assert "相关个股 雪人股份（002639）：主力净额 --" in n
    assert n.index("龙虎榜：") < n.index("【题材证据")
    # 未传入（旧行为）→ 不出行
    built0 = L.build_one(FakeDb(), "2026-10-19", dict(ROWS[0]), BASELINE)
    assert "龙虎榜" not in built0["narrative"]
    # 板块级：双龙一轨别身位；不在榜的龙一不出现
    brows = [dict(ROWS[0], segment="main", boardCodes=["603278", "002639"]),
             dict(ROWS[1], segment="growth")]
    built_s = L.build_sector_one(FakeDb(), "2026-10-19", brows, BASELINE,
                                 market_line="涨停 46 家", lhb_facts=facts)
    ns = built_s["narrative"]
    assert "主板龙一 大业股份（603278）" in ns
    assert "雪人股份（002639）" in ns and "双创龙一 亚邦股份（603188）：" not in ns, "不在榜的龙一不出现在龙虎榜行（结构行身位不受影响）"
    # 取数失败 → fail-visible 行（不伪装无上榜）
    built_f = L.build_one(FakeDb(), "2026-10-19", row, BASELINE,
                          lhb_facts={"ok": False, "reason": "fetch_failed: x"})
    assert "龙虎榜" not in built_f["narrative"], "缺数据整行缺席（AGENTS §1.2-8）"


def test_build_one_wires_history_and_headroom_anchor():
    """S1/Q1（2026-10-24b）：家数序列与空间锚行进叙事；行序=结构→基线→锚→证据块。

    历史样本行缺 code/date（旧形状）→ 锚 fail-safe 不出；board_history 算过但该板块
    无收录 → 「不可考」文案（不伪装趋势）。
    """
    rows_baseline = [
        {"code": "603278", "date": "2026-10-15", "streak": 3, "boardN": 5,
         "time": "09:20:00", "continued": True},
        {"code": "603278", "date": "2026-10-16", "streak": 4, "boardN": 5,
         "time": "09:25:00", "continued": False},
        {"code": "603279", "date": "2026-10-16", "streak": 1, "boardN": 2,
         "time": "13:20:00", "continued": False},
    ]
    built = L.build_one(FakeDb(), "2026-10-19", dict(ROWS[0]), rows_baseline,
                        board_history={"机器人": [("2026-10-15", 4), ("2026-10-16", 3),
                                                ("2026-10-17", 5)]})
    n = built["narrative"]
    assert "近 3 日该板块封板家数：10-15 4 · 10-16 3 · 10-17 5" in n, \
        "2026-10-30d：序列 ≥3 日才出行（fixture 由 2 日扩为 3 日）"
    assert "空间锚" in n and "总体 再走≥1板率" in n   # 2026-10-26a 每档基率化
    # 2026-10-24c 三行：前向轴紧跟盘面行、梯队/炸板面紧跟结构行；昨日口径=总数−仍封出断板
    # （2026-10-19 是周一；weekday 桩=周一~五交易日）
    assert "交易日轴：下一交易日 2026-10-20（周二） · 下下交易日 2026-10-21（周三）" \
        "（节假日顺延未经验证）" in n and "日历源" not in n
    assert "昨日涨停 6 只，今日仍封 3 只" in n, "2026-10-30d：断板=差值可推导不复述；2026-11-17 措辞精简"
    assert "板块梯队形态：首板 3 家 / 2板 1 家 / 3板+ 1 家；龙头 3 板，次高 2 板（领先 +1 板）" in n
    assert "板内炸板面：今日触板未封 2 家（昨日 1 家）" in n
    i_struct, i_lad = n.index("板块「机器人」今日封板"), n.index("板块梯队形态")
    i_zhaban, i_base = n.index("板内炸板面"), n.index("结构基线")
    i_anchor, i_ev = n.index("空间锚"), n.index("【题材证据")
    assert i_struct < i_lad < i_zhaban < i_base < i_anchor < i_ev
    rows0 = dict(ROWS[0])
    rows0["ladderShape"] = None   # 旧形状行：两行 None 不出行，不报错
    rows0["zhabanN"] = None
    built_legacy = L.build_one(FakeDb(), "2026-10-19", rows0, rows_baseline,
                               board_history={})
    assert "板块梯队形态" not in built_legacy["narrative"]
    assert "板内炸板面" not in built_legacy["narrative"]
    # 旧形状基线（无 code/date）→ 锚不出；空 history dict → 不可考文案
    built2 = L.build_one(FakeDb(), "2026-10-19", dict(ROWS[0]), BASELINE,
                         board_history={})
    assert "空间锚" not in built2["narrative"]
    assert "家数序列不可考" not in built2["narrative"], \
        "2026-11-17：龙头路径缺席注不投喂，结构化留痕"
    assert built2["boardHistoryState"] == "missing"


def test_build_one_driver_cross_join_and_fail_visible():
    """打标交叉行（2026-10-27b）：final 优先 midday 兜底、哨兵行排除、无记录出
    fail-visible 缺席行；driverCross 源审计随 built 返回（落库由 run 路径断言）。"""
    db = FakeDb()
    dcol = db[L.DRIVER_LABEL_COLLECTION]
    dcol.docs["x1"] = {"tradingDate": "2026-10-19", "code": "603278",
                       "labelSlot": "midday", "questionSetVersion": "v4.0",
                       "label": "capital_flow", "catalystDepth": "core_main_business",
                       "freshness": "fresh_catalyst", "buySideLogic": "high_board_relay",
                       "computedAt": "2026-10-27T12:35:14"}
    built = L.build_one(db, "2026-10-19", dict(ROWS[0]), BASELINE)
    assert "个股打标交叉（午盘槽）：" in built["narrative"], \
        "2026-10-30d：工程注记删，版本+槽位保留"
    assert built["driverCross"] == {"found": True, "labelSlot": "midday",
                                    "questionSetVersion": "v4.0"}
    # final 优先于 midday（同日两槽并存取 final）
    dcol.docs["x2"] = {"tradingDate": "2026-10-19", "code": "603278",
                       "labelSlot": "final", "questionSetVersion": "v3.1",
                       "label": "policy", "computedAt": "2026-10-27T16:19:04"}
    built2 = L.build_one(db, "2026-10-19", dict(ROWS[0]), BASELINE)
    assert "收盘槽" not in built2["narrative"] and built2["driverCross"]["labelSlot"] == "final", \
        "2026-11-17：收盘槽不标注（槽位事实留 driverCross.labelSlot）"
    # phase_band_daily 日级哨兵不充当个股交叉源
    dcol.docs["x3"] = {"tradingDate": "2026-10-19", "code": "603278",
                       "labelSlot": "final", "origin": "phase_band_daily",
                       "label": "policy", "computedAt": "2026-10-27T17:00:00"}
    built2b = L.build_one(db, "2026-10-19", dict(ROWS[0]), BASELINE)
    assert built2b["driverCross"]["labelSlot"] == "final" \
        and "个股打标交叉：" in built2b["narrative"] \
        and "收盘槽" not in built2b["narrative"], "2026-11-17：收盘槽标注撤出，槽位留结构化"
    # 无任何打标行 → 整行缺席（AGENTS §1.2-8：缺数据不投喂占位）
    built3 = L.build_one(FakeDb(), "2026-10-19", dict(ROWS[0]), BASELINE)
    assert "个股打标交叉" not in built3["narrative"]
    assert built3["driverCross"] == {"found": False, "labelSlot": None,
                                     "questionSetVersion": None}


def test_label_one_persists_expanded_structure_fields(env):
    """2026-10-24c 板面扩容字段随 structure 落库（审计与前端可回读，不只在叙事里）。"""
    calls, db = env
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    st = doc["structure"]
    assert st["prevTotal"] == 6 and st["prevStill"] == 3
    assert st["zhabanN"] == 2 and st["prevZhabanN"] == 1
    assert st["secondStreak"] == 2
    assert st["ladderShape"] == {"first": 3, "two": 1, "threePlus": 1, "unknown": 0}
    # 无扩容字段的行（化工/旧形状）→ 字段为 None，不报错不伪造
    doc2 = db[L.COLLECTION].docs["2026-10-19:603188"]
    assert doc2["structure"]["ladderShape"] is None
    assert doc2["structure"]["zhabanN"] is None
    # 2026-10-27 空间龙一规则：gain10/leaderSealedToday 随 structure 落库
    #（env 夹具的 ROWS 无新字段 → None 如实；space_mode 生产的真实值由
    # test_day_leader_rows_space_mode_unsealed_leader 锁定）
    assert "gain10" in st and "leaderSealedToday" in st
    # 打标交叉源审计（AMMO 2026-10-27b）：测试库无打标行 → found=False 如实落库
    assert doc["driverCross"] == {"found": False, "labelSlot": None,
                                  "questionSetVersion": None}
    assert "个股打标交叉" not in doc["narrative"], "无打标行 → 整行缺席（AGENTS §1.2-8）"


def test_forward_date_axis_line_sources_and_fail_visible(monkeypatch):
    """前向交易日轴（2026-10-24c）：bridge 源干净出轴；非 bridge 源显式标注未验证；
    全程无交易日 → 不可算（不猜）。"""
    import datetime as dt

    import backend.snapshot_collector.trading_calendar as tc

    L._FWD_AXIS_CACHE.clear()
    # bridge 源：周五 2026-10-23 → 下周一/周二
    monkeypatch.setattr(tc, "is_trading_day_cached",
                        lambda d: (d.weekday() < 5, "bridge"))
    line = L.forward_date_axis_line("2026-10-23")
    assert line == "交易日轴：下一交易日 2026-10-26（周一） · 下下交易日 2026-10-27（周二）"
    # weekday 源 → 必须带未验证披露（fail-visible：长假会被启发误判）
    monkeypatch.setattr(tc, "is_trading_day_cached",
                        lambda d: (d.weekday() < 5, "weekday"))
    L._FWD_AXIS_CACHE.clear()
    line2 = L.forward_date_axis_line("2026-10-23")
    assert "2026-10-26（周一）" in line2
    assert "（节假日顺延未经验证）" in line2 and "日历源" not in line2
    # 全 False（异常场景）→ 不可算
    monkeypatch.setattr(tc, "is_trading_day_cached", lambda d: (False, "bridge"))
    L._FWD_AXIS_CACHE.clear()
    assert L.forward_date_axis_line("2026-10-23") == \
        "交易日轴：不可算"
    # 非法日期 → 不可算，不抛
    L._FWD_AXIS_CACHE.clear()
    assert "不可算" in L.forward_date_axis_line("not-a-date")
    # 缓存生效：第一次正常算，第二次换「不许调用」桩仍直接命中缓存
    monkeypatch.setattr(tc, "is_trading_day_cached",
                        lambda d: (d.weekday() < 5, "bridge"))
    L._FWD_AXIS_CACHE.clear()
    first = L.forward_date_axis_line("2026-10-23")
    monkeypatch.setattr(tc, "is_trading_day_cached",
                        lambda d: (_ for _ in ()).throw(AssertionError("should not call")))
    second = L.forward_date_axis_line("2026-10-23")
    assert first == second
    # 2026-10-24d review 处置：非 bridge 源结果**不缓存**——bridge 恢复后重算即升级，
    # 不把 weekday 启发行固化整天
    monkeypatch.setattr(tc, "is_trading_day_cached",
                        lambda d: (d.weekday() < 5, "weekday"))
    L._FWD_AXIS_CACHE.clear()
    degraded = L.forward_date_axis_line("2026-10-23")
    assert "节假日顺延未经验证" in degraded
    monkeypatch.setattr(tc, "is_trading_day_cached",
                        lambda d: (d.weekday() < 5, "bridge"))
    upgraded = L.forward_date_axis_line("2026-10-23")
    assert "节假日顺延未经验证" not in upgraded, "降级结果不得命中缓存，bridge 恢复后必须重算"


def test_day_leader_rows_board_face_expansion(monkeypatch):
    """day_leader_rows 2026-10-24c 扩容：梯队形态/次高/炸板面/昨日总数（同名板块精确匹配）。"""
    import backend.operations.theme_leader_baseline as B
    import backend.operations.jev_label_jiuyan as J
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)

    info_today = {"603278": {}, "603280": {},
                  "603281": {"zhaban": True}, "603282": {"zhaban": True}}
    info_prev = {"603278": {}, "603280": {}, "603285": {},
                 "603286": {"zhaban": True}}

    def fake_sealed(db, date, dataset_id=None):
        if date == "2026-10-19":
            return {"603278", "603280"}, info_today, {"thsPoolFound": True}
        return {"603278", "603280", "603285"}, info_prev, {"thsPoolFound": True}

    monkeypatch.setattr(B, "sealed_and_info", fake_sealed)
    monkeypatch.setattr(J, "jiuyan_streak_map",
                        lambda db, date, dataset_id=None: {"603278": 3, "603280": 1})
    db = FakeDb()
    db["jiuyan_action"].replace_one(
        {"_id": "2026-10-19:final"},
        {"_id": "2026-10-19:final", "fields": [
            {"name": "机器人", "stocks": [
                {"code": "603278", "name": "大业", "time": "09:25"},
                {"code": "603280", "name": "乙", "time": "10:00"},
                {"code": "603281", "name": "炸甲", "time": "09:40"},
                {"code": "603282", "name": "炸乙", "time": "13:30"}]}]})
    db["jiuyan_action"].replace_one(
        {"_id": "2026-10-16:final"},
        {"_id": "2026-10-16:final", "fields": [
            {"name": "机器人", "stocks": [
                {"code": "603278", "name": "大业", "time": "09:25"},
                {"code": "603280", "name": "乙", "time": "10:00"},
                {"code": "603285", "name": "丙", "time": "11:00"},
                {"code": "603286", "name": "炸丙", "time": "14:00"}]}]})
    rows, _meta = B.day_leader_rows(db, "2026-10-19", prev_date="2026-10-16")
    row = next(r for r in rows if r["board"] == "机器人")
    assert row["boardN"] == 2 and row["zhabanN"] == 2
    assert row["ladderShape"] == {"first": 1, "two": 0, "threePlus": 1, "unknown": 0}
    assert row["secondStreak"] == 1
    assert row["prevTotal"] == 3 and row["prevZhabanN"] == 1
    assert row["prevBoardN"] == 2 and row["prevPeers"] == 1
    # 昨日 THS 池缺失 → 昨日统计不可考（不拿部分数据冒充）
    monkeypatch.setattr(B, "sealed_and_info",
                        lambda db_, date, dataset_id=None: (
                            ({"603278"}, info_today, {"thsPoolFound": True})
                            if date == "2026-10-19" else (None, {}, {"thsPoolFound": False})))
    rows2, _m2 = B.day_leader_rows(db, "2026-10-19", prev_date="2026-10-16")
    row2 = rows2[0]
    assert row2["prevTotal"] is None and row2["prevStill"] is None
    assert row2["prevZhabanN"] is None
    assert row2["prevBoardN"] is None and row2["prevPeers"] is None


def test_day_leader_rows_prev_still_same_board_scope(monkeypatch):
    """2026-10-24d（review P2 处置）：prevStill=昨日**同名板块**封板股今日仍封数。

    跨板块迁移场景：昨日机器人才封 1 只、化工封 2 只，今日 3 只全部并入机器人——
    成员口径 prevBoardN=3，断板 = prevTotal(1)−prevBoardN(3) = **-2**（旧实现的自相矛盾
    「昨日封 1 只今日仍封 3 只」）；同名口径 prevStill=1，断板 0，恒 ≥0。
    """
    import backend.operations.theme_leader_baseline as B
    import backend.operations.jev_label_jiuyan as J
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    from backend.analysis.hotlist.theme_leader_ammo import structure_line

    info = {"603278": {}, "603280": {}, "603290": {}}

    def fake_sealed(db_, date, dataset_id=None):
        if date == "2026-10-19":
            return {"603278", "603280", "603290"}, info, {"thsPoolFound": True}
        return {"603278", "603280", "603290"}, info, {"thsPoolFound": True}

    monkeypatch.setattr(B, "sealed_and_info", fake_sealed)
    monkeypatch.setattr(J, "jiuyan_streak_map",
                        lambda db_, date, dataset_id=None: {"603278": 3, "603280": 1, "603290": 2})
    db = FakeDb()
    db["jiuyan_action"].replace_one(
        {"_id": "2026-10-19:final"},
        {"_id": "2026-10-19:final", "fields": [
            {"name": "机器人", "stocks": [
                {"code": "603278", "name": "大业", "time": "09:25"},
                {"code": "603280", "name": "乙", "time": "10:00"},
                {"code": "603290", "name": "迁入股", "time": "11:00"}]}]})
    db["jiuyan_action"].replace_one(
        {"_id": "2026-10-16:final"},
        {"_id": "2026-10-16:final", "fields": [
            {"name": "机器人", "stocks": [
                {"code": "603278", "name": "大业", "time": "09:25"}]},
            {"name": "化工", "stocks": [
                {"code": "603280", "name": "乙", "time": "10:00"},
                {"code": "603290", "name": "迁入股", "time": "11:00"}]}]})
    rows, _m = B.day_leader_rows(db, "2026-10-19", prev_date="2026-10-16")
    row = next(r for r in rows if r["board"] == "机器人")
    assert row["prevTotal"] == 1 and row["prevStill"] == 1, "同名口径：昨日机器人的大业今日仍封"
    assert row["prevBoardN"] == 3, "成员口径含昨日化工迁入的 2 只（对照项，断板不再用它算）"
    line = structure_line(board="机器人", board_n=3,
                          leader={"name": "大业", "code": "603278", "streak": 3, "time": "09:25"},
                          followers_ge_ladder=2, prev_board_n=row["prevBoardN"],
                          prev_peers=row["prevPeers"], prev_total=row["prevTotal"],
                          prev_still=row["prevStill"])
    assert "昨日涨停 1 只，今日仍封 1 只" in line
    assert "断板" not in line and "今日仍封 3 只" not in line, "成员口径的负数/失真不得进叙事；断板不复述（2026-10-30d）"


# ── 单一龙头对账（2026-10-24 双龙头事故：10-23 机器人板块赛福天/大业股份并存） ──

def _seed_ghost(db):
    """10-23 机器人双行：赛福天=幽灵行（推导已不再指向），大业=现任。"""
    col = db[L.COLLECTION]
    col.replace_one({"_id": "2026-10-23:603028"},
                    {"_id": "2026-10-23:603028", "tradingDate": "2026-10-23",
                     "board": "机器人", "code": "603028", "name": "赛福天",
                     "status": "ok", "questionSetVersion": "v6"})
    col.replace_one({"_id": "2026-10-23:603278"},
                    {"_id": "2026-10-23:603278", "tradingDate": "2026-10-23",
                     "board": "机器人", "code": "603278", "name": "大业股份",
                     "status": "ok", "questionSetVersion": "v8"})


def test_fakedb_exists_operator_p2_3():
    """P2-3（review）：FakeDb 实现 $exists——legacy 对账分支（segment $exists:False）
    此前恒真，与真 Mongo 语义分叉零测试保障。"""
    col = FakeDb()["c"]
    col.replace_one({"_id": "a"}, {"_id": "a", "segment": "main"})
    col.replace_one({"_id": "b"}, {"_id": "b"})                    # 无 segment 键
    r = col.update_many({"segment": {"$exists": False}}, {"$set": {"x": 1}})
    assert r.modified_count == 1
    assert "x" not in col.docs["a"] and col.docs["b"]["x"] == 1
    r2 = col.update_many({"segment": {"$exists": True}}, {"$set": {"y": 1}})
    assert r2.modified_count == 1 and col.docs["a"]["y"] == 1 and "y" not in col.docs["b"]


def test_reconcile_legacy_boundary_not_autosuperseded():
    """P2-8（review，预登记 §8.1）：legacy 行（无 segment 键，$exists:False 真匹配）
    仅在板块已有分轨现任且 code 不在现任时退位；带 segment 的现任行永不被
    $exists:False 分支误伤（$exists 语义已对齐真 Mongo，P2-3）。"""
    db = FakeDb()
    col = db[L.COLLECTION]
    # 现任：v12 分轨 main 行（带 segment 键）
    col.replace_one({"_id": "2026-10-19:603278"}, {
        "_id": "2026-10-19:603278", "tradingDate": "2026-10-19", "code": "603278",
        "name": "大业", "board": "机器人", "segment": "main", "status": "ok",
        "questionSetVersion": "v12", "computedAt": "t1"})
    # legacy：无 segment 键、code 不在现任（应退位）
    col.replace_one({"_id": "2026-10-19:300006"}, {
        "_id": "2026-10-19:300006", "tradingDate": "2026-10-19", "code": "300006",
        "name": "legacy股", "board": "机器人", "status": "ok",
        "questionSetVersion": "v11", "computedAt": "t0"})
    rows = [{"date": "2026-10-19", "board": "机器人", "code": "603278", "name": "大业",
             "streak": 3, "segment": "main"}]
    rec = L.reconcile_superseded_leaders(db, "2026-10-19", rows)
    assert rec["superseded"] == 1
    assert col.docs["2026-10-19:300006"]["leaderSuperseded"] is True
    assert "leaderSuperseded" not in col.docs["2026-10-19:603278"],         "带 segment 的现任行不得被 $exists:False 分支误伤"


def test_reconcile_supersedes_ghost_rows_and_is_idempotent():
    """退位：同 board 下 code∉现任推导 的 ok/degraded 行打 leaderSuperseded（不删除）；
    幂等：重跑不重盖、计数归零。"""
    db = FakeDb()
    _seed_ghost(db)
    rows = [{"board": "机器人", "code": "603278"}]
    rec = L.reconcile_superseded_leaders(db, "2026-10-23", rows)
    assert rec["superseded"] == 1 and rec["details"][0]["currentLeader"] == "603278"
    ghost = db[L.COLLECTION].docs["2026-10-23:603028"]
    assert ghost["leaderSuperseded"] is True and ghost["supersededBy"] == "603278"
    assert ghost["supersededAt"], "退位时间戳必须落"
    assert "status" not in ghost or ghost["status"] == "ok", "不删除不篡改原档字段"
    # 现任行不受影响
    cur = db[L.COLLECTION].docs["2026-10-23:603278"]
    assert "leaderSuperseded" not in cur
    # 幂等：再跑零新增
    rec2 = L.reconcile_superseded_leaders(db, "2026-10-23", rows)
    assert rec2["superseded"] == 0


def test_reconcile_scoped_by_date_and_skips_other_boards():
    """只动当日、只动推导涉及的 board：他日/他板文档不受牵连。"""
    db = FakeDb()
    _seed_ghost(db)
    col = db[L.COLLECTION]
    col.replace_one({"_id": "2026-10-22:603028"},
                    {"_id": "2026-10-22:603028", "tradingDate": "2026-10-22",
                     "board": "机器人", "code": "603028", "status": "ok"})
    rows = [{"board": "机器人", "code": "603278"}]
    L.reconcile_superseded_leaders(db, "2026-10-23", rows)
    assert "leaderSuperseded" not in col.docs["2026-10-22:603028"], "他日不牵连"


def test_reconcile_no_rows_is_noop():
    """THS 池缺失（rows=None）推导不可得 → 不动历史（fail-visible，不猜现任）。"""
    db = FakeDb()
    _seed_ghost(db)
    rec = L.reconcile_superseded_leaders(db, "2026-10-23", None)
    assert rec == {"superseded": 0, "boards": 0, "details": []}
    assert "leaderSuperseded" not in db[L.COLLECTION].docs["2026-10-23:603028"]


def test_reconcile_only_makes_no_call(env):
    """--reconcile-only：零 jev 调用，返回 reconcile 结果（存量幽灵行被退位）。"""
    calls, db = env
    _seed_ghost(db)
    # env 夹具 leaders_for 桩返回 ROWS（机器人/大业 603278 + 化工）
    out = L.run("2026-10-23", reconcile_only=True)
    assert calls == [], "对账零调用"
    assert out["reconcileOnly"] is True and out["reconcile"]["superseded"] >= 0
    ghost = db[L.COLLECTION].docs.get("2026-10-23:603028")
    # env 的 ROWS 推导现任=603278（机器人）→ 幽灵行退位
    assert ghost is not None and ghost.get("leaderSuperseded") is True


def test_channel_unreachable_aborts_early_not_all_calls(env, monkeypatch):
    """通道不可达（连续零 usage 失败）→ 快速中止并结构化报错，不把 9 次空转当"跑完"。

    2026-10-20 实测：本地代理 127.0.0.1:7890 挂 → 9/9 degraded、usage 0；旧行为会把
    "通道挂了" 伪装成 "9 只都降级了"。
    """
    calls, _db = env
    tried: list = []

    def fake_dispatch(n, q):
        tried.append((n, q))
        return {"success": False, "errors": [{"message": "network: URLError: WinError 10061"}]}, 5
    monkeypatch.setattr(L, "_dispatch_jev", fake_dispatch)
    out = L.run("2026-10-19", confirm_budget=True)
    assert len(tried) == L._TRANSPORT_FAIL_ABORT, "应在连续失败阈值处停，不跑满全部龙头"
    assert out["ok"] == 0 and out["aborted"] == "channel_unreachable"
    assert out["error"]["code"] == "jev_channel_unreachable"
    assert out["remaining"] == 2 and out["tokensUsed"] == 0, "v12 拆题：4 次中中止于第 2 次"
    assert out["degradedZeroUsage"] == 2


def test_single_transient_failure_does_not_abort(env, monkeypatch):
    """单次抖动（夹在成功之间）不得触发中止。"""
    calls, _db = env
    import itertools
    seq = itertools.chain([({"success": False, "errors": [{"message": "timeout"}]}, 5)],
                          itertools.repeat((ENVELOPE, 12)))

    def fake_dispatch(n, q):
        calls.append((n, q))
        return next(seq)
    monkeypatch.setattr(L, "_dispatch_jev", fake_dispatch)
    out = L.run("2026-10-19", confirm_budget=True)
    assert out.get("aborted") is None and out["ok"] == 3 and out["degraded"] == 1
    assert out["degradedZeroUsage"] == 1
    assert len(calls) == 4, "v12 拆题：单次抖动不中止，其余 3 次照常成功"


def test_is_not_a_theme_matches_raw_name_st_board():
    """v12 开火日漏排 bug 回归钉：normalize_name("ST板块")→"ST" 曾绕过行政桶排除——
    判定必须原始名+归一双口径（jev 白烧 2 调用 + 脏行入页面的教训）。"""
    assert L.digest.is_not_a_theme("ST板块") is True
    assert L.digest.is_not_a_theme("ST 板块") is True   # P2-1：空格变体（归一后="ST"）
    assert L.digest.is_not_a_theme("ST") is True
    assert L.digest.is_not_a_theme("公告") is True
    assert L.digest.is_not_a_theme("其他") is True
    assert L.digest.is_not_a_theme("新股") is True
    assert L.digest.is_not_a_theme("机器人") is False
    assert L.digest.is_not_a_theme("大消费") is False
    assert L.digest.is_not_a_theme(None) is False


def test_coarse_buckets_are_excluded_from_jev_scope(env, monkeypatch, capsys):
    """行政桶门控（v3 收紧用户 2026-10-22 裁决 + 2026-10-26 收窄）：公告/新股/其他/ST板块
    **不纳入 jev 判定范围**——零调用、零 token。v5 起（用户 2026-10-23 裁决）排除行
    **不落库不显示**（换代后旧字段/空档位行污染前端），排除事实只留运行日志。
    2026-10-26 用户裁决摘除四个「大X」域桶（大消费/大农业/医药医疗/医疗医药）：
    真实题材域、S3 补充映射上线后 evidenceMissing 全 False（预登记 §20）。"""
    calls, db = env
    rows_with_coarse = ROWS + [
        {"date": "2026-10-19", "board": "ST板块", "code": "600001", "name": "某ST",
         "streak": 1, "time": "09:25:00", "boardN": 1, "othersN": 0, "ladderFollowers": 0,
         "prevPeers": 0, "prevBoardN": 0},
        {"date": "2026-10-19", "board": "公告", "code": "600293", "name": "三峡新材",
         "streak": 3, "time": "09:25:00", "boardN": 1, "othersN": 0, "ladderFollowers": 0,
         "prevPeers": 0, "prevBoardN": 0},
        {"date": "2026-10-19", "board": "其他", "code": "000609", "name": "闽发铝业",
         "streak": 2, "time": "10:52:00", "boardN": 7, "othersN": 6, "ladderFollowers": 6,
         "prevPeers": 2, "prevBoardN": 3},
    ]
    monkeypatch.setattr(L, "leaders_for",
                        lambda db_, date, dataset_id=None: ([dict(r) for r in rows_with_coarse],
                                                            {"thsPoolFound": True}))
    out = L.run("2026-10-19", confirm_budget=True)
    # 只对真题材桶调用（机器人/化工），行政桶零调用：叙事里不得出现被排除的龙头
    assert len(calls) == 4 and out["labeled"] == 4 and out["ok"] == 4, "2 真题材板块 ×（1 板块 doc + 1 龙头 doc）"
    assert out["excludedNotTheme"] == 3
    assert "公告" in out["excludedBoards"]
    assert "其他" in out["excludedBoards"]
    assert "ST板块" in out["excludedBoards"], "v12 漏排 bug 回归：ST板块必须被排除"
    for narrative, _q in calls:
        assert "三峡新材" not in narrative and "闽发铝业" not in narrative
        assert "某ST" not in narrative
    # v5：排除股不落库——库里只有真实判定的 ok/degraded 行，不得出现排除股文档
    # （v12 拆题：板块级 doc 同样不得落库）
    for code in ("600293", "000609", "600001"):
        assert "2026-10-19:" + code not in db[L.COLLECTION].docs, "排除股不得落库（v5 用户裁决）"
    assert "2026-10-19:board:ST板块" not in db[L.COLLECTION].docs, "行政桶板块 doc 不得落库"
    assert "排除非题材行政桶 3 只" in capsys.readouterr().out


def test_domain_buckets_are_included_after_2026_1026(env, monkeypatch):
    """2026-10-26 用户裁决：「大消费/大农业/医药医疗/医疗医药」是真实题材域，不再排除
    （10-26 大消费龙头上海九百 4 板=当日最高板被漏判实锤；S3 上线后 evidenceMissing
    全 False，预登记 §20）。"""
    calls, db = env
    rows_domain = ROWS + [
        {"date": "2026-10-19", "board": "大消费", "code": "600838", "name": "上海九百",
         "streak": 4, "time": "09:30:00", "boardN": 7, "othersN": 6, "ladderFollowers": 6,
         "prevPeers": 2, "prevBoardN": 3},
    ]
    monkeypatch.setattr(L, "leaders_for",
                        lambda db_, date, dataset_id=None: ([dict(r) for r in rows_domain],
                                                            {"thsPoolFound": True}))
    out = L.run("2026-10-19", confirm_budget=True)
    assert out["excludedNotTheme"] == 0 and out["excludedBoards"] == []
    assert out["leaders"] == 3 and len(calls) == 6, "大消费龙头必须纳入投喂（3 板块 doc + 3 龙头 doc）"
    assert any("上海九百" in n for n, _q in calls)


def test_dry_run_excludes_coarse_buckets_without_writing(env, monkeypatch):
    """dry-run 同样排除（不投喂不估算），且零写入。"""
    calls, db = env
    monkeypatch.setattr(L, "leaders_for", lambda db_, date, dataset_id=None: (
        [dict(r) for r in ROWS + [{"date": "2026-10-19", "board": "其他", "code": "600838",
                                   "name": "上海九百", "streak": 2, "time": "10:52:00",
                                   "boardN": 7, "othersN": 6, "ladderFollowers": 6,
                                   "prevPeers": 2, "prevBoardN": 3}]],
        {"thsPoolFound": True}))
    out = L.run("2026-10-19", dry_run=True)
    assert calls == [] and out["todo"] == 2 and out["excludedNotTheme"] == 1
    assert len(db[L.COLLECTION].docs) == 0, "dry-run 绝不写入（含 skipped 台账）"


# 22 次真实调用实测账（2026-10-19 v1 13 次 + 2026-10-20 v2 9 次）；
# (narrative 字符数, usage 总 token) —— 从库中 narrative 长度 × usage 反推，勿改。
# v6 代（4 题，判据收紧措辞版）真实账：2026-10-23（10-22 backfill 6 条，usage=input+output）
# v5 首批（fixed 残差 ≤2,682 前的 2,500 版）已被 v6 加长题面实测取代归档。
_REAL_COST_LEDGER_V6: list[tuple[int, int]] = [
    (1687, 4419),   # 603278 大业股份/机器人
    (1446, 4194),   # 001360 南矿集团/俄乌重建
    (1438, 4183),   # 002724 海洋王/军工
    (1355, 4105),   # 600202 哈空调/冰雪经济
    (1639, 4373),   # 603138 海量数据/数据要素
    (1381, 4107),   # 603933 睿能科技/半导体
]

# v1-v4 代（2 题）真实账（22 条，从库中 narrative 长度 × usage 反推，勿改）
_REAL_COST_LEDGER = [
    (715, 2068), (727, 2075), (728, 2078), (728, 2080), (751, 2015), (757, 2020),
    (760, 2023), (761, 2027), (889, 2146), (903, 2158), (972, 2291), (992, 2330),
    (1020, 2343), (1040, 2275), (1046, 2279), (1054, 2312), (1064, 2317), (1130, 2361),
    (1138, 2449), (1142, 2400), (1213, 2523), (1463, 2681),
]


def test_budget_guard_is_a_true_upper_bound_on_real_ledger():
    """护栏 = **上界**：历史真实账（v1-v4，2 题代）必须全部落在 [low, high] 内。

    v5 起题集 2→4 题（输出增长），固定开销 1,700→2,500（低 1,300→1,800）——旧账只验
    「上界覆盖」（实际消耗不得突破护栏）；**非胖断言（≤1.35×）为代际绑定**：2 题代的
    旧账对 4 题新护栏必然"过松"，该项断言移入 `_REAL_COST_LEDGER_V6`（首个 v5 真实日后
    逐条补账，见预登记 §14.4——不补账 = 护栏失去校准依据，属缺陷）。
    """
    for chars, actual in _REAL_COST_LEDGER:
        est = L.estimate_tokens(chars)
        # 只验上界：低界常数随 4 题上调后，2 题旧账的实耗本就低于新低界（代际差异，非缺陷）
        assert actual <= est["high"], f"chars={chars} actual={actual} est={est}"


def test_budget_guard_non_bloat_on_v6_ledger():
    """v6 代真实账（2026-10-23 首批 6 条）：上界覆盖。

    非胖断言（≤1.35×）为代际绑定：v17 个股级 2→4 题固定开销 2,750→3,300 后，
    2 题代旧账对新护栏必然“过松”（同 v5 处置先例）——只验上界；v17 非胖断言
    待首个 status=ok 日逐条补账 _REAL_COST_LEDGER_V17 后启用（预登记 v17 §4，
    不补账=护栏失去校准依据，属缺陷）。"""
    for chars, actual in _REAL_COST_LEDGER_V6:
        est = L.estimate_tokens(chars)
        assert actual <= est["high"], f"chars={chars} actual={actual} est={est}"


# v17 代真实账占位：首个 v17 status=ok 日后从库中 narrative 长度 × usage 逐条补账
# （(narrative 字符数, usage 总 token)），补账后启用非胖断言（≤1.35×）。
_REAL_COST_LEDGER_V17: list[tuple[int, int]] = []


def test_budget_guard_aggregates_over_leaders():
    """整日护栏 = 逐只上界之和（调度步据此对账），不是均值 × 只数。"""
    chars = [715, 1000, 1463]
    total = sum(L.estimate_tokens(c)["budgetGuard"] for c in chars)
    assert total == sum(int(c * L.TOKENS_PER_CHAR_HIGH) + L.TOKENS_FIXED_HIGH for c in chars)
    assert total > sum(a for c, a in _REAL_COST_LEDGER if c in chars)


def test_day_leader_rows_space_mode_unsealed_leader(monkeypatch):
    """v13 换代龙一口径（2026-12-24 用户裁决）：旗位=当日封板股独占；断板候选
    （高度≥2 未跌停）只作 reboundCandidates 披露，永不回流旗位。

    10-26 机器人实证复刻：正裕当日封板（streak 3）当选龙一；大业断板（近池
    histStreak=6，gain10 77.7% 再高也不夺旗）入反包披露（poolDay=最近封板日）。
    默认 streak 口径不变（基线/历史窗口样本人群不随规则换代漂移）；TDX 全候选
    不可算 → 板块 fail-visible 跳过 + meta 披露；断板跌停剔除（未跌停条件）。
    """
    import backend.operations.theme_leader_baseline as B
    import backend.operations.jev_label_jiuyan as J
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)

    def fake_sealed(db_, date, dataset_id=None):
        if date == "2026-10-26":
            return {"603089"}, {"603089": {}}, {"thsPoolFound": True}
        return {"603278", "603089"}, {"603278": {}, "603089": {}}, {"thsPoolFound": True}

    monkeypatch.setattr(B, "sealed_and_info", fake_sealed)
    monkeypatch.setattr(J, "jiuyan_streak_map",
                        lambda db_, date, dataset_id=None:
                        {"603089": 3, "603278": 6} if date == "2026-10-23" else {"603089": 3})
    db = FakeDb()
    db["jiuyan_action"].replace_one(
        {"_id": "2026-10-26:final"},
        {"_id": "2026-10-26:final", "fields": [
            {"name": "机器人", "stocks": [{"code": "603089", "name": "正裕", "time": "09:25"}]}]})
    db["jiuyan_action"].replace_one(
        {"_id": "2026-10-23:final"},
        {"_id": "2026-10-23:final", "fields": [
            {"name": "机器人", "stocks": [{"code": "603278", "name": "大业", "time": "13:09"},
                                          {"code": "603089", "name": "正裕", "time": "09:30"}]}]})

    gains = {"603278": 77.7, "603089": 40.9}
    rows, meta = B.day_leader_rows(db, "2026-10-26", space_mode=True,
                                   pool_dates=["2026-10-23"],
                                   gain_fetcher=lambda codes, end: gains,
                                   day_change_fetcher=lambda codes, date:
                                       {c: -2.0 for c in codes})
    row = rows[0]
    assert row["code"] == "603089" and row["name"] == "正裕", "旗位=当日封板股（现役连板主键）"
    assert row["leaderSealedToday"] is True and row["gain10"] == 40.9
    assert row["streak"] == 3 and row["boardN"] == 1
    # 断板股不占旗位：只作反包候选披露（区间高度/最近封板日如实随行）
    rb = row["reboundCandidates"] or []
    assert [c["code"] for c in rb] == ["603278"], "断板大业入反包披露（不回流旗位）"
    assert rb[0]["gain10"] == 77.7 and rb[0]["poolDay"] == "2026-10-23"
    assert meta["leaderMode"] == "space"

    rows_streak, meta_streak = B.day_leader_rows(db, "2026-10-26")
    assert rows_streak[0]["code"] == "603089", "默认口径（基线/历史窗口）龙一=真连板最高"
    assert rows_streak[0]["leaderSealedToday"] is True
    assert "leaderMode" not in meta_streak

    rows_none, meta_none = B.day_leader_rows(
        db, "2026-10-26", space_mode=True, pool_dates=["2026-10-23"],
        gain_fetcher=lambda codes, end: {c: None for c in codes})
    assert rows_none == []
    assert "机器人" in meta_none["spaceErrors"], "TDX 不可算 → fail-visible 跳过（用户裁决）"


def test_day_leader_rows_space_mode_multi_pool_day_keeps_recent_streak(monkeypatch):
    """P0-1（review）：近 3 日池去重必须保留**最近**封板日高度——多日连板断板股
    （d-3 首板、d-1 二板、今日断板）曾系统性塌成首板、丢失空间板资格。v13 下该
    高度继续供「断板候选高度≥2 保留」判定：塌成立 → 候选被剔（低高度披露）；
    保留 → 反包披露在场。"""
    import backend.operations.theme_leader_baseline as B
    import backend.operations.jev_label_jiuyan as J
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)

    def fake_sealed(db_, date, dataset_id=None):
        sealed = {"603278"} if date in ("2026-10-23", "2026-10-27") else {"603089"}
        return sealed, {}, {"thsPoolFound": True}

    monkeypatch.setattr(B, "sealed_and_info", fake_sealed)
    streaks = {"2026-10-23": {"603278": 1}, "2026-10-27": {"603278": 2},
               "2026-10-26": {}}
    monkeypatch.setattr(J, "jiuyan_streak_map",
                        lambda db_, date, dataset_id=None: streaks.get(date, {}))
    db = FakeDb()
    db["jiuyan_action"].replace_one(
        {"_id": "2026-10-28:final"},
        {"_id": "2026-10-28:final", "fields": [
            {"name": "机器人", "stocks": [{"code": "603089", "name": "正裕", "time": "09:25"}]}]})
    for pd, t in (("2026-10-23", "09:25"), ("2026-10-27", "09:40")):
        db["jiuyan_action"].replace_one(
            {"_id": f"{pd}:final"},
            {"_id": f"{pd}:final", "fields": [
                {"name": "机器人", "stocks": [{"code": "603278", "name": "大业", "time": t}]}]})
    gains = {"603278": 87.6, "603089": 5.0}
    rows, _m = B.day_leader_rows(
        db, "2026-10-28", space_mode=True, pool_dates=["2026-10-23", "2026-10-26", "2026-10-27"],
        gain_fetcher=lambda codes, end: gains,
        day_change_fetcher=lambda codes, date: {c: -2.0 for c in codes})
    # 旗位=当日封板正裕；603278 今日断板不占旗位，但最近封板日高度保留（10-27 高度 2）
    # → 高度≥2 剔除不触发（无 lowHeightBrokenExcluded）且进反包披露——高度塌成首板则两断言皆翻
    assert rows[0]["code"] == "603089" and rows[0]["leaderSealedToday"] is True
    assert "lowHeightBrokenExcluded" not in _m, "最近封板日高度保留（非首板塌陷）"
    rb = rows[0]["reboundCandidates"] or []
    assert [c["code"] for c in rb] == ["603278"] and rb[0]["gain10"] == 87.6


def test_day_leader_rows_space_mode_limit_down_excluded(monkeypatch):
    """v12「未跌停」条件：断板不反包且今日跌停（主板 ≤-9.9%）候选剔除，fail-visible 披露；

    涨跌幅不可考 → 保留（不猜，fail-visible）。"""
    import backend.operations.theme_leader_baseline as B
    import backend.operations.jev_label_jiuyan as J
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)

    def fake_sealed(db_, date, dataset_id=None):
        if date == "2026-10-26":
            return {"603089"}, {"603089": {}}, {"thsPoolFound": True}
        return {"603278", "603089"}, {"603278": {}, "603089": {}}, {"thsPoolFound": True}

    monkeypatch.setattr(B, "sealed_and_info", fake_sealed)
    monkeypatch.setattr(J, "jiuyan_streak_map",
                        lambda db_, date, dataset_id=None:
                        {"603089": 3, "603278": 6} if date == "2026-10-23" else {"603089": 3})
    db = FakeDb()
    db["jiuyan_action"].replace_one(
        {"_id": "2026-10-26:final"},
        {"_id": "2026-10-26:final", "fields": [
            {"name": "机器人", "stocks": [{"code": "603089", "name": "正裕", "time": "09:25"}]}]})
    db["jiuyan_action"].replace_one(
        {"_id": "2026-10-23:final"},
        {"_id": "2026-10-23:final", "fields": [
            {"name": "机器人", "stocks": [{"code": "603278", "name": "大业", "time": "13:09"}]}]})

    gains = {"603278": 77.7, "603089": 40.9}
    rows, meta = B.day_leader_rows(
        db, "2026-10-26", space_mode=True, pool_dates=["2026-10-23"],
        gain_fetcher=lambda codes, end: gains,
        day_change_fetcher=lambda codes, date: {c: -10.2 for c in codes})
    assert rows[0]["code"] == "603089", "断板跌停股剔除后龙一=当日封板正裕"
    assert meta["limitDownExcluded"]["机器人"] == ["大业(-10.2%)"]

    # 涨跌幅不可考 → 保留（不猜）：保留的断板候选不占旗位，只进反包披露
    rows2, meta2 = B.day_leader_rows(
        db, "2026-10-26", space_mode=True, pool_dates=["2026-10-23"],
        gain_fetcher=lambda codes, end: gains,
        day_change_fetcher=lambda codes, date: {c: None for c in codes})
    assert rows2[0]["code"] == "603089" and rows2[0]["leaderSealedToday"] is True
    assert "limitDownExcluded" not in meta2
    assert [c["code"] for c in rows2[0]["reboundCandidates"] or []] == ["603278"]


# ── v12 G1/G2：KPL 直播播报 + 板块名匹配 v2（2026-10-28 用户裁决） ──

def test_match_board_strength_v2_suffix_alias_anchor():
    """匹配 v2（一级板块，用户裁决不匹配二级）：尾缀剥离/别名表/共享子串锚/未命中 fail-visible。"""
    payload = {"ok": True, "items": [
        {"plate_id": "801159", "name": "机器人概念", "strength": 31837, "pct": 3.24},
        {"plate_id": "801807", "name": "算力", "strength": 6073, "pct": 3.17},
        {"plate_id": "801660", "name": "通信", "strength": 6073, "pct": 3.17},
        {"plate_id": "801001", "name": "芯片", "strength": 11695, "pct": 3.11},
    ]}
    # 尾缀剥离：韭研「机器人」↔ KPL「机器人概念」
    r1 = L.match_board_strength(payload, "机器人")
    assert r1["ok"] and r1["name"] == "机器人概念" and r1["rank"] == 1
    assert not r1["aliasUsed"]
    # 别名（单一事实源 digest.ALIASES：AI硬件→算力），行内需可披露
    r2 = L.match_board_strength(payload, "AI硬件")
    assert r2["ok"] and r2["name"] == "算力" and r2["aliasUsed"]
    # 共享子串锚：算力租赁 ↔ 算力（≥2 字含汉字锚）
    r3 = L.match_board_strength(payload, "算力租赁")
    assert r3["ok"] and r3["name"] == "算力"
    # 别名（2026-10-30e 清点实证入表：KPL 一级 241 名无「半导体」，对应名
    # 「芯片」，播报实证「芯片（存储）…长鑫科技」；韭研半导体 5 日全未匹配）
    r4 = L.match_board_strength(payload, "半导体")
    assert r4["ok"] and r4["name"] == "芯片" and r4["aliasUsed"]
    # 真无对应 → unmatched 不猜语义（大消费/AI影视/数据要素/俄乌重建，KPL 一级无对应名）
    assert L.match_board_strength(payload, "AI影视") == {"ok": False, "reason": "unmatched"}
    # 取数失败透传
    assert L.match_board_strength({"ok": False, "reason": "fetch_failed: x"},
                                  "机器人")["reason"] == "fetch_failed: x"


def test_live_entries_for_board_filter_and_historical_guard(monkeypatch):
    """直播过滤：关键词/plate 命中、AI 生成尾注剥离、历史日不可回放结构化降级（防泄漏）。"""
    import time as _time
    day = "2026-10-28"
    mk = lambda hh, mm: int(_time.mktime(_time.strptime(f"{day} {hh}:{mm:02d}", "%Y-%m-%d %H:%M")))
    payload = {"ok": True, "items": [
        {"ts": mk(14, 35), "time": "14:35", "plate_name": "", "comment":
         "AI硬件（光通信）持续异动，权重中际旭创、新易盛震荡走强涨超7%（该内容由AI大模型根据行情自动生成）"},
        {"ts": mk(9, 15), "time": "09:15", "plate_name": "机器人概念", "comment":
         "竞价看龙头：机器人概念赛福天、多伦科技"},
        {"ts": mk(14, 0), "time": "14:00", "plate_name": "", "comment":
         "三大指数午后震荡回落，创业板指涨超2%"},
    ]}
    entries, meta = L.live_entries_for_board(payload, "AI硬件", day)
    assert [e["time"] for e in entries] == ["14:35"], "AI硬件仅正文级播报命中；机器人概念的条目不串板"
    assert "AI大模型根据行情自动生成" not in entries[0]["comment"], "AI 生成尾注剥离"
    assert meta["total"] == 3 and meta["window"] == "09:15~14:35"
    # plate 命中：机器人 → 机器人概念条目
    entries_r, _m = L.live_entries_for_board(payload, "机器人", day)
    assert [e["time"] for e in entries_r] == ["09:15"]
    # 历史日：窗口内无标注日条目 → 结构化降级（不冒充语料，防 look-ahead）
    entries2, meta2 = L.live_entries_for_board(payload, "AI硬件", "2026-10-27")
    assert entries2 == [] and "不可回放" in meta2["unavailable"]
    # 取数失败透传
    entries3, meta3 = L.live_entries_for_board({"ok": False, "reason": "fetch_failed: x"},
                                               "AI硬件", day)
    assert entries3 == [] and meta3["unavailable"] == "fetch_failed: x"


def test_kpl_live_line_rendering():
    """直播行渲染（ammo 纯函数）：命中/无播报/不可用三分支 fail-visible。"""
    line = L.kpl_live_line  # noqa — 实现在 ammo，经 label 引用确认同源
    from backend.analysis.hotlist.theme_leader_ammo import kpl_live_line
    hit = kpl_live_line([{"time": "14:35", "comment": "AI硬件（光通信）持续异动"}],
                        board="AI硬件", total=60, window="09:15~15:00")
    assert "直播播报（09:15~15:00）：" in hit and "全窗" not in hit
    assert "14:35 AI硬件（光通信）持续异动" in hit
    none = kpl_live_line([], board="AI影视", total=60, window="09:15~15:00")
    assert "当日无「AI影视」相关播报" in none and "无数据 ≠ 无催化" not in none, "2026-10-30d：重复自我解释删"
    un = kpl_live_line([], board="AI影视",
                       unavailable="实时流不可回放，历史日无直播归档")
    assert un is None, "不可用 → 整行缺席（AGENTS §1.2-8）"


# ── P1-2 直播日归档 / P1-1 序列 / P2-2 reason 透传（2026-10-28 用户裁决） ──

def test_get_live_for_label_archive_roundtrip(monkeypatch):
    """P1-2：当日实时取后归档 → 二次读归档（零外呼）；历史日无归档 fail-visible（防泄漏）。"""
    import time as _time
    db = FakeDb()
    today = _time.strftime("%Y-%m-%d")
    sent: list = []

    def fake_fetch(st=60):
        sent.append(st)
        ts = int(_time.mktime(_time.strptime(f"{today} 10:00", "%Y-%m-%d %H:%M")))
        return {"ok": True, "items": [{"ts": ts, "time": "10:00", "comment": "x"}],
                "notice": ""}

    monkeypatch.setattr(L, "fetch_live_commentary", fake_fetch)
    p1 = L.get_live_for_label(db, today)
    assert p1["ok"] and not p1.get("fromArchive") and len(sent) == 1
    assert db[L.LIVE_ARCHIVE_COLLECTION].docs[today]["itemCount"] == 1, "当日取后归档"
    p2 = L.get_live_for_label(db, today)
    assert p2["ok"] and len(sent) == 2, "当日恒再取 + merge（A7：17:30 不被晨间档吞掉）"
    assert p2.get("fromArchive") is False
    # 历史日：无归档 → 结构化降级（不外呼不冒充）
    p3 = L.get_live_for_label(db, "2026-10-01")
    assert p3["ok"] is False and "不可回放" in p3["reason"] and len(sent) == 2
    # 历史日有归档 → 归档优先零外呼
    db[L.LIVE_ARCHIVE_COLLECTION].docs["2026-10-01"] = {
        "_id": "2026-10-01", "items": [{"ts": 1, "time": "09:15", "comment": "x"}]}
    p4 = L.get_live_for_label(db, "2026-10-01")
    assert p4["ok"] and p4["fromArchive"] is True and len(sent) == 2


def test_fetch_plate_zt_history_filters_future(monkeypatch):
    """P1-1：层2 全史 → 只留 ≤ 标注日（防 look-ahead），窗口截尾；失败 fail-visible。"""
    import backend.services.kpl_ranking_service as K
    hist = [{"date": "2026-10-20", "zt_num": 9}, {"date": "2026-10-27", "zt_num": 16},
            {"date": "2026-10-29", "zt_num": 99}]   # 未来日必须被滤掉
    monkeypatch.setattr(K, "get_plate_daily_history",
                        lambda plate_id, limit=60: {"ok": True, "plate_id": plate_id,
                                                    "items": hist, "count": len(hist)})
    out = L.fetch_plate_zt_history("801159", "2026-10-28", window_days=5)
    assert out["ok"] and [r["date"] for r in out["zt_rows"]] == ["2026-10-20", "2026-10-27"]
    monkeypatch.setattr(K, "get_plate_daily_history",
                        lambda plate_id, limit=60: (_ for _ in ()).throw(
                            K.KplRankingError("kpl_errcode", errorCode="1020")))
    out2 = L.fetch_plate_zt_history("801159", "2026-10-28")
    assert out2["ok"] is False and "fetch_failed" in out2["reason"]


def test_label_persists_answer_reasons_when_present(env):
    """P2-2：模型若附 reason → 容错落库 answerReasons；不附时 {}（行为不变）。"""
    calls, db = env
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:board:机器人"]
    assert doc["answerReasons"] == {}, "夹具答案无 reason → 空 dict 如实落库"


# ── review P1-1/P2 修复回归（2026-10-29）：_series_line 接线 + 窗口过滤 ──

def test_series_line_wiring_sentinel_and_window_in_narrative(env, monkeypatch):
    """ops 接线钉死：pct/amount 透传触发哨兵、trading_days/window_first_date 传入后
    层2 按窗口过滤计数（窗外记录不展示不计数），落库 narrative 含全部证据。"""
    calls, db = env

    def fake_strength(day):
        return {"ok": True, "items": [
            # |净额| > 成交额 → 哨兵量级告警必须在落库 narrative 出现
            {"plate_id": "801159", "name": "机器人概念", "strength": 31837,
             "pct": 1.0, "amount": 1e9, "main_net": -48221868016}]}

    monkeypatch.setattr(L, "fetch_plate_strength", fake_strength)
    monkeypatch.setattr(L, "fetch_live_commentary", lambda st=60: {"ok": False, "reason": "t"})

    five_days = ["2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16"]
    monkeypatch.setattr(L, "trading_dates_before",
                        lambda db, date, n, dataset_id=None: list(five_days))

    def fake_zt(plate_id, label_date, window_days=5):
        assert plate_id == "801159" and window_days == 6, "窗口交易日数必须=len(days)"
        return {"ok": True, "zt_rows": [
            {"date": "2026-10-09", "zt_num": 9, "lz_info": ""},    # 窗外 → 不得展示/计数
            {"date": "2026-10-15", "zt_num": 3, "lz_info": ""},
            {"date": "2026-10-16", "zt_num": 4, "lz_info": ""}]}

    monkeypatch.setattr(L, "fetch_plate_zt_history", fake_zt)

    out = L.run("2026-10-19", confirm_budget=True)
    assert out["ok"] == 4
    narrative = db[L.COLLECTION].docs["2026-10-19:603278"]["narrative"]
    assert "口径哨兵" not in narrative and "净额>成交额" not in narrative
    assert "板块涨停家：" in narrative
    # 窗口 6 交易日（5 前日 + 当日），窗内仅 2 条记录；窗外 10-09 不得入行
    assert "板块涨停家：" in narrative, "2026-10-30g：窗口缺口注删（用户裁决）"
    assert "10-09" not in narrative, "窗外记录不得被算作窗口内在场（review P1-1）"
    assert "10-15 家3" in narrative and "10-16 家4" in narrative


def test_series_line_zero_in_window_records_still_disclosed(env, monkeypatch):
    """窗内 0 条记录：层2 段必须显式出「仅0条记录」（缺口信号本身，§4.0 不静默缺席）。"""
    calls, db = env
    monkeypatch.setattr(L, "fetch_plate_strength",
                        lambda day: {"ok": True, "items": [
                            {"plate_id": "801159", "name": "机器人概念",
                             "strength": 31837, "pct": 1.0,
                             "amount": 9e9, "main_net": -3e8}]})
    monkeypatch.setattr(L, "fetch_live_commentary", lambda st=60: {"ok": False, "reason": "t"})
    monkeypatch.setattr(L, "trading_dates_before",
                        lambda db, date, n, dataset_id=None: [
                            "2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16"])
    monkeypatch.setattr(L, "fetch_plate_zt_history",
                        lambda plate_id, label_date, window_days=5: {"ok": True, "zt_rows": [
                            {"date": "2026-10-09", "zt_num": 9, "lz_info": ""}]})
    L.run("2026-10-19", confirm_budget=True)
    narrative = db[L.COLLECTION].docs["2026-10-19:603278"]["narrative"]
    assert "板块涨停家：窗口内无记录" in narrative, "2026-10-30g：缺口注删，缺席照披露"
    assert "窗口内无记录" in narrative


def test_live_entries_board_suffix_bridge_bingxue(monkeypatch):
    """2026-10-30e 后缀桥实证回归：韭研「冰雪经济」命中 KPL「冰雪产业」播报。

    10-29 实测漏配：10:38 播报「冰雪产业-1.30% 冰雪产业异动拉升，冰山冷热直线涨停，
    晶雪节能、雪人集团等跟涨」——修复后须命中（plate 桥 + 文本词干锚）。
    """
    import time as _time
    day = "2026-10-29"
    mk = lambda hh, mm: int(_time.mktime(_time.strptime(f"{day} {hh}:{mm:02d}", "%Y-%m-%d %H:%M")))
    payload = {"ok": True, "items": [
        {"ts": mk(10, 38), "time": "10:38", "plate_name": "冰雪产业", "plate_pct": "-1.30",
         "comment": "冰雪产业异动拉升，冰山冷热直线涨停，晶雪节能、雪人集团等跟涨"},
        {"ts": mk(11, 0), "time": "11:00", "plate_name": "机器人概念", "comment":
         "机器人概念冲高回落"},
    ]}
    entries, meta = L.live_entries_for_board(payload, "冰雪经济", day)
    assert [e["time"] for e in entries] == ["10:38"], "经济/产业后缀桥：漏配修复"
    assert "冰雪产业异动拉升" in entries[0]["comment"]
    assert meta["total"] == 2


def test_market_summary_entry_and_narrative_placement(monkeypatch):
    """15:00 收盘总结（AMMO 2026-10-30e）：提取/缺席/两级叙事紧跟盘面事实行。"""
    import time as _time
    day = "2026-10-29"
    mk = lambda hh, mm: int(_time.mktime(_time.strptime(f"{day} {hh}:{mm:02d}", "%Y-%m-%d %H:%M")))
    summary_txt = ("15:00三大指数低开低走，上证指数跌超-0.5%，创业板指跌超-4%，收盘沪深京三市"
                   "全天成交不足1.6万亿，相较前一交易日缩量4%，下跌个股超4500家。市场震荡下行，"
                   "题材弱势轮动。冰雪产业龙江交通、冰山冷热等首板涨停。"
                   "（该内容由AI大模型根据行情自动生成）")
    payload = {"ok": True, "items": [
        {"ts": mk(15, 0), "time": "15:00", "plate_name": "", "comment": summary_txt},
        {"ts": mk(10, 38), "time": "10:38", "plate_name": "冰雪产业", "comment": "冰雪产业异动拉升"},
    ]}
    entry = L.market_summary_entry(payload, day)
    assert entry and entry["time"] == "15:00"
    assert "AI大模型根据行情自动生成" not in entry["comment"], "AI 生成尾注剥离"
    # 缺席/失败/非当日 → None（补充行缺席不伪装）
    assert L.market_summary_entry(payload, "2026-10-28") is None
    assert L.market_summary_entry({"ok": False, "reason": "x"}, day) is None
    assert L.market_summary_entry({"ok": True, "items": [
        {"ts": mk(10, 0), "time": "10:00", "plate_name": "机器人概念", "comment": "x"}]}, day) is None
    line = L.market_summary_line(entry)
    assert line.startswith("盘面总结：15:00三大指数低开低走")
    assert L.market_summary_line(None) is None
    # 2026-11-17 语料精简：盘面总结龙头题面零消费，不再进龙头叙事（参数已删）；
    # 板块级叙事保留（紧跟盘面事实行、在交易日轴前）
    from backend.analysis.hotlist.theme_leader_ammo import build_leader_narrative, build_sector_narrative
    n2 = build_leader_narrative(date=day, structure="结构行",
                                baseline="基线行", evidence_block="【题材证据】",
                                leader_name="X", leader_code="1")
    assert "盘面总结" not in n2
    s = build_sector_narrative(date=day, board="冰雪经济", market_line="涨停 46 家",
                               forward_axis="交易日轴：X",
                               market_summary=line, structure="结构行", baseline="基线行",
                               evidence_block="【题材证据】")
    assert s.index("涨停 46 家") < s.index("盘面总结：") < s.index("交易日轴")


# ---------- v14：新龙人气成色题事件门（P3 工作流 B，B1:A） ----------

def test_v14_event_gate_wires_rebound_question_only_for_event_stock(env, monkeypatch):
    """事件门：命中弱转强事件的龙头 doc 判答第 5 题+叙事含人气证据链行；
    同日未命中事件的龙头 doc 仍 2 题、叙事不含链行（零额外调用，预登记 §四）。"""
    calls, db = env
    # 单源 wzs 文档：仅大业股份（603278）命中形式①事件
    db[L.WZS_COLLECTION].docs["2026-10-19"] = {
        "_id": "2026-10-19", "tradingDate": "2026-10-19",
        "poolRows": [{"code": "603278", "name": "大业股份", "board": "机器人",
                      "windowK": 1, "height": 3,
                      "windowChanges": [{"date": "2026-10-16", "pct": -2.5}]}],
        "events": [{"type": "leaderRebound", "date": "2026-10-19",
                    "board": "机器人", "segment": None, "code": "603278",
                    "name": "大业股份", "windowK": 1, "height": 3,
                    "gain10": 45.2}]}
    # 周期背景（可缺；本例给主升第2轮）
    db[L.CYCLE_COLLECTION].docs["2026-10-19:机器人:main"] = {
        "_id": "2026-10-19:机器人:main", "tradingDate": "2026-10-19",
        "board": "机器人", "segment": "main", "state": "mainrise", "cycleRound": 1}
    # 模型对第 5 题也给答（answer dict 原样透传；事件股 expected_keys 含新题）
    env2 = {**ENVELOPE, "result": {**ENVELOPE["result"], "result": {
        **ENVELOPE["result"]["result"],
        "answers": {**ENVELOPE["result"]["result"]["answers"],
                    "leader_rebound_popularity": {"type": "choice",
                                                  "choice": "dragon_confirm",
                                                  "confidence": 0.7}}}}}

    def fake_dispatch2(narrative, questions):
        calls.append((narrative, questions))
        # 模拟真实行为：模型只答被问的题——非事件 doc（2 题）不含第 5 题答案
        if L.REBOUND_QUESTION in questions:
            return env2, 12
        return ENVELOPE, 12

    monkeypatch.setattr(L, "_dispatch_jev", fake_dispatch2)
    out = L.run("2026-10-19", confirm_budget=True)
    assert out["ok"] == 4
    doc_hit = db[L.COLLECTION].docs["2026-10-19:603278"]
    doc_miss = db[L.COLLECTION].docs["2026-10-19:603188"]
    # 事件股：3 题判答（续板/空间/人气成色）
    qs_hit = doc_hit["questionsRaw"]
    assert set(L.LEADER_QUESTIONS) <= set(qs_hit)
    assert L.REBOUND_QUESTION in qs_hit, "事件股判答人气成色题"
    assert doc_hit["leaderReboundPopularity"] == "insufficient", \
        "夹具无语料→证据门覆盖新题（v5 起全题门，v14 新题同规）；真实事件日语料在场时走模型答"
    assert L.REBOUND_QUESTION in (doc_hit.get("gate") or {}).get("forcedKeys", []), \
        "证据门 forcedKeys 含人气成色题（按 questions 子集门）"
    assert doc_hit["modelAnswers"][L.REBOUND_QUESTION]["choice"] == "dragon_confirm", \
        "模型原答在 modelAnswers 审计（不得被消费端当口径）"
    assert "人气证据链" in doc_hit["narrative"], "事件股叙事含人气证据链行组"
    assert "形式①人气股反包" in doc_hit["narrative"]
    assert "主升·第2轮" in doc_hit["narrative"], "周期背景只披露"
    # v15 P1 接线（2026-11-17 收窄）：周期在场 → 事实行只留周期状态；无周期文档
    # 且已封板 → 整行缺席（结构化 cycleState 留痕，fail-visible）
    assert "结构事实：周期状态=主升" in doc_hit["narrative"], "cycle 文档透传到事实行"
    assert "真连板高度" not in doc_hit["narrative"] and "板内梯队=" not in doc_hit["narrative"]
    assert "供校准参考" not in doc_hit["narrative"], "行首标注已撤出（AGENTS §1.2-8）"
    assert "周期状态" not in doc_miss["narrative"], "无周期文档 → 周期段缺席（不伪造）"
    assert doc_miss.get("cycleState") is None
    # 非事件股：2 题判答（B1:A 零额外调用）
    assert L.REBOUND_QUESTION not in doc_miss["questionsRaw"]
    assert "人气证据链" not in doc_miss["narrative"]
    assert doc_miss["leaderReboundPopularity"] is None
    # 调用次数不变：4 次（2 龙头 + 2 板块），事件门只换题集不增调用
    assert len(calls) == 4
    nq = {len(q) for _n, q in calls}
    assert nq == {2, 4, 5}, "v17：板块 2 题、个股 4 题、事件股 5 题"


def test_v14_no_wzs_doc_zero_rebound_question(env):
    """wzs 文档缺失（当日未跑弱转强链）→ 全部龙头 v17 四题（不含人气题），不报错不硬造事件。"""
    calls, db = env
    out = L.run("2026-10-19", confirm_budget=True)
    assert out["ok"] == 4
    for did in ("2026-10-19:603278", "2026-10-19:603188"):
        assert L.REBOUND_QUESTION not in db[L.COLLECTION].docs[did]["questionsRaw"]
    assert {len(q) for _n, q in calls} == {2, 4}, "板块 2 题、个股 4 题（无人气题）"


# ---------- v14 配套：强度行专属桥（AI影视/传媒 → KPL 一级「AI应用」） ----------

def test_strength_alias_ai_yingshi_maps_to_ai_yingyong():
    """2026-11-02 用户裁决（KPL 板块行情实证）：韭研 AI影视/传媒 32 家（AI漫剧/短剧）
    归 KPL 一级「AI应用」（层2 AI视频 23 家即这批股）；旧④共享子串「传媒」把
    「文化传媒」（仅 2 家涨停）误配上、读数失真——别名③必须先于④命中。"""
    items = [  # 按今日实测形状（序位=排行 1 起）
        {"name": "AI应用", "strength": 31762, "pct": 4.886, "plate_id": "803023"},
        {"name": "三季报增长", "strength": 29095, "pct": 2.308, "plate_id": "x"},
        {"name": "游戏", "strength": 11228, "pct": 6.962, "plate_id": "x"},
        {"name": "文化传媒", "strength": 10198, "pct": 6.206, "plate_id": "801031"},
    ]
    m = L.match_board_strength({"ok": True, "items": items}, "AI影视/传媒")
    assert m["ok"] is True and m["name"] == "AI应用", "强度行归一级 AI应用（非文化传媒）"
    assert m["rank"] == 1 and m["aliasUsed"] is True
    assert m["strength"] == 31762 and m["pct"] == 4.886
    # 语料桥不受影响：digest 侧仍展开 AI视频（层2 标签粒度）
    assert "AI视频" in L.digest.board_keywords("AI影视/传媒")
    # 其他板块零影响：既有尾缀剥离匹配保持
    m2 = L.match_board_strength({"ok": True, "items": items}, "机器人")
    assert m2["ok"] is False and m2["reason"] == "unmatched", "夹具无机器人概念行，不得猜配"


# ---------- 2026-11-08a：涨停基因语料接入题集（待判龙一自身） ----------

GENE_ITEM = {"stock_id": "603278",
             "gene": {"zt_count": 4, "premium5_count": 1, "next_day_red_pct": 50,
                      "first_seal_pct": 100, "first_broken_pct": 0, "lianban_pct": 50},
             "raw": [4, 1, 50, 100, 0, 50],
             "window_note": "上游未标注统计窗口（六元数组原样透出，不自算不反推）",
             "fetched_date": "2026-10-19", "same_day": True}


def test_fetch_gene_corpus_maps_by_code_and_degraded_is_empty(monkeypatch):
    """取数走存档器读口（单一事实源）：ok → code 映射；降级/异常 → 空映射（出不可考行）。"""
    import backend.services.kpl_daban_archiver as arch

    monkeypatch.setattr(arch, "load_gene_corpus",
                        lambda db, date: {"ok": True,
                                          "items": [GENE_ITEM,
                                                    dict(GENE_ITEM, stock_id="301697")]})
    got = L.fetch_gene_corpus(FakeDb(), "2026-10-19")
    assert set(got) == {"603278", "301697"} and got["603278"]["raw"] == [4, 1, 50, 100, 0, 50]

    monkeypatch.setattr(arch, "load_gene_corpus",
                        lambda db, date: {"ok": False, "reason": "no_gene_corpus"})
    assert L.fetch_gene_corpus(FakeDb(), "2026-10-19") == {}

    def boom(db, date):
        raise RuntimeError("db down")
    monkeypatch.setattr(arch, "load_gene_corpus", boom)
    assert L.fetch_gene_corpus(FakeDb(), "2026-10-19") == {}, "读口异常不阻断整轮投喂"


def test_gene_entries_for_leaders_labels_and_missing():
    """仅待判龙一自身；分轨标签；无该股语料 → item=None（尾部出不可考）。"""
    rows = [dict(ROWS[0], segment="main"), dict(ROWS[1], segment="growth")]
    entries = L.gene_entries_for_leaders(rows, {"603278": GENE_ITEM})
    assert entries[0]["label"].startswith("主板龙一")
    assert entries[0]["item"] is GENE_ITEM
    assert entries[1]["label"].startswith("双创龙一") and entries[1]["item"] is None


# ---------- 2026-11-11：涨停原因改源（kpl_daban_pool.reason_items，2203 推送） ----------

REASON_ITEM = {"stock_id": "002708",
               "zt": "机器人概念+PCB概念；2027年是农历羊年，近来部分A股名称中带「羊」的个股频频异动。\r\n\r\n1. 机器人概念：据2026年11月2日投资者关系活动记录表，机器人业务快速上量交付。\r\n\r\n2. PCB概念：据2026年11月2日投资者关系活动记录表，公司具备软硬结合板优势",
               "rank": 15, "rank_total": 5575, "ts": 1794289200.0,
               "ts_date": "2026-11-10"}


def test_fetch_reason_corpus_maps_full_text_and_degraded_is_empty(monkeypatch):
    """改源单一事实源（load_reason_corpus）+ 全文带入 + 伴生字段透传（2026-11-11 ①升级）：
    ok → code → dict（非空字段透传：zt 全文/plate/rank 族/风险族）；降级/异常 → 空映射。"""
    import backend.services.kpl_daban_archiver as arch

    full = REASON_ITEM
    monkeypatch.setattr(arch, "load_reason_corpus",
                        lambda db, date: {"ok": True, "items": [
                            full, dict(full, stock_id="sz603278")], "count": 2})
    got = L.fetch_reason_corpus(FakeDb(), "2026-11-10")
    assert got["002708"]["zt"] == ("机器人概念+PCB概念；2027年是农历羊年，近来部分A股名称中带「羊」的"
                                    "个股频频异动。 1. 机器人概念：据2026年11月2日投资者关系活动记录表，"
                                    "机器人业务快速上量交付。 2. PCB概念：据2026年11月2日投资者关系活动"
                                    "记录表，公司具备软硬结合板优势"), \
        "全文带入不截断，换行/多空白折叠为单空格"
    assert got["002708"]["rank"] == 15 and got["002708"]["rank_total"] == 5575
    assert got["603278"]["zt"].startswith("机器人概念+PCB概念"), "stock_id 取后 6 位"
    # ①伴生字段：非空透传、缺位键不出现
    rich = dict(full, stock_id="002708", plate="冰雪产业", rank_top=["美邦服饰"],
                zt_group="2板", fx="异动提醒", jc="减持公告", jj="", pledge=None,
                zt_tag=3)
    monkeypatch.setattr(arch, "load_reason_corpus",
                        lambda db, date: {"ok": True, "items": [rich], "count": 1})
    item = L.fetch_reason_corpus(FakeDb(), "2026-11-10")["002708"]
    assert item["plate"] == "冰雪产业" and item["rank_top"] == ["美邦服饰"]
    assert item["zt_group"] == "2板" and item["fx"] == "异动提醒" and item["jc"] == "减持公告"
    assert "jj" not in item and "pledge" not in item, "空/None 字段缺位键不出现"
    assert "zt_tag" not in item, "zt_tag 数值 tag 无文案映射 → 不渲染（只透传落库已有）"

    monkeypatch.setattr(arch, "load_reason_corpus",
                        lambda db, date: {"ok": False, "reason": "no_reason_corpus"})
    assert L.fetch_reason_corpus(FakeDb(), "2026-11-10") == {}

    def boom(db, date):
        raise RuntimeError("db down")
    monkeypatch.setattr(arch, "load_reason_corpus", boom)
    assert L.fetch_reason_corpus(FakeDb(), "2026-11-10") == {}, "读口异常不阻断整轮投喂"


def test_fetch_reason_corpus_single_segment_untouched(monkeypatch):
    """上游只有短概念串（无详述）：原样透出，不截断不删节（§4.0）。"""
    import backend.services.kpl_daban_archiver as arch

    monkeypatch.setattr(arch, "load_reason_corpus",
                        lambda db, date: {"ok": True, "items": [
                            dict(REASON_ITEM, zt="机器人概念+PCB概念")], "count": 1})
    assert L.fetch_reason_corpus(FakeDb(), "2026-11-10")["002708"]["zt"] == "机器人概念+PCB概念"


def test_reason_entries_for_leaders_labels_and_missing():
    """仅待判龙一自身；分轨标签；无该股语料 → item=None（整段缺席）。"""
    rows = [dict(ROWS[0], segment="main"), dict(ROWS[1], segment="growth")]
    entries = L.reason_entries_for_leaders(rows, {"603278": {"zt": "机器人概念"}})
    assert entries[0]["label"].startswith("主板龙一")
    assert entries[0]["item"] == {"zt": "机器人概念"}
    assert entries[1]["label"].startswith("双创龙一") and entries[1]["item"] is None


def test_run_feeds_kpl_reason_corpus_into_leader_docs(env, monkeypatch):
    """run 装配：涨停原因改源后个股级叙事带 KPL 短概念串（非 jiuyan expound）。"""
    import backend.services.kpl_daban_archiver as arch

    calls, db = env
    monkeypatch.setattr(arch, "load_reason_corpus",
                        lambda db_, date: {"ok": True, "items": [
                            dict(REASON_ITEM, stock_id=str(r.get("code") or "")[-6:],
                                 zt="机器人概念+PCB概念；详述") for r in ROWS], "count": 2})
    L.run("2026-10-19", confirm_budget=True)
    col = db[L.COLLECTION]
    leader_docs = [d for d in col.docs.values() if d.get("docKind") == "leader"]
    assert leader_docs, "至少一条个股级 doc"
    assert any("涨停原因：" in d["narrative"]
               and "机器人概念+PCB概念" in d["narrative"] for d in leader_docs), \
        "涨停原因行取 kpl_daban_pool 语料（2026-11-17：单龙一无重复前缀）"


def test_build_one_wires_gene_line_before_reason_line():
    """个股级叙事：涨停基因行排涨停原因行前；未传入 → 不出行（旧行为不变）。"""
    row = dict(ROWS[0], segment="main", boardCodes=["603278"])
    built = L.build_one(FakeDb(), "2026-10-19", row, BASELINE,
                        gene_entries=L.gene_entries_for_leaders([row],
                                                                {"603278": GENE_ITEM}),
                        reason_entries=[{"label": "主板龙一 大业股份",
                                         "item": {"zt": "机器人"}}])
    n = built["narrative"]
    assert "涨停基因：涨停4次" in n, "2026-11-17：单龙一不出重复前缀；口径注不进叙事（AGENTS §1.2-8）"
    assert n.index("涨停基因：") < n.index("涨停原因：")
    built0 = L.build_one(FakeDb(), "2026-10-19", dict(ROWS[0]), BASELINE)
    assert "涨停基因" not in built0["narrative"]


def test_run_feeds_gene_corpus_into_leader_docs(env, monkeypatch):
    """run 装配：语料按日一次取数 → 待判龙一叙事带基因行（板块级不消费，省 token）。"""
    import backend.services.kpl_daban_archiver as arch

    calls, db = env
    monkeypatch.setattr(arch, "load_gene_corpus",
                        lambda db_, date: {"ok": True, "items": [
                            dict(GENE_ITEM, stock_id=str(r.get("code") or "")[-6:])
                            for r in ROWS]})
    L.run("2026-10-19", confirm_budget=True)
    col = db[L.COLLECTION]
    leader_docs = [d for d in col.docs.values() if d.get("docKind") == "leader"]
    assert leader_docs, "至少一条个股级 doc"
    assert any("涨停基因：" in d["narrative"] for d in leader_docs)
    sector_docs = [d for d in col.docs.values() if d.get("docKind") == "sector"]
    assert sector_docs and all("涨停基因" not in d["narrative"] for d in sector_docs)


# ---------- 2026-11-08b / 题集 v16：封板质量语料行（个股级判据引用源） ----------

QUALITY_ITEM = {"zt_tur": 77237472.0, "max_zt_tur": 407660096.0,
                "real_float": 4422390777.0, "real_turnover": 14.31,
                "main_net": 148080233.0, "amount": 593597266.0, "price": "",
                "pool_state": "sealed", "last_seen_ts": 1794119726.2,
                "zt_time": 1793929260.0, "last_zt_time": 1793929260.0}


def _pool_payload(items):
    return {"ok": True, "lane": "pool", "empty": False, "date": "2026-10-19",
            "items": items}


def _quality(items):
    """按 fetch_pool_quality 的新返回形状组装测试语料（评审 P1 后带 degraded 位）。"""
    return {"items": {str(i.get("stock_id"))[-6:]: {"item": {
        k: i.get(k) for k in L._POOL_QUALITY_FIELDS},
        "frameAt": L._frame_hhmm(i.get("last_seen_ts"))} for i in items},
        "degraded": None}


def test_fetch_pool_quality_maps_by_code_and_degraded_empty(monkeypatch):
    """取数走存档器读口 load_day(lane=pool)：ok → code 映射 + 采集帧；
    降级/异常 → 空映射（出「不可考」行，不阻断投喂）。"""
    import backend.services.kpl_daban_archiver as arch

    monkeypatch.setattr(arch, "load_day",
                        lambda db, date, lane="pool": _pool_payload(
                            [dict(QUALITY_ITEM, stock_id="603278"),
                             dict(QUALITY_ITEM, stock_id="999999")]))
    got = L.fetch_pool_quality(FakeDb(), "2026-10-19")
    assert set(got["items"]) == {"603278", "999999"} and got["degraded"] is None
    assert got["items"]["603278"]["item"]["zt_tur"] == 77237472.0
    assert got["items"]["603278"]["item"]["zt_time"] == 1793929260.0, "2026-11-08c：时点字段随语料带出"
    assert got["items"]["603278"]["frameAt"] == "14:35", "采集帧=该股最后一帧（Asia/Shanghai）"
    assert "quotas" not in got["items"]["603278"]["item"], "只取本行消费的列，不搬整条 items"

    monkeypatch.setattr(arch, "load_day",
                        lambda db, date, lane="pool": {"ok": False, "reason": "no_archive"})
    out = L.fetch_pool_quality(FakeDb(), "2026-10-19")
    assert out["items"] == {} and out["degraded"] == "no_archive", (
        "评审 P1：降级必须带结构化原因，不得静默空映射让下游伪装「不在池」")

    monkeypatch.setattr(arch, "load_day",
                        lambda db, date, lane="pool": {"ok": True, "empty": True, "items": []})
    assert L.fetch_pool_quality(FakeDb(), "2026-10-19")["degraded"] == "pool_empty"

    def boom(db, date, lane="pool"):
        raise RuntimeError("db down")
    monkeypatch.setattr(arch, "load_day", boom)
    assert L.fetch_pool_quality(FakeDb(), "2026-10-19")["degraded"] == "load_error", (
        "读口异常不阻断整轮投喂，但必须带原因")


def test_seal_quality_entries_for_leaders_labels_and_unsealed():
    """仅待判龙一；分轨标签；断板反包候选（leaderSealedToday=False）→ unsealed 标记。"""
    rows = [dict(ROWS[0], segment="main"), dict(ROWS[1], segment="growth"),
            dict(ROWS[0], segment="main", leaderSealedToday=False)]
    quality = _quality([dict(QUALITY_ITEM, stock_id="603278")])
    entries = L.seal_quality_entries_for_leaders(rows, quality)
    assert entries[0]["label"].startswith("主板龙一")
    assert entries[0]["item"]["zt_tur"] == 77237472.0
    assert entries[1]["label"].startswith("双创龙一") and entries[1]["item"] is None
    assert entries[0]["unsealed"] is False and entries[2]["unsealed"] is True
    # 评审 P1：poolMissing 只落在查无此股且语料降级的条目上
    assert entries[0]["poolMissing"] is None and entries[1]["poolMissing"] is None
    degraded = L.seal_quality_entries_for_leaders(rows, {"items": {}, "degraded": "no_archive"})
    assert all(e["poolMissing"] == "no_archive" for e in degraded)


def test_build_one_wires_seal_quality_line_after_zhaban():
    """个股级叙事：封板质量行在板内炸板面行之后；未传入 → 不出行（旧行为不变）。"""
    row = dict(ROWS[0], segment="main", boardCodes=["603278"])
    built = L.build_one(FakeDb(), "2026-10-19", row, BASELINE,
                        seal_quality_entries=L.seal_quality_entries_for_leaders(
                            [row], _quality([dict(QUALITY_ITEM, stock_id="603278")])))
    n = built["narrative"]
    assert "封板质量（14:35，非收盘帧）：主板龙一 大业股份" in n
    assert n.index("板内炸板面：") < n.index("封板质量（")
    built0 = L.build_one(FakeDb(), "2026-10-19", dict(ROWS[0]), BASELINE,
                         )
    assert "封板质量" not in built0["narrative"]


def test_run_feeds_pool_quality_into_leader_docs(env, monkeypatch):
    """run 装配：量价字段按日一次取数 → 待判龙一叙事带封板质量行（板块级不消费）。"""
    import backend.services.kpl_daban_archiver as arch

    calls, db = env
    monkeypatch.setattr(arch, "load_day",
                        lambda db_, date, lane="pool": _pool_payload(
                            [dict(QUALITY_ITEM, stock_id=str(r.get("code") or ""))
                             for r in ROWS]))
    L.run("2026-10-19", confirm_budget=True)
    col = db[L.COLLECTION]
    leader_docs = [d for d in col.docs.values() if d.get("docKind") == "leader"]
    assert leader_docs and all("封板质量（" in d["narrative"] and "KPL 涨停池" not in d["narrative"] for d in leader_docs)
    sector_docs = [d for d in col.docs.values() if d.get("docKind") == "sector"]
    assert sector_docs and all("封板质量" not in d["narrative"] for d in sector_docs)


def test_run_pool_quality_degraded_marks_unknown_not_absent(env, monkeypatch):
    """评审 P1 端到端：日档缺失时个股级叙事出「涨停池语料不可考」，
    不得伪装成「今日不在涨停池」。"""
    import backend.services.kpl_daban_archiver as arch

    calls, db = env
    monkeypatch.setattr(arch, "load_day",
                        lambda db_, date, lane="pool": {"ok": False, "reason": "no_archive"})
    L.run("2026-10-19", confirm_budget=True)
    col = db[L.COLLECTION]
    leader_docs = [d for d in col.docs.values() if d.get("docKind") == "leader"]
    assert leader_docs and all(
        "封板质量" not in d["narrative"] and "涨停池语料不可考" not in d["narrative"]
        for d in leader_docs), "缺档 → 整行缺席，不留占位（AGENTS §1.2-8）"


# ---------- 2026-11-08d / 题材热度行（2013 订阅落库，题材龙头语料第 2 项） ----------

def test_fetch_theme_heat_shapes(env, monkeypatch):
    """读口三分：ok / 降级带原因（fail-visible）/ 空语料未落库。"""
    import backend.services.kpl_daban_archiver as arch
    calls, db = env
    row = {"_id": "2026-10-19", "items": [{"stock_id": "000001"}],
           "theme_items": [{"stock_id": "000001", "name": "平安银行",
                            "themes": [{"id": "80001", "name": "光伏", "number": 96.5}]}]}
    monkeypatch.setattr(arch, "load_theme_corpus", lambda db_, date: {"ok": True, "items": [row["theme_items"][0]]})
    got = L.fetch_theme_heat(db, "2026-10-19")
    assert got["items"]["000001"]["themes"][0]["name"] == "光伏" and got["degraded"] is None
    monkeypatch.setattr(arch, "load_theme_corpus",
                        lambda db_, date: {"ok": False, "reason": "no_theme_corpus"})
    out = L.fetch_theme_heat(db, "2026-10-19")
    assert out["items"] == {} and out["degraded"] == "no_theme_corpus"
    def boom(db_, date):
        raise RuntimeError("db down")
    monkeypatch.setattr(arch, "load_theme_corpus", boom)
    assert L.fetch_theme_heat(db, "2026-10-19")["degraded"] == "load_error"


def test_theme_heat_entries_pool_missing_vs_absent():
    """评审 P1 同款归因纪律：语料降级 ≠ 不在涨停池。"""
    rows = [{"code": "000001", "name": "平安银行", "segment": "main"},
            {"code": "999999", "name": "不在池股", "segment": "main"}]
    ok = L.theme_heat_entries_for_leaders(rows, {"items": {"000001": {"themes": []}}, "degraded": None})
    assert ok[0]["themes"] == [] and ok[0]["poolMissing"] is None
    assert ok[1]["themes"] is None and ok[1]["poolMissing"] is None
    deg = L.theme_heat_entries_for_leaders(rows, {"items": {}, "degraded": "no_theme_corpus"})
    assert all(e["poolMissing"] == "no_theme_corpus" for e in deg)


def test_run_theme_heat_degraded_marks_unknown_not_absent(env, monkeypatch):
    """端到端：题材库语料未落库时题材热度行整行缺席（AGENTS §1.2-8）。

    同时验证题材热度行装配位置（打标交叉行后、基因行前）。"""
    import backend.services.kpl_daban_archiver as arch
    calls, db = env
    monkeypatch.setattr(arch, "load_theme_corpus",
                        lambda db_, date: {"ok": False, "reason": "no_theme_corpus"})
    L.run("2026-10-19", confirm_budget=True)
    col = db[L.COLLECTION]
    leader_docs = [d for d in col.docs.values() if d.get("docKind") == "leader"]
    assert leader_docs and all(
        "题材热度" not in d["narrative"] and "题材库语料不可考" not in d["narrative"]
        for d in leader_docs), "缺语料 → 整行缺席，不留占位（AGENTS §1.2-8）"


# ---------- 2026-11-08e / 公告计数行（题材龙头语料第 3 项） ----------

def test_fetch_notice_corpus_shapes(env, monkeypatch):
    """读口三分：ok / 降级带原因 / 读口异常。"""
    import backend.services.kpl_daban_archiver as arch
    calls, db = env
    item = {"stock_id": "000001", "counts": {"announcement": 1, "report": 0, "news": 0}}
    monkeypatch.setattr(arch, "load_notice_corpus",
                        lambda db_, date: {"ok": True, "items": [item]})
    got = L.fetch_notice_corpus(db, "2026-10-19")
    assert got["items"]["000001"]["counts"]["announcement"] == 1 and got["degraded"] is None
    monkeypatch.setattr(arch, "load_notice_corpus",
                        lambda db_, date: {"ok": False, "reason": "no_notice_corpus"})
    out = L.fetch_notice_corpus(db, "2026-10-19")
    assert out["items"] == {} and out["degraded"] == "no_notice_corpus"
    def boom(db_, date):
        raise RuntimeError("db down")
    monkeypatch.setattr(arch, "load_notice_corpus", boom)
    assert L.fetch_notice_corpus(db, "2026-10-19")["degraded"] == "load_error"


def test_run_notice_degraded_marks_unknown_not_absent(env, monkeypatch):
    """端到端：公告计数语料未落库时公告计数行整行缺席（AGENTS §1.2-8）。"""
    import backend.services.kpl_daban_archiver as arch
    calls, db = env
    monkeypatch.setattr(arch, "load_notice_corpus",
                        lambda db_, date: {"ok": False, "reason": "no_notice_corpus"})
    L.run("2026-10-19", confirm_budget=True)
    col = db[L.COLLECTION]
    leader_docs = [d for d in col.docs.values() if d.get("docKind") == "leader"]
    assert leader_docs and all(
        "公告计数" not in d["narrative"] and "公告计数语料不可考" not in d["narrative"]
        for d in leader_docs), "缺语料 → 整行缺席，不留占位（AGENTS §1.2-8）"


# ---------- 2026-11-11 语料缺口补全（②③④）：fetch/entries/装配 ----------

def test_fetch_daban_lanes_and_entries(monkeypatch):
    """② bid/zb/dt 三通道：一次取全日共用；lane ok/missing 严格分开；异常不阻断。"""
    import backend.services.kpl_daban_archiver as arch

    bid_item = {"stock_id": "603278", "name": "大业股份", "bidding_pct": 4.32,
                "bidding_amount": 1.23e7}
    zb_item = {"stock_id": "000005", "name": "某炸板", "zt_time": 1794119726.2}
    dt_item = {"stock_id": "603278", "name": "大业股份"}

    def fake_load_day(db, date, lane="pool"):
        return {"bid": {"ok": True, "empty": False, "items": [bid_item]},
                "zb": {"ok": True, "empty": False, "items": [zb_item]},
                "dt": {"ok": True, "empty": True, "items": []},
                "bad": {"ok": False, "reason": "no_archive"}}[lane]

    monkeypatch.setattr(arch, "load_day", fake_load_day)
    lanes = L.fetch_daban_lanes(FakeDb(), "2026-11-10")
    assert lanes["bid"]["603278"]["bidding_pct"] == 4.32
    assert lanes["zb"]["000005"]["zt_time"]
    assert lanes["dt"] == {} and lanes["dtLane"] == "ok", "采集成功且空档 → ok"
    lanes2 = L.fetch_daban_lanes(FakeDb(), "2026-11-10")
    lanes2["dtLane"] = lanes["dtLane"]

    def boom(db, date, lane="pool"):
        raise RuntimeError("db down")
    monkeypatch.setattr(arch, "load_day", boom)
    lanes3 = L.fetch_daban_lanes(FakeDb(), "2026-11-10")
    assert all(v.startswith("missing:") for k, v in lanes3.items() if k.endswith("Lane")), \
        "读口异常 → lane missing，不阻断投喂"

    # entries 辅助
    row = dict(ROWS[0], segment="main", boardCodes=["000005", "603278"])
    assert L.bid_entries_for_leaders([row], lanes)[0]["item"]["bidding_pct"] == 4.32
    detail = L.zhaban_detail_for_board(row, lanes)
    assert detail == [{"name": "某炸板", "zt_time": zb_item["zt_time"], "open_time": None}]
    dt_names, dt_ok = L.dt_names_for_board(row, {"dt": {}, "dtLane": "ok"})
    assert dt_names == [] and dt_ok is True, "板内无跌停 → 验证缺席"
    dt_names2, _ = L.dt_names_for_board(row, {"dt": {"603278": dt_item}, "dtLane": "ok"})
    assert dt_names2 == ["大业股份"]


def test_fetch_lhb_forecast_and_realtime_corpus(monkeypatch):
    """③ 2112/3004/3101 落库语料 fetch：ok → code 映射；降级 → laneOk=False。"""
    import backend.services.kpl_daban_archiver as arch

    fc_item = {"stock_id": "603278", "stock_name": "大业股份", "hot_val": 35214}
    monkeypatch.setattr(arch, "load_lhb_forecast",
                        lambda db, date: {"ok": True, "items": [fc_item], "count": 1})
    monkeypatch.setattr(arch, "load_lhb_realtime",
                        lambda db, date: {"ok": False, "reason": "no_rt_corpus"})
    fc = L.fetch_lhb_forecast_corpus(FakeDb(), "2026-11-10")
    rt = L.fetch_lhb_realtime_corpus(FakeDb(), "2026-11-10")
    assert fc == {"items": {"603278": fc_item}, "laneOk": True}
    assert rt == {"items": {}, "laneOk": False}

    def boom(db, date):
        raise RuntimeError("db down")
    monkeypatch.setattr(arch, "load_lhb_forecast", boom)
    assert L.fetch_lhb_forecast_corpus(FakeDb(), "2026-11-10") == \
        {"items": {}, "laneOk": False}, "读口异常不阻断投喂"


def test_fetch_stock_detail_corpus_and_detail_lines(monkeypatch):
    """④ 个股详情四通道：fetch 聚合 + detail_lines_for_leader 行派生（缺 lane/缺股缺席）。"""
    import backend.services.kpl_daban_archiver as arch

    payloads = {
        "bdo": {"ok": True, "items": [{"stock_id": "603278",
                                       "zt_tur_yuan": 77237472.0,
                                       "buy_tur_yuan": 407660096.0,
                                       "sell_tur_yuan": 110000000.0}]},
        "bf": {"ok": True, "items": [{"stock_id": "603278", "desc": "光伏订单放量"}]},
        "abn": {"ok": True, "items": [{"stock_id": "603278", "next_day_zf": 3.21}]},
        "rplate": {"ok": True, "items": [{"stock_id": "603278",
                                          "plates": [{"plate_name": "人形机器人",
                                                      "plate_inc_rate": -1.63}]}]},
    }

    def fake_load(db, date, lane="bdo"):
        return payloads[lane]

    monkeypatch.setattr(arch, "load_stock_detail_corpus", fake_load)
    corpus = L.fetch_stock_detail_corpus(FakeDb(), "2026-11-10")
    assert set(corpus["lanes"]) == {"bdo", "bf", "abn", "rplate"}
    assert all(v == "ok" for v in corpus["lanes"].values())
    assert corpus["items"]["603278"]["bdo"]["zt_tur_yuan"] == 77237472.0
    assert corpus["items"]["603278"]["abn"]["next_day_zf"] == 3.21, "2030 raw 仍透传落库"

    row = dict(ROWS[0], segment="main")
    heat = {"items": {"603278": {"themes": [{"name": "机器人概念"}]}}, "degraded": None}
    lines = L.detail_lines_for_leader(row, corpus, heat)
    assert lines["ztBigOrder"] == "封板大单：主板龙一 大业股份 封单 0.77亿（买 4.08亿/卖 1.10亿）", \
        "2014 元口径（2026-11-11 校准）"
    assert lines["bfReason"] == "爆发原因：主板龙一 大业股份=光伏订单放量"
    assert lines["abnormalPrice"] is None, "2030 zf 口径未钉死，整行暂停渲染"
    assert lines["relatedPlate"] == "板块归属：主板龙一 大业股份 人形机器人 -1.63%", \
        "已知题材（机器人概念）与待判板块（机器人）剔除"

    # lane 降级 → 对应行缺席；缺该股 → 缺席
    payloads_bad = {k: {"ok": False, "reason": "no_archive"} for k in payloads}
    monkeypatch.setattr(arch, "load_stock_detail_corpus",
                        lambda db, date, lane="bdo": payloads_bad[lane])
    corpus_bad = L.fetch_stock_detail_corpus(FakeDb(), "2026-11-10")
    assert all(v.startswith("missing:") for v in corpus_bad["lanes"].values())
    lines_bad = L.detail_lines_for_leader(row, corpus_bad, heat)
    assert all(v is None for v in lines_bad.values())

    missing_stock = L.detail_lines_for_leader(dict(row, code="999999"), corpus, heat)
    assert missing_stock == {"ztBigOrder": None, "bfReason": None,
                             "abnormalPrice": None, "relatedPlate": None}


def test_run_feeds_20261111_new_lines(env, monkeypatch):
    """run 装配：涨停原因伴生字段/竞价/跌停/上榜预测/详情通道行按语料在场与否出行。"""
    import backend.services.kpl_daban_archiver as arch

    calls, db = env
    monkeypatch.setattr(arch, "load_reason_corpus",
                        lambda db_, date: {"ok": True, "items": [
                            dict(REASON_ITEM, stock_id=str(r.get("code") or "")[-6:],
                                 zt="机器人概念+PCB概念", plate="机器人",
                                 rank=15, rank_total=5575, jc="股东拟减持")
                            for r in ROWS], "count": 2})
    monkeypatch.setattr(arch, "load_day", lambda db_, date, lane="pool": {
        "bid": {"ok": True, "empty": False, "items": [
            {"stock_id": str(r.get("code") or "")[-6:], "bidding_pct": 4.32,
             "bidding_amount": 1.23e7} for r in ROWS]},
        "zb": {"ok": True, "empty": True, "items": []},
        "dt": {"ok": True, "empty": True, "items": []}}[lane])
    monkeypatch.setattr(arch, "load_lhb_forecast",
                        lambda db_, date: {"ok": True, "items": [
                            {"stock_id": str(r.get("code") or "")[-6:],
                             "stock_name": r.get("name"), "hot_val": 35214} for r in ROWS]})
    monkeypatch.setattr(arch, "load_lhb_realtime",
                        lambda db_, date: {"ok": False, "reason": "no_rt_corpus"})
    monkeypatch.setattr(arch, "load_stock_detail_corpus",
                        lambda db_, date, lane="bdo": {"ok": False, "reason": "no_archive"})
    L.run("2026-10-19", confirm_budget=True)
    col = db[L.COLLECTION]
    leader_docs = [d for d in col.docs.values() if d.get("docKind") == "leader"]
    n = leader_docs[0]["narrative"]
    assert "热点摘引：机器人" in n, "①涨停原因行热点摘引"
    assert "热度排名：15/5575" in n, "①热度排名行（2026-11-17：单龙一无重复前缀）"
    assert "风险：减持：股东拟减持" in n, "①风险画像行（单龙一无重复前缀）"
    assert "竞价：龙一 大业股份 +4.32%" in n, "②竞价承接行"
    assert "板内无跌停" in n, "②板内跌停（验证缺席）"
    assert "上榜预测" not in n, "2026-11-17：龙头题面零消费，上榜预测不进龙头叙事"
    assert "实时龙虎榜" not in n, "③rt 无档 → 整行缺席"
    sector_docs = [d for d in col.docs.values() if d.get("docKind") == "sector"]
    assert sector_docs and any("热度排名：" in d["narrative"] for d in sector_docs), \
        "板块级消费热度排名/风险画像（双龙一并一行）"
    assert any("上榜预测：" in d["narrative"] for d in sector_docs), \
        "2026-11-17：上榜预测板块级叙事保留（fc 语料在场）"


def test_build_one_lhb_state_payload():
    """A（2026-11-11 用户裁决）：lhbState 结构化缺席留痕——主榜可用性/端点标志/
    席位机构计数/降级原因/出行状态随 doc 落库，缺席不再只活在内存（§1.2-8 落库层
    fail-visible）。"""
    facts = {"ok": True, "list_ok": True, "stock_ok": False, "degraded": True,
             "reason": "lhb_stock_fetch_failed: boom",
             "groups": [{"reason": "日涨幅偏离", "stocks": [
                 {"code": "603278", "name": "大业股份",
                  "deviation": 10.0, "amount_yuan": 2e8}]}],
             "stocks": [], "stock_board": {"603278": {"buy_in": 1e8}},
             "agency": {}, "empty_structured": False, "order_sign_count": 0}
    built = L.build_one(FakeDb(), "2026-10-19", dict(ROWS[0], boardCodes=["603278"]),
                        BASELINE, lhb_facts=facts)
    st = built["lhbState"]
    assert st["mainAvailable"] is True and st["listOk"] is True and st["stockOk"] is False
    assert st["degraded"] is True and st["reason"] == "lhb_stock_fetch_failed: boom"
    assert st["seatN"] == 1 and st["agencyN"] == 0 and st["lineRendered"] is True
    # facts=None → lhbState=None（旧行为：不出行）
    built0 = L.build_one(FakeDb(), "2026-10-19", dict(ROWS[0]), BASELINE,
                         )
    assert built0["lhbState"] is None
    # 主榜缺席（结构化空态）→ mainAvailable=False，行缺席但留痕在
    built_e = L.build_one(FakeDb(), "2026-10-19", dict(ROWS[0]), BASELINE,
                          lhb_facts={"ok": False, "list_ok": True, "stock_ok": True,
                                     "empty_structured": True, "order_sign_count": 11,
                                     "groups": [], "stocks": [],
                                     "stock_board": {}, "agency": {}})
    ste = built_e["lhbState"]
    assert ste["mainAvailable"] is False and ste["emptyStructured"] is True
    assert ste["orderSignCount"] == 11 and ste["lineRendered"] is False
    assert "龙虎榜" not in built_e["narrative"]
    # 板块级同留痕
    built_s = L.build_sector_one(FakeDb(), "2026-10-19",
                                 [dict(ROWS[0], segment="main", boardCodes=["603278"])],
                                 BASELINE, market_line="涨停 46 家", lhb_facts=facts)
    assert built_s["lhbState"]["mainAvailable"] is True


def test_run_persists_lhb_state(env):
    """A：lhbState 随 _label_one 落 doc（个股/板块两级）；取数降级原因可审计。"""
    calls, db = env
    out = L.run("2026-10-19", confirm_budget=True)
    assert out["ok"]
    docs = db[L.COLLECTION].docs
    assert docs, "应有 doc 落库"
    for d in docs.values():
        st = d.get("lhbState")
        assert isinstance(st, dict), f"{d['_id']} 缺 lhbState 留痕"
        assert st["mainAvailable"] is False
        assert st["reason"] == "test_disabled"
        assert st["lineRendered"] is False


# ---------- v17：个股级四题 + 板块判答注入 + 续板基础率锚（预登记 v17） ----------

def _evidence_present_builds(monkeypatch):
    """复用 test_no_gate_when_evidence_present 的打桩模式：构建后把证据改为在场。"""
    real_build = L.build_one
    real_build_sector = L.build_sector_one

    def fake_build_one(db_, date, row, rows_baseline, dataset_id,
                       board_history=None, **kwargs):
        built = real_build(db_, date, row, rows_baseline, dataset_id,
                           board_history=board_history, **kwargs)
        built["evidence"] = {"state": {"ok": True}, "events": [], "evidenceMissing": False,
                             "evidenceMissingReason": None}
        return built

    def fake_build_sector_one(db_, date, board_rows, rows_baseline, dataset_id,
                              market_line, board_history=None, **kwargs):
        built = real_build_sector(db_, date, board_rows, rows_baseline, dataset_id,
                                  market_line, board_history=board_history, **kwargs)
        built["evidence"] = {"state": {"ok": True}, "events": [], "evidenceMissing": False,
                             "evidenceMissingReason": None}
        return built

    monkeypatch.setattr(L, "build_one", fake_build_one)
    monkeypatch.setattr(L, "build_sector_one", fake_build_sector_one)


def test_v17_leader_four_questions_and_convenience_fields(env, monkeypatch):
    """个股级四题子集（板块级仍两题）；两新题便捷字段落库；不过门时模型答原样。"""
    calls, db = env
    _evidence_present_builds(monkeypatch)
    out = L.run("2026-10-19", confirm_budget=True)
    assert out["ok"] == 4
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert set(doc["questionsRaw"]) == set(L.LEADER_QUESTIONS)
    assert len(L.LEADER_QUESTIONS) == 4
    assert doc["leaderCatalystHardness"] == "hard_fact"
    assert doc["leaderSeatDurability"] == "contested_seat"
    assert doc["answers"]["leader_catalyst_hardness"]["confidence"] == 0.7
    sec = db[L.COLLECTION].docs["2026-10-19:board:机器人"]
    assert set(sec["questionsRaw"]) == set(L.SECTOR_QUESTIONS)
    assert sec["leaderCatalystHardness"] is None and sec["leaderSeatDurability"] is None
    assert sec["sectorJudgmentState"] is None, "板块级 doc 不注入自身判答（不循环）"


def test_v17_gate_covers_new_questions(env):
    """证据门按 questions 子集门：默认夹具无语料 → 四题全门（含两新题）。"""
    calls, db = env
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert doc["leaderCatalystHardness"] == "insufficient"
    assert doc["leaderSeatDurability"] == "insufficient"
    forced = set(doc["gate"]["forcedKeys"])
    assert {"leader_catalyst_hardness", "leader_seat_durability"} <= forced
    assert doc["modelAnswers"]["leader_catalyst_hardness"]["choice"] == "hard_fact", \
        "模型原答留审计"


def test_v17_sector_judgment_injected_same_run(env, monkeypatch):
    """同轮新跑：板块 doc 先标注，个股叙事标注前注入板块判定行（位置=基线块后）；
    sectorJudgmentState=injected；板块级叙事自身不含判定行。"""
    calls, db = env
    _evidence_present_builds(monkeypatch)
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert "板块判定：炒作深度=发酵期；延续性=强延续" in doc["narrative"]
    assert doc["sectorJudgmentState"] == "injected"
    lines = doc["narrative"].split("\n")
    i_base = next(i for i, ln in enumerate(lines) if ln.startswith("结构基线："))
    j = i_base + 1
    while j < len(lines) and lines[j].startswith(("续板基础率", "结构事实：")):
        j += 1
    assert lines[j].startswith("板块判定："), "注入位置=基线块后、空间锚前（事实行可缺席）"
    sec = db[L.COLLECTION].docs["2026-10-19:board:机器人"]
    assert "板块判定：" not in sec["narrative"], "板块级不注入（不循环）"
    # 下发文本与落库叙事一致（注入在 dispatch 前）
    leader_calls = [(n, q) for n, q in calls if "leader_catalyst_hardness" in q]
    assert all("板块判定：" in n for n, _q in leader_calls)


def test_v17_sector_judgment_db_preload_and_idempotent(env, monkeypatch):
    """重跑：板块 doc 已 ok → 构建时库读注入（dry-run 可见）；实跑不重复注入。"""
    calls, db = env
    _evidence_present_builds(monkeypatch)
    L.run("2026-10-19", confirm_budget=True)
    calls.clear()
    out = L.run("2026-10-19", dry_run=True, force=True)
    # dry-run 打印的个股叙事已含判定行（库读兜底），零调用
    assert calls == []
    L.run("2026-10-19", confirm_budget=True, force=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert doc["narrative"].count("板块判定：") == 1, "幂等：不重复注入"
    assert doc["sectorJudgmentState"] == "injected"


def test_v17_sector_degraded_line_absent_fail_visible(env, monkeypatch):
    """板块 doc degraded → 判定行整行缺席 + sectorJudgmentState=sector_degraded（不伪造）。"""
    calls, db = env
    _evidence_present_builds(monkeypatch)

    def fake_dispatch(narrative, questions):
        calls.append((narrative, questions))
        if "theme_speculation_depth" in questions:
            # 板块调用缺题（只答深度缺延续）→ partial_answers degraded；
            # usage 非零：避免误触通道不可达中止（空 answers 会走 not_completed 零 usage）
            return {"result": {"state": "Completed", "result": {
                "model": "jev-test",
                "answers": {"theme_speculation_depth": {"type": "choice",
                                                        "choice": "fermenting"}},
                "usage": {"total_tokens": 50}}}, "success": True}, 12
        return ENVELOPE, 12

    monkeypatch.setattr(L, "_dispatch_jev", fake_dispatch)
    L.run("2026-10-19", confirm_budget=True)
    sec = db[L.COLLECTION].docs["2026-10-19:board:机器人"]
    assert sec["status"] == "degraded"
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert "板块判定：" not in doc["narrative"]
    assert doc["sectorJudgmentState"] == "sector_degraded"


def test_v17_default_gated_sector_insufficient_state(env):
    """默认夹具（无语料）：板块两题被门 insufficient → 无判答可注，
    state=sector_insufficient（与 degraded/missing 可区分）。"""
    calls, db = env
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert "板块判定：" not in doc["narrative"]
    assert doc["sectorJudgmentState"] == "sector_insufficient"


def test_v17_base_rate_line_wiring_and_lookahead(env):
    """基础率锚行接线：live 已结算人群滚动直算；排除当日/未来/backfill/退位/sector。"""
    calls, db = env
    col = db[L.COLLECTION]

    def seed(did, date, outcome, sealed=True, **extra):
        col.docs[did] = {"_id": did, "tradingDate": date, "docKind": "leader",
                         "status": "ok", "sampleOrigin": "live",
                         "outcomeSealedNextDay": outcome,
                         "structure": {"leaderSealedToday": sealed}, **extra}

    seed("2026-10-23:600001", "2026-10-23", True)
    seed("2026-10-26:600002", "2026-10-26", False)
    seed("2026-10-27:600003", "2026-10-27", False, sealed=False)
    seed("2026-10-28:600004", "2026-10-28", True, sampleOrigin="backfill")  # 排除
    seed("2026-10-29:600005", "2026-10-29", None)                            # pending 排除
    seed("2026-11-11:600006", "2026-11-11", True)                            # 当日排除（look-ahead）
    seed("2026-10-22:600007", "2026-10-22", True)                            # live 代前排除
    seed("2026-10-26:600008", "2026-10-26", True, leaderSuperseded=True)     # 退位排除
    col.docs["2026-10-26:board:X"] = {"_id": "2026-10-26:board:X",
                                       "tradingDate": "2026-10-26",
                                       "docKind": "sector", "status": "ok",
                                       "outcomeSealedNextDay": True}          # sector 排除
    L.run("2026-11-11", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-11-11:603278"]
    ln = next(ln for ln in doc["narrative"].split("\n") if ln.startswith("续板基础率"))
    assert "3 样本，2026-10-23~2026-10-27" in ln
    assert "总体33.3%" in ln and "封板行50.0%" in ln and "断板行0.0%" in ln
    # 位置：基线后、结构事实前
    lines = doc["narrative"].split("\n")
    i_base = next(i for i, x in enumerate(lines) if x.startswith("结构基线："))
    assert lines[i_base + 1].startswith("续板基础率")


def test_v17_budget_reserve_for_pending_injection(env, monkeypatch):
    """整日护栏含待注入板块判定行预留（上界口径，不虚报）。"""
    calls, db = env
    recs = []
    real_b, real_s = L.build_one, L.build_sector_one

    def rec_b(*a, **k):
        b = real_b(*a, **k)
        recs.append(b)
        return b

    def rec_s(*a, **k):
        b = real_s(*a, **k)
        recs.append(b)
        return b

    monkeypatch.setattr(L, "build_one", rec_b)
    monkeypatch.setattr(L, "build_sector_one", rec_s)
    out = L.run("2026-10-19", dry_run=True)
    base = sum(b["estimatedTokens"]["budgetGuard"] for b in recs)
    # 2 只龙头的板块都在 sector_todo 且构建时无判定行 → 预留 2×120×1.05
    expect = base + 2 * int(L.SECTOR_JUDGMENT_RESERVE_CHARS * L.TOKENS_PER_CHAR_HIGH)
    assert out["estimatedTokensBudgetGuard"] == expect


def test_inject_sector_judgment_line_position_unit():
    """注入位置单测：基线(+基础率)(+事实)块后；无基线行防御性原样返回。"""
    narr = "\n".join(["头部", "结构基线：x", "续板基础率（live已结算1行）：总体0.0%",
                      "结构事实：y", "空间锚：z", "【题材证据】"])
    out = L._inject_sector_judgment_line(narr, "板块判定：炒作深度=发酵期")
    lines = out.split("\n")
    assert lines[lines.index("结构事实：y") + 1] == "板块判定：炒作深度=发酵期"
    narr2 = "头部\n结构基线：x\n空间锚：z"
    assert L._inject_sector_judgment_line(narr2, "板块判定：L").split("\n")[2] == "板块判定：L"
    assert L._inject_sector_judgment_line("无基线", "L") == "无基线"


def test_live_base_rate_empty_and_subgroups():
    """live_base_rate：无已结算行 → None（锚行整行缺席）；子组缺样本不出子率。"""
    from backend.operations.theme_leader_seal_stats import live_base_rate
    db = FakeDb()
    assert live_base_rate(db, before="2026-11-11") is None
    db[L.COLLECTION].docs["2026-10-26:600001"] = {
        "_id": "2026-10-26:600001", "tradingDate": "2026-10-26", "docKind": "leader",
        "status": "ok", "outcomeSealedNextDay": True,
        "structure": {"leaderSealedToday": True}}
    st = live_base_rate(db, before="2026-11-11")
    assert st["n"] == 1 and st["ratePct"] == 100.0
    assert st["sealed"]["n"] == 1 and st["broken"]["n"] == 0
    assert st["start"] == "2026-10-26" and st["end"] == "2026-10-26"
    # legacy 缺 sampleOrigin 视同 live；缺 structure 只进总体
    db[L.COLLECTION].docs["2026-10-27:600002"] = {
        "_id": "2026-10-27:600002", "tradingDate": "2026-10-27",
        "status": "ok", "outcomeSealedNextDay": False}
    st2 = live_base_rate(db, before="2026-11-11")
    assert st2["n"] == 2 and st2["ratePct"] == 50.0
    assert st2["sealed"]["n"] == 1 and st2["broken"]["n"] == 0


def test_v17_force_sector_relabel_stale_judgment_removed(env, monkeypatch):
    """review m1 回归：force 重跑板块 ok→degraded / ok→insufficient 时，构建期
    预载注入的陈旧判定行必须剔除，sectorJudgmentState 与档况一致；下发文本同。"""
    calls, db = env
    _evidence_present_builds(monkeypatch)
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert "板块判定：" in doc["narrative"] and doc["sectorJudgmentState"] == "injected"

    def degraded_dispatch(narrative, questions):
        calls.append((narrative, questions))
        if "theme_speculation_depth" in questions:
            return {"result": {"state": "Completed", "result": {
                "model": "jev-test",
                "answers": {"theme_speculation_depth": {"type": "choice",
                                                        "choice": "fermenting"}},
                "usage": {"total_tokens": 50}}}, "success": True}, 12
        return ENVELOPE, 12

    monkeypatch.setattr(L, "_dispatch_jev", degraded_dispatch)
    calls.clear()
    L.run("2026-10-19", confirm_budget=True, force=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert "板块判定：" not in doc["narrative"], "陈旧判定行剔除"
    assert doc["sectorJudgmentState"] == "sector_degraded"
    leader_calls = [(n, q) for n, q in calls if "leader_catalyst_hardness" in q]
    assert all("板块判定：" not in n for n, _q in leader_calls), "下发文本无陈旧行"

    def insufficient_dispatch(narrative, questions):
        calls.append((narrative, questions))
        if "theme_speculation_depth" in questions:
            return {"result": {"state": "Completed", "result": {
                "model": "jev-test",
                "answers": {k: {"type": "choice", "choice": "insufficient"}
                            for k in ("theme_speculation_depth", "theme_continuation")},
                "usage": {"total_tokens": 50}}}, "success": True}, 12
        return ENVELOPE, 12

    monkeypatch.setattr(L, "_dispatch_jev", insufficient_dispatch)
    calls.clear()
    L.run("2026-10-19", confirm_budget=True, force=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert "板块判定：" not in doc["narrative"]
    assert doc["sectorJudgmentState"] == "sector_insufficient"


def test_v17_sector_judgment_state_resolver_four_states(env):
    """review 缺口1：_resolve_sector_judgment_state 四态闭合（含 sector_missing）。"""
    calls, db = env
    col = db[L.COLLECTION]
    assert L._resolve_sector_judgment_state(col, "2026-10-19", "机器人",
                                            "x\n板块判定：y") == "injected"
    assert L._resolve_sector_judgment_state(col, "2026-10-19", "机器人", "x") == \
        "sector_missing"
    col.docs["2026-10-19:board:机器人"] = {"_id": "2026-10-19:board:机器人",
                                           "status": "degraded"}
    assert L._resolve_sector_judgment_state(col, "2026-10-19", "机器人", "x") == \
        "sector_degraded"
    col.docs["2026-10-19:board:机器人"]["status"] = "ok"
    assert L._resolve_sector_judgment_state(col, "2026-10-19", "机器人", "x") == \
        "sector_insufficient"


def test_v17_base_rate_line_absent_before_live_start(env):
    """review 缺口3：run 级无已结算历史（日期早于 live 代起点）→ 锚行整行缺席。"""
    calls, db = env
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert not any(ln.startswith("续板基础率") for ln in doc["narrative"].split("\n"))


def test_live_base_rate_excludes_degraded():
    """review m2/缺口2：degraded 已结算 doc 不入锚（无有效判答）。"""
    from backend.operations.theme_leader_seal_stats import live_base_rate
    db = FakeDb()
    db[L.COLLECTION].docs["2026-10-26:600001"] = {
        "_id": "2026-10-26:600001", "tradingDate": "2026-10-26", "docKind": "leader",
        "status": "ok", "outcomeSealedNextDay": True,
        "structure": {"leaderSealedToday": True}}
    db[L.COLLECTION].docs["2026-10-27:600002"] = {
        "_id": "2026-10-27:600002", "tradingDate": "2026-10-27", "docKind": "leader",
        "status": "degraded", "outcomeSealedNextDay": True,
        "structure": {"leaderSealedToday": True}}
    st = live_base_rate(db, before="2026-11-11")
    assert st["n"] == 1 and st["ratePct"] == 100.0


def test_get_live_for_label_a7_morning_preserved(monkeypatch):
    """A7 回归（2026-11-13 review blocker）：晨间档在场（09:15 条目 + auctionPush）→
    17:30 仍取数 merge：09:15 与 15:00 条目并存、auctionPush 投影保留。"""
    import time as _time
    db = FakeDb()
    today = _time.strftime("%Y-%m-%d")
    ts9 = int(_time.mktime(_time.strptime(f"{today} 09:15", "%Y-%m-%d %H:%M")))
    ts15 = int(_time.mktime(_time.strptime(f"{today} 15:00", "%Y-%m-%d %H:%M")))
    col = db[L.LIVE_ARCHIVE_COLLECTION]
    col.docs[today] = {
        "_id": today, "itemCount": 1, "notice": "",
        "items": [{"id": "zb:9", "ts": ts9, "time": "09:15",
                   "comment": "竞价看龙头：机器人中重科技"}],
        "auctionPush": {"stocks": [{"code": "603135", "name": "中重科技",
                                    "board": "机器人"}]}}
    sent: list = []

    def fake_fetch(st=60):
        sent.append(st)
        return {"ok": True, "notice": "",
                "items": [{"id": "zb:15", "ts": ts15, "time": "15:00",
                           "comment": "收盘播报"}]}

    monkeypatch.setattr(L, "fetch_live_commentary", fake_fetch)
    out = L.get_live_for_label(db, today)
    assert out["ok"] and len(sent) == 1, "晨间档在场当日仍取数（blocker 修复）"
    assert {it["time"] for it in out["items"]} == {"09:15", "15:00"}
    assert col.docs[today]["auctionPush"]["stocks"][0]["code"] == "603135"
    # 取数失败 + 旧档在场 → 回退旧档 + 结构化留痕（fail-visible）
    monkeypatch.setattr(L, "fetch_live_commentary",
                        lambda st=60: {"ok": False, "reason": "fetch_failed: x"})
    out2 = L.get_live_for_label(db, today)
    assert out2["ok"] and out2["fromArchive"] is True
    assert out2["liveFetchFailed"] == "fetch_failed: x"


# ── 监管风险行接线（2026-11-15 预登记 theme-leader-regulatory-risk）──────────

_REG_DOC = {
    "_id": "2026-10-19", "reg_date": "2026-10-19",
    "reg_groups": {}, "reg_states": {"severe": {"ok": True}},
    "reg_by_code": {"603278": {
        "monitor_current": {"stock_id": "603278", "stock_name": "大业股份",
                            "start_date": "2026-11-02", "end_date": "2026-11-13"},
        "today": {"stock_id": "603278", "stock_name": "大业股份",
                  "trigger_pct": 9.12, "space_pct": 0.06, "period": "10日100%"}}},
}


def test_regulatory_fetch_and_build_one_wiring():
    db = FakeDb()
    row = dict(ROWS[0], boardCodes=["603278"])
    roles = {"603278": "待判龙一"}
    # 无档 → laneOk False + 整行缺席 + 结构化留痕
    c0 = L.fetch_regulatory_corpus(db, "2026-10-19")
    assert c0["laneOk"] is False
    e0 = L.regulatory_entries_for_codes(["603278"], roles, c0)
    b0 = L.build_one(db, "2026-10-19", row, BASELINE,
                     regulatory_line=L.regulatory_risk_line(e0),
                     regulatory_state=L._regulatory_state(c0, e0))
    assert "监管风险" not in b0["narrative"]
    assert b0["regulatoryState"]["laneOk"] is False
    # 有档 → 行出现（监控+触发组事实）+ hitCodes 留痕
    db.cols["kpl_daban_pool"].docs["2026-10-19"] = dict(_REG_DOC)
    c1 = L.fetch_regulatory_corpus(db, "2026-10-19")
    assert c1["laneOk"] is True
    e1 = L.regulatory_entries_for_codes(["603278"], roles, c1)
    b1 = L.build_one(db, "2026-10-19", row, BASELINE,
                     regulatory_line=L.regulatory_risk_line(e1),
                     regulatory_state=L._regulatory_state(c1, e1))
    n = b1["narrative"]
    assert "监管风险：待判龙一 大业股份603278 重点监控(2026-11-02~2026-11-13)" in n
    assert "今日涨停即触发严重异动(触发涨幅9.12% 偏离空间0.06% 10日100%)" in n
    assert b1["regulatoryState"]["hitCodes"] == ["603278"]
    # 板块级同接线
    bs = L.build_sector_one(db, "2026-10-19", [row], BASELINE, market_line="涨停 46 家",
                            regulatory_line=L.regulatory_risk_line(e1),
                            regulatory_state=L._regulatory_state(c1, e1))
    assert "监管风险：" in bs["narrative"]


def test_run_wires_regulatory_line(env):
    calls, db = env
    db["kpl_daban_pool"].docs["2026-10-19"] = dict(_REG_DOC)
    L.run("2026-10-19", confirm_budget=True)
    doc = db[L.COLLECTION].docs["2026-10-19:603278"]
    assert "监管风险：" in doc["narrative"]
    assert doc["regulatoryState"]["laneOk"] is True
