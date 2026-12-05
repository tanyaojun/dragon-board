# -*- coding: utf-8 -*-
"""竞价试盘行渲染器（auction_trial_line，增量2 骨架 2026-11-14c）测试。

依据：auction-trial-source-survey-20261114.md §4 天普 605255 真实样本。
纪律：缺位字段不出现（红线 8）；jj_percent 是 09:25 撮合开盘涨幅，试盘窗早于撮合
结束标「撮合前离开试盘池」；
金额语义待定案只出 App 原名数值；合同定案前 build_one trial=None → 整行缺席。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.analysis.hotlist import auction_leader_ammo as AL

# 天普 605255 11-13 试盘行（勘察 §4 原始样本；金额以 WzsLinker 呈现形态传串）
TP_ROW = {"start_time": "09:15:01", "end_time": "09:18:13",
          "first_amount": "756万", "first_add": "40万", "max_amount": "961万",
          "last_amount": "898万", "jj_percent": 4.78, "jj_amount": "1398万",
          "jj_turnover": 0.15}


def test_full_row_tp_sample():
    ln = AL.auction_trial_line(TP_ROW)
    assert ln == ("竞价试盘（09:15:01–09:18:13，撮合前离开试盘池）：首开 756万，首加 40万，"
                  "最大 961万，最终 898万；撮合涨幅 +4.78%（09:25 匹配）")


def test_jj_group_needs_both_timepoints():
    """start/end 任一缺 → jj_percent/jj_amount/jj_turnover 整组不出（时点不可锚）。"""
    row = {**TP_ROW, "end_time": None}
    ln = AL.auction_trial_line(row)
    assert ln == "竞价试盘（09:15:01 起）：首开 756万，首加 40万，最大 961万，最终 898万"
    assert "撮合涨幅" not in ln and "竞价成交" not in ln


def test_full_window_annotated_as_match():
    row = {**TP_ROW, "end_time": "09:25:00"}
    ln = AL.auction_trial_line(row)
    assert "撮合涨幅 +4.78%（09:25 匹配）" in ln and "离开试盘池" not in ln


def test_numeric_amounts_formatted():
    row = {"start_time": "09:15:02", "end_time": "09:20:11",
           "first_amount": 756_000.0, "max_amount": 961_000.0,
           "jj_percent": -1.5, "jj_amount": 1_398_000.0}
    ln = AL.auction_trial_line(row)
    assert "首开 75.6万" in ln and "最大 96.1万" in ln
    assert "撮合涨幅 -1.50%（09:25 匹配）" in ln and "09:15:02–09:20:11，撮合前离开试盘池" in ln
    assert "最终" not in ln and "换手" not in ln


def test_zero_and_missing_fields_absent_line_absent_when_empty():
    assert AL.auction_trial_line({}) is None                      # 全缺 → 整行缺席
    assert AL.auction_trial_line(None) is None
    assert AL.auction_trial_line({"max_amount": 0}) is None       # 零值不投喂
    row = {"start_time": "09:15:01", "end_time": "09:18:13",
           "jj_percent": 0, "jj_amount": 0, "jj_turnover": 0}
    assert AL.auction_trial_line(row) is None                     # 时点可锚但无量值 → 缺席
    assert AL.auction_trial_line({**TP_ROW, "jj_percent": None,
                                  "jj_amount": None}) is not None  # 部分缺位不占位


def test_pre_percent_not_in_narrative():
    """昨涨幅交叉走 corpusState.trialState.prevPercentCross 结构化留痕，不进叙事。"""
    ln = AL.auction_trial_line({**TP_ROW, "pre_percent": 10.0})
    assert "昨涨幅" not in ln and "pre_percent" not in ln


def test_leader_narrative_order_trial_before_bid_match():
    """时间序：09:15 推送 → 竞价试盘 → 09:25 匹配 → 结构行（试盘行紧邻竞价组）。"""
    text = AL.build_auction_leader_narrative(
        date="2026-11-16", prev_date="2026-11-13",
        leader_name="中重科技", leader_code="603135", board="机器人",
        push_line="竞价看龙头推送（09:15 试盘价）：09:15 中重科技 +3.00%",
        bid_line="竞价（09:25 匹配价）：中重科技 竞价涨幅 +4.78%",
        structure="昨日（2026-11-13）结构：连板 3 板，昨日封板（首封 09:47）",
        trial_line=AL.auction_trial_line(TP_ROW), evidence_block="题材证据块：测试")
    i_push = text.index("竞价看龙头推送")
    i_trial = text.index("竞价试盘")
    i_bid = text.index("竞价（09:25 匹配价）")
    assert i_push < i_trial < i_bid


def test_no_trial_line_when_absent():
    text = AL.build_auction_leader_narrative(
        date="2026-11-16", prev_date="2026-11-13",
        leader_name="中重科技", leader_code="603135", board="机器人",
        push_line=None, bid_line=None, structure=None,
        trial_line=AL.auction_trial_line(None), evidence_block="题材证据块：测试")
    assert "竞价试盘" not in text


def test_vA3_archetype_supply_alignment():
    """五夹具（vA3 预登记 §6.1）：形态题判据引用的字段在五类真实形态的试盘行中齐备
    （供给对齐验收；行值取自 11-13 真实缓存/勘察样本，金额数值元口径）。"""
    # 硬一字（兴欣新材 11-13）：end=09:25:00 全匹配 + 试盘顶死
    ln = AL.auction_trial_line({"start_time": "09:15:00", "end_time": "09:25:00",
                                "first_amount": 467_750_000.0, "first_add": 105_930_000.0,
                                "max_amount": 576_470_000.0, "last_amount": 552_570_000.0,
                                "jj_percent": 9.99, "jj_amount": 9_792_704.0,
                                "jj_turnover": 0.72})
    assert "竞价试盘（09:15:00–09:25:00）" in ln and "+9.99%" in ln
    assert "撮合涨幅 +9.99%（09:25 匹配）" in ln and "首开 4.68亿" in ln and "最终 5.53亿" in ln
    # 全匹配+资金撤减（合成于 11-13 真实分布）：撤减合读证据（最终<首开）在场
    ln = AL.auction_trial_line({"start_time": "09:15:00", "end_time": "09:25:00",
                                "first_amount": 200_000_000.0, "last_amount": 120_000_000.0,
                                "jj_percent": 8.0})
    assert "首开 2.00亿" in ln and "最终 1.20亿" in ln   # 撤减（最终<首开）合读证据在场
    # 天普形态 cancel_neutral（605255 11-13）：可撤窗撤单 + 0-50% 限价 + 维持
    ln = AL.auction_trial_line({"start_time": "09:15:01", "end_time": "09:18:13",
                                "first_amount": 7_560_000.0, "first_add": 400_000.0,
                                "max_amount": 9_610_000.0, "last_amount": 8_980_000.0,
                                "jj_percent": 4.78, "jj_amount": 13_979_616.0})
    assert "09:15:01–09:18:13，撮合前离开试盘池" in ln and "+4.78%" in ln and "首加 40.0万" in ln
    # 中重形态 cancel_weak（603135 11-13）：极早撤 + 试盘负涨幅
    ln = AL.auction_trial_line({"start_time": "09:15:02", "end_time": "09:15:20",
                                "first_amount": 20_330_000.0, "last_amount": 21_160_000.0,
                                "jj_percent": -2.36})
    assert "09:15:02–09:15:20，撮合前离开试盘池" in ln and "-2.36%" in ln
    # 大胜达形态 cancel_strong（603687 11-13）：可撤窗末段撤单 + 高强度 + 撤减
    ln = AL.auction_trial_line({"start_time": "09:15:00", "end_time": "09:19:51",
                                "first_amount": 121_000_000.0, "last_amount": 23_280_000.0,
                                "jj_percent": 6.73})
    assert "09:15:00–09:19:51，撮合前离开试盘池" in ln and "+6.73%" in ln and "最终 2328.0万" in ln


def test_vA3_hard_oneword_bid_zero_is_true_zero_not_weak():
    """一字板分支供给：bid 行真零成交（一字板无对手盘）**显式渲染 0 值**（真零是数据
    事实、与缺位不同）——封板题一字板分支可引用「匹配价≈限价 + 成交/换手真零」。"""
    bid = [{"label": "兴欣新材", "item": {"bidding_pct": 9.99, "bidding_net": 0,
                                          "bidding_turnover": 0, "bidding_amount": 0,
                                          "zt_buy_amount": 93_013_190.0}}]
    ln = AL.auction_bid_line(bid)
    assert ln is not None and "竞价涨幅 +9.99%" in ln
    assert "竞价成交额 0.0万" in ln and "竞价净额 0.0万" in ln and "竞价换手 0.00%" in ln
    assert "涨停委买额" in ln          # 委买 9300万 在场（天普 11-13 同款）


def test_vA3_c_audit_trial_supply_alignment():
    """C 轨道审计回归（2026-11-14 base-rate-60d 评估后）：
    ① 试盘行渲染字段全部被形态题供给清单引用（无死引用/漏供给）；成交/换手
    不在试盘行（竞价行「竞价成交额/竞价换手」是判据引用的单一事实源）；
    ② 结局字段（percent 收盘涨幅）不渲染——试盘行是 09:25 前可观测事实，
    look-ahead 泄漏 = 叙事假证据（天普 11-12 池漏档同级教训）。"""
    trial = {"start_time": "09:15:01", "end_time": "09:18:13", "jj_percent": 4.78,
             "jj_amount": 13_979_616.0, "jj_turnover": 0.15,
             "first_amount": 7_560_000.0, "first_add": 400_000.0,
             "max_amount": 9_610_000.0, "last_amount": 8_980_000.0,
             "percent": 9.99, "circulated_value": 9_428_505_600.0,
             "pre_percent": 10.0, "price": "73.82", "bk_name": "半导体(3)"}
    ln = AL.auction_trial_line(trial)
    assert ln is not None
    # ① 渲染字段 + 判据供给清单引用（试盘行与题面供给对齐，缺一即漂移）
    pairs = (("start_time", "09:15:01", "时点"), ("end_time", "09:18:13", "时点"),
             ("jj_percent", "撮合涨幅", "撮合涨幅"), ("first_amount", "首开", "首开额"),
             ("first_add", "首加", "首加额"), ("max_amount", "最大", "最大额"),
             ("last_amount", "最终", "最终额"))
    supply = AL.QUESTIONS_AUCTION_LEADER["auction_process_shape"]["instructions"]
    for field, shown, cited in pairs:
        assert shown in ln, f"{field} 渲染缺席"
        assert cited in supply, f"{field} 未被判据供给清单声明（死引用或漏供给）"
    # 成交/换手不进试盘行（判据引用走竞价行，供给清单仍声明竞价成交额/竞价换手）
    assert "竞价成交" not in ln and "换手" not in ln and "1398" not in ln and "0.15" not in ln
    assert "竞价成交额" in supply and "竞价换手" in supply
    # ② 结局字段不进叙事
    assert "9.99" not in ln and "收盘" not in ln and "流通市值" not in ln \
        and "73.82" not in ln and "半导体" not in ln


def test_trial_line_noncanonical_end_no_semantic_note():
    """review finding-2：end 非规范串（未补零带冒号/垃圾）不参与 ≥09:25 字典序比较
    ——时点不可锚 = 快照三列整组不出（量价累计段保留），头部不渲染假时间。"""
    for end in ("9:20:00", "abc"):
        trial = {"start_time": "09:15:01", "end_time": end, "jj_percent": 4.78,
                 "jj_amount": 13979616.0, "last_amount": 8980000.0}
        ln = AL.auction_trial_line(trial)
        assert ln is not None
        assert "竞价全程匹配" not in ln and end not in ln
        assert "撮合涨幅" not in ln          # 时点不可锚 → 快照组不出
        assert "最终 898.0万" in ln          # 量价累计段是真实事实，保留


# ══════ 六件套行状态门（2026-11-19 竞价三字段投影层裁决）══════

def test_bid_line_dropped_stock_net_absent_amount_present():
    """掉池股：额=col10 掉池前观测、换手=派生照出；净额未公布 → 整段缺席
    （无占位符，红线 8）；信息量门槛经额可读自然通过。"""
    item = {"bidding_pct": 9.99, "bidding_net": None, "bidding_turnover": 0.6132,
            "bidding_amount": 124381050.0, "zt_buy_amount": 124802850.0,
            "trio_state": "dropped_pre_match", "bidding_net_state": "missing"}
    ln = AL.auction_bid_line([{"label": "华胜天成", "item": item}])
    assert ln == ("竞价（09:25 匹配价）：华胜天成 竞价涨幅 +9.99% 竞价换手 0.61% "
                  "竞价成交额 1.24亿 涨停委买额 1.25亿")
    assert "竞价净额" not in ln and "不可考" not in ln


def test_bid_line_true_zero_net_emitted():
    """留池撮合后真 0（一字无对手盘）是事实照出——状态门而非值门。"""
    item = {"bidding_pct": 10.03, "bidding_net": 0.0, "bidding_turnover": 0.0,
            "bidding_amount": 0.0, "zt_buy_amount": 5e6,
            "trio_state": "in_pool_matched", "bidding_net_state": "published"}
    ln = AL.auction_bid_line([{"label": "天目药业", "item": item}])
    assert "竞价净额 0.0万" in ln and "竞价成交额 0.0万" in ln


def test_bid_line_all_missing_row_absent():
    """榜外股投影三 None + 其余字段缺 → 整行缺席（不伪造）。"""
    item = {"bidding_pct": None, "bidding_net": None, "bidding_turnover": None,
            "bidding_amount": None, "zt_buy_amount": None,
            "trio_state": "not_in_auction_pool"}
    assert AL.auction_bid_line([{"label": "榜外股", "item": item}]) is None


# ══════ B2 竞价事实行整理（预登记 auction-leader-b2-narrative-tidy-20261128）══════

def test_b2_trial_line_only_committee_trajectory():
    """试盘行只留委买额轨迹：撮合涨幅段保留，竞价成交/换手不渲染（竞价行单一事实源）。"""
    ln = AL.auction_trial_line(TP_ROW)
    assert "撮合涨幅 +4.78%" in ln and "首开 756万" in ln and "最终 898万" in ln
    assert "竞价成交" not in ln and "换手" not in ln and "1398" not in ln and "0.15" not in ln


def test_b2_series_line_grouped_dimensions_with_diff():
    """过程事实行按维度分组：涨幅组（首帧→末帧「→」链 + 差读数）与委买额组以
    「；」分隔；首帧>撮合 → 回落差、<撮合 → 抬升差、两位零差/非数值不出。"""
    facts = {"first": {"ts": 1765275305, "bidding_pct": 7.20},
             "max": {"ts": 1765275760, "zt_buy_amount": 3.0e8},
             "last": {"ts": 1765275910, "bidding_pct": 5.80}}
    ln = AL.bidding_series_line(facts, matched_pct=6.14)
    assert ln.startswith("竞价过程事实：")
    assert "首帧涨幅 7.20%" in ln and "末帧 5.80%" in ln and "委买额峰值 3.00亿" in ln
    assert "首帧→撮合回落 1.06 个百分点" in ln
    assert ln.index("首帧涨幅") < ln.index("首帧→撮合") < ln.index("委买额峰值")
    assert "；" in ln and "首帧竞价涨幅" not in ln
    ln = AL.bidding_series_line(facts, matched_pct=8.0)
    assert "首帧→撮合抬升 0.80 个百分点" in ln
    ln = AL.bidding_series_line(facts, matched_pct=7.20)
    assert "首帧→撮合" not in ln                       # 零差（含 |d|<0.005）不出
    ln = AL.bidding_series_line(facts, matched_pct="6.14")
    assert "首帧→撮合" not in ln                       # 非数值不参与


def test_b2_series_line_diff_requires_first_frame_rendered():
    """首帧段缺席（缺时点/缺值）→ 差段不出（不引叙事外事实）；单组渲染无「；」。"""
    no_ts = {"first": {"bidding_pct": 7.20}, "last": {"ts": 1, "bidding_pct": 5.0}}
    ln = AL.bidding_series_line(no_ts, matched_pct=4.0)
    assert "首帧→撮合" not in ln and "首帧涨幅" not in ln and "末帧 5.00%" in ln
    first_only = {"first": {"ts": 1765275305, "bidding_pct": 7.20},
                  "max": {"ts": 1765275760, "zt_buy_amount": 3.0e8}}
    ln = AL.bidding_series_line(first_only, matched_pct=6.14)
    assert "首帧涨幅 7.20%" in ln and "首帧→撮合回落 1.06 个百分点" in ln
    assert ln.index("首帧涨幅") < ln.index("首帧→撮合") < ln.index("委买额峰值")
    amt_only = {"max": {"ts": 1765275760, "zt_buy_amount": 3.0e8}}
    assert AL.bidding_series_line(amt_only) is None   # 无首/末帧=整行缺席（既有合同）
    pct_only = {"first": {"ts": 1765275305, "bidding_pct": None},
                "max": {"ts": 1765275760, "zt_buy_amount": 3.0e8},
                "last": {"ts": 1765275910, "bidding_pct": None}}
    ln = AL.bidding_series_line(pct_only)
    assert ln == "竞价过程事实：委买额峰值 3.00亿（18:22:40）"   # 帧在而 pct 缺 → 仅额组


def test_b2_board_belong_bridge_tracks():
    """板块归属口径桥：推送概念/试盘板块/产业树各轨异名才出；产业树名与试盘板块
    名同名一轨只出现一次；全同名无括注。"""
    base = dict(date="2026-11-28", prev_date="2026-11-27",
                leader_name="中嘉博创", leader_code="000889", board="国产算力",
                push_line=None, bid_line=None, structure=None,
                evidence_block="题材证据块：测试")
    narr = AL.build_auction_leader_narrative(
        push_board="算力", trial_board="算力", industry_name="国产算力芯片", **base)
    assert ("板块归属：国产算力（竞价推送概念：算力；试盘板块：算力；"
            "产业树：国产算力芯片）") in narr
    narr = AL.build_auction_leader_narrative(
        push_board="国产算力", trial_board="国产算力", industry_name="国产算力", **base)
    assert "板块归属：国产算力\n" in narr and "竞价推送概念" not in narr
    narr = AL.build_auction_leader_narrative(
        push_board=None, trial_board="算力", industry_name="算力", **base)
    assert "板块归属：国产算力（试盘板块：算力）" in narr
    narr = AL.build_auction_leader_narrative(
        push_board=None, trial_board=None, industry_name=None, **base)
    assert "板块归属：国产算力\n" in narr and "（" not in narr.split("\n")[2]
