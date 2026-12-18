# -*- coding: utf-8 -*-
"""竞价龙头 pilot 离线评估脚本合同（零 jev 零网络零真实库）：五档/旧四档代表
概率单一事实源、_metrics 锚档桶与审计计数、三基线留一日口径、区间分代过滤。
全 mock，脚本经文件路径 importlib 加载（先例 test_auction_leader_label）。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.analysis.hotlist.auction_leader_ammo import (
    QUESTION_SET_VERSION_AUCTION_LEADER,
    STRUCT_ANCHOR_LEVELS,
    STRUCT_ANCHOR_LEVELS_VA10)


def _load_eval_module():
    p = Path(__file__).resolve().parents[2] / "scripts" / "auction_leader_pilot_eval.py"
    spec = importlib.util.spec_from_file_location("auction_leader_pilot_eval", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


E = _load_eval_module()

DATE = "2026-12-04"


def _doc(**over):
    d = {"_id": f"{DATE}:x", "tradingDate": DATE, "docKind": "leader",
         "status": "ok", "questionSetVersion": "vA10",
         "auctionSealToday": "vlow_lt8", "outcomeSealedToday": False,
         "auctionSealProbabilities": {"vlow_lt8": 1.0}}
    d.update(over)
    return d


# ── 代表概率单一事实源 ─────────────────────────────────────────────────────

def test_midpoints_current_generation_come_from_struct_anchor_levels():
    """现行代代表概率=结构锚档同档历史封板率（bandKey 映射导入，不重抄数字）；
    同名档键与 vA10 冻结表费率不同，两表不得混用。"""
    cur = E._midpoints_for(QUESTION_SET_VERSION_AUCTION_LEADER)
    assert {k: cur[k] for k in cur} == \
        {m["bandKey"]: m["rate"] for m in STRUCT_ANCHOR_LEVELS.values()}
    va10 = E._midpoints_for("vA10")
    assert {k: va10[k] for k in va10} == \
        {m["bandKey"]: m["rate"] for m in STRUCT_ANCHOR_LEVELS_VA10.values()}
    # 同名档键跨代际费率不同（混表即错）
    assert cur["vhigh_ge65"] == STRUCT_ANCHOR_LEVELS[5]["rate"] \
        != STRUCT_ANCHOR_LEVELS_VA10[5]["rate"] == va10["vhigh_ge65"]
    assert cur["high_35_65"] == STRUCT_ANCHOR_LEVELS[4]["rate"] \
        != STRUCT_ANCHOR_LEVELS_VA10[4]["rate"] == va10["high_35_65"]


def test_midpoints_legacy_four_bands_unchanged():
    """历史代际四档=旧中点常量（旧档回算口径不变）；缺省/未知代际回落旧表。"""
    assert E.LEGACY_MIDPOINTS["high_ge65"] == 0.75
    assert E.LEGACY_MIDPOINTS["mid_45_65"] == 0.55
    assert E.LEGACY_MIDPOINTS["low_25_45"] == 0.35
    assert E.LEGACY_MIDPOINTS["verylow_lt25"] == 0.125
    for qs in (None, "vA9", "unknown_gen"):
        assert E._midpoints_for(qs) == E.LEGACY_MIDPOINTS


# ── _metrics：锚档桶与审计计数 ─────────────────────────────────────────────

def test_metrics_anchor_buckets_and_audit_counts():
    docs = [
        _doc(_id="a", structAnchorLevel=1, sealAnchorGap=0,
             sealAnchorProhibition=False, sealMoveSupported=None,
             shapeRuleMismatch=False),
        _doc(_id="b", structAnchorLevel=1, sealAnchorGap=1,
             sealAnchorProhibition=False, sealMoveSupported=True,
             shapeRuleMismatch=False, outcomeSealedToday=True),
        _doc(_id="c", structAnchorLevel=2, sealAnchorGap=-1,
             sealAnchorProhibition=False, sealMoveSupported=False,
             shapeRuleMismatch=True),
        _doc(_id="d", structAnchorLevel=None, sealAnchorGap=None,
             sealAnchorProhibition=True, sealMoveSupported=None,
             shapeRuleMismatch=None),
        _doc(_id="e", structAnchorLevel=5, sealAnchorGap=2,
             sealAnchorProhibition=False, sealMoveSupported=False,
             shapeRuleMismatch=False),
    ]
    m = E._metrics(docs)
    assert m["anchorBuckets"] == {
        "L1": {"n": 2, "sealedRate": 50.0},
        "L2": {"n": 1, "sealedRate": 0.0},
        "L5": {"n": 1, "sealedRate": 0.0}}
    assert m["gapStats"] == {"0": 1, "+1": 1, "-1": 1, "None": 1, "+2": 1}
    assert m["prohibitionN"] == 1
    assert m["unsupportedMoveN"] == 2, "偏移 −1 与 +2 且 moveSupported=False 各计 1"
    assert m["shapeRuleMismatchN"] == 1
    assert m["settledDocs"] == 5
    # Brier：五档概率加权和（vlow_lt8 代表率 0.049；b 封板 y=1）
    expected = round((0.049 - 0) ** 2 + (0.049 - 1) ** 2 + (0.049 - 0) ** 2
                     + (0.049 - 0) ** 2 + (0.049 - 0) ** 2, 4) / 5
    assert m["brier"] == round(expected, 4)


# ── 三基线：留一日口径 ─────────────────────────────────────────────────────

def test_baseline_leave_one_day_out_across_two_days():
    """两个交易日：baseRate=被评档所在交易日之外全部已结局档封板率；
    无锚档的档 anchor 回落 baseRate；looDay=True。"""
    docs = [
        _doc(_id="a", tradingDate="2026-12-03", structAnchorLevel=1,
             outcomeSealedToday=True),
        _doc(_id="b", tradingDate="2026-12-03", structAnchorLevel=None,
             outcomeSealedToday=False),
        _doc(_id="c", tradingDate="2026-12-04", structAnchorLevel=2,
             auctionSealProbabilities={"low_8_15": 1.0}, outcomeSealedToday=True),
    ]
    bl = E._baseline_compare(docs)
    assert bl["looDay"] is True
    assert bl["baseRate"]["n"] == 3
    # 12-03 档 baseRate = 12-04 唯一档封板率 1.0；12-04 档 = 12-03 两档 1 封 → 0.5
    assert bl["baseRate"]["brier"] == round((0.0 + 1.0 + 0.25) / 3, 4)
    # model：a p=0.049 y=1；b p=0.049 y=0；c p=0.095 y=1
    assert bl["model"]["brier"] == round(((0.049 - 1) ** 2 + 0.049 ** 2
                                          + (0.095 - 1) ** 2) / 3, 4)
    # anchor：a L1=0.049；b 无锚档 → 回落 baseRate=1.0；c L2=0.095
    assert bl["anchor"]["brier"] == round(((0.049 - 1) ** 2 + (1.0 - 0) ** 2
                                           + (0.095 - 1) ** 2) / 3, 4)


def test_baseline_single_day_uses_full_sample_rate():
    """只有一个交易日 → 全样本率且 looDay=False（不伪装留一日）。"""
    docs = [_doc(_id="a", outcomeSealedToday=True),
            _doc(_id="b", outcomeSealedToday=False),
            _doc(_id="c", structAnchorLevel=1, outcomeSealedToday=False)]
    bl = E._baseline_compare(docs)
    assert bl["looDay"] is False
    assert bl["baseRate"]["n"] == 3
    # 全样本封板率 1/3：三档 Brier = ((1/3−1)² + (1/3−0)² + (1/3−0)²)/3
    assert bl["baseRate"]["brier"] == round(((1 / 3 - 1) ** 2 + (1 / 3) ** 2 * 2) / 3, 4)


def test_baseline_skips_unsettled_and_unknown_distribution():
    """未结局档与分布未覆盖任何已知档的档不进三基线样本。"""
    docs = [_doc(_id="a", outcomeSealedToday=None),
            _doc(_id="b", auctionSealProbabilities={})]
    bl = E._baseline_compare(docs)
    assert bl["model"] == {"brier": None, "n": 0}
    assert bl["anchor"] == {"brier": None, "n": 0}
    assert bl["baseRate"] == {"brier": None, "n": 0}
    assert bl["looDay"] is False


# ── 代际取表：混代各取各表；新轴分桶 ───────────────────────────────────────

def test_mixed_generations_use_own_tables():
    """vA10 档与现行代档混算时各取各表（同名档键费率不同不混用）；锚档
    level→bandKey 同样按代际取表（vA10 的 L3=mid_15_35）；代际缺省回落旧
    四档表（未知档键代表概率 None 不计入 Brier，不抛异常）。"""
    cur = QUESTION_SET_VERSION_AUCTION_LEADER
    assert E._anchor_band(3, "vA10") == "mid_15_35"
    assert E._anchor_band(3, cur) == "low_lt15"
    assert E._anchor_band(3, None) is None
    assert E._anchor_band("bad", "vA10") is None
    docs = [
        _doc(_id="a", questionSetVersion="vA10", structAnchorLevel=3,
             sealAnchorGap=0,
             auctionSealProbabilities={"vlow_lt8": 1.0}, outcomeSealedToday=False),
        _doc(_id="b", questionSetVersion=cur, auctionSealToday="vhigh_ge65",
             structAnchorLevel=5, sealAnchorGap=0,
             auctionSealProbabilities={"vhigh_ge65": 1.0}, outcomeSealedToday=True),
        _doc(_id="c", questionSetVersion=None, auctionSealToday="high_ge65",
             auctionSealProbabilities={"vhigh_ge65": 1.0}, outcomeSealedToday=False),
    ]
    m = E._metrics(docs)
    # model Brier：a 用 vA10 表 0.049、b 用现行表 0.824；c 旧表无 vhigh_ge65
    # 键 → p=None 不计入（n=2）
    assert m["brier"] == round(((0.049 - 0) ** 2 + (0.824 - 1) ** 2) / 2, 4)
    assert m["baselines"]["model"]["n"] == 2
    # anchor：a L3 → vA10 mid_15_35=0.28；b L5 → 现行 0.824；c 无锚档表回落
    # baseRate（单日全样本 1/3）
    bl = m["baselines"]
    assert bl["anchor"]["brier"] == round(
        ((0.28 - 0) ** 2 + (0.824 - 1) ** 2 + (1 / 3 - 0) ** 2) / 3, 4)


def test_new_axis_buckets_skip_old_and_group_new():
    """新轴分桶只统计带 structFacts.openAtLimit 新键的档（旧档/无载荷档跳过）；
    开盘位/承接厚薄/同板块跟风/炸板风险/封顶轴/板块降档各出 n/封板数/封板率。"""
    new_fa = {"openAtLimit": True, "absorbThin": False,
              "sectorFollowState": "counted", "sectorFollowN": 4,
              "breakRiskLevel": "mid", "caps": [], "sectorDemoted": False}
    docs = [
        _doc(_id="old", structAnchorLevel=1),
        _doc(_id="s1", structFacts=dict(new_fa), outcomeSealedToday=True),
        _doc(_id="s2", structFacts={**new_fa, "openAtLimit": False,
                                    "absorbThin": True,
                                    "sectorFollowN": 0,
                                    "breakRiskLevel": None,
                                    "caps": ["below_limit", "absorb_thin"],
                                    "sectorDemoted": True},
             outcomeSealedToday=False),
        _doc(_id="s3", structFacts={**new_fa, "sectorFollowState": "no_board",
                                    "sectorFollowN": None},
             outcomeSealedToday=False),
    ]
    ax = E._metrics(docs)["newAxisBuckets"]
    assert ax["openAtLimit"] == {
        "at_limit": {"n": 2, "sealedN": 1, "sealedRate": 50.0},
        "below_limit": {"n": 1, "sealedN": 0, "sealedRate": 0.0}}
    assert ax["absorbThin"] == {
        "thick": {"n": 2, "sealedN": 1, "sealedRate": 50.0},
        "thin": {"n": 1, "sealedN": 0, "sealedRate": 0.0}}
    assert ax["sectorFollow"] == {
        "3_5": {"n": 1, "sealedN": 1, "sealedRate": 100.0},
        "0": {"n": 1, "sealedN": 0, "sealedRate": 0.0},
        "no_board": {"n": 1, "sealedN": 0, "sealedRate": 0.0}}
    assert ax["breakRiskLevel"] == {
        "mid": {"n": 2, "sealedN": 1, "sealedRate": 50.0},
        "unknown": {"n": 1, "sealedN": 0, "sealedRate": 0.0}}
    assert ax["caps"] == {
        "none": {"n": 2, "sealedN": 1, "sealedRate": 50.0},
        "below_limit": {"n": 1, "sealedN": 0, "sealedRate": 0.0},
        "absorb_thin": {"n": 1, "sealedN": 0, "sealedRate": 0.0}}
    assert ax["sectorDemoted"] == {
        "false": {"n": 2, "sealedN": 1, "sealedRate": 50.0},
        "true": {"n": 1, "sealedN": 0, "sealedRate": 0.0}}
    # 宽度四轴与遗留候选监控桶：带 sectorBreadth 的档分组，旧载荷档 unknown/na
    docs.append(_doc(_id="s4", structFacts={**new_fa, "openAtLimit": False,
                                            "limitPct": 10.0, "matchPct": 4.22,
                                            "sectorBreadth": {"poolN": 61,
                                                              "nearN": 0,
                                                              "strongN": 8,
                                                              "amtRank": 3}},
                     outcomeSealedToday=True))
    ax = E._metrics(docs)["newAxisBuckets"]
    assert ax["breadthPoolN"]["31_plus"]["sealedN"] == 1
    assert ax["breadthPoolN"]["unknown"]["n"] == 3
    assert ax["breadthNearN"]["0"]["sealedRate"] == 100.0
    assert ax["breadthStrongN"]["6_plus"]["n"] == 1
    assert ax["breadthAmtRank"]["top_quarter"]["n"] == 1
    assert ax["nearLimitDist"]["gt1p5"]["n"] == 1
    assert ax["nearLimitDist"]["unknown"]["n"] == 1
    assert ax["nearLimitDist"]["na"]["n"] == 2
    assert ax["limitOpenStrongGe3"]["na"]["n"] == 2
    # 撮合涨幅带监控桶：s1/s2/s3 无 matchPct → unknown；s4 撮合 4.22<半限 → 候选带
    assert ax["matchedBand"]["3p5_to_half"]["n"] == 1
    assert ax["matchedBand"]["3p5_to_half"]["sealedN"] == 1
    assert ax["matchedBand"]["unknown"]["n"] == 3


# ── 区间评估：分代分组与代际过滤 ───────────────────────────────────────────

class _Col:
    def __init__(self, docs):
        self.docs = docs

    def find(self, query=None, projection=None):
        out = []
        for d in self.docs:
            ok = True
            for k, v in (query or {}).items():
                val = d.get(k)
                if isinstance(v, dict):
                    if "$gte" in v and not (val is not None and val >= v["$gte"]):
                        ok = False
                    if "$lte" in v and not (val is not None and val <= v["$lte"]):
                        ok = False
                elif val != v:
                    ok = False
            if ok:
                out.append(dict(d))
        return out


class _Db:
    def __init__(self, docs):
        self._c = _Col(docs)

    def __getitem__(self, name):
        return self._c


def test_evaluate_range_groups_by_generation_and_filters():
    docs = [
        _doc(_id="a", questionSetVersion="vA10"),
        _doc(_id="b", questionSetVersion="vA9", auctionSealToday="mid_45_65",
             auctionSealProbabilities={"mid_45_65": 1.0}),
        _doc(_id="c", tradingDate="2026-12-03", questionSetVersion="vA10"),
        _doc(_id="d", tradingDate="2026-12-03", questionSetVersion="vA10",
             status="degraded"),
    ]
    db = _Db(docs)
    res = E.evaluate_range(db, "2026-12-03", "2026-12-04", question_set="vA10")
    assert res["settledDocs"] == 2
    assert res["tradingDates"] == ["2026-12-03", "2026-12-04"]
    assert list(res["byQuestionSetVersion"]) == ["vA10"], "代际过滤只留 vA10"
    assert res["degradedDocs"] == 1
    assert res["topLevelCaliber"] == "by_question_set_version_only"
    res_all = E.evaluate_range(db, "2026-12-03", "2026-12-05")
    assert res_all["settledDocs"] == 3
    assert list(res_all["byQuestionSetVersion"]) == ["vA10", "vA9"], "跨代分代不混算"


def test_evaluate_single_date_keeps_generation_breakdown_shape():
    """单日 evaluate 输出形态兼容（settledDocs/byQuestionSetVersion 分代）+
    新增锚档桶与三基线键；单日所有代际 baseRate=全样本率（looDay=False）。"""
    docs = [_doc(_id="a", questionSetVersion="vA10", structAnchorLevel=1,
                 sealAnchorGap=0),
            _doc(_id="b", questionSetVersion="vA9", auctionSealToday="mid_45_65",
                 auctionSealProbabilities={"mid_45_65": 1.0})]
    res = E.evaluate(_Db(docs), DATE)
    assert res["settledDocs"] == 2
    assert res["date"] == DATE
    assert set(res["byQuestionSetVersion"]) == {"vA10", "vA9"}
    assert res["byQuestionSetVersion"]["vA10"]["anchorBuckets"] == \
        {"L1": {"n": 1, "sealedRate": 0.0}}
    assert res["byQuestionSetVersion"]["vA10"]["gapStats"] == {"0": 1}
    assert res["byQuestionSetVersion"]["vA10"]["baselines"]["looDay"] is False
    assert res["byQuestionSetVersion"]["vA9"]["baselines"]["looDay"] is False
