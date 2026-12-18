# -*- coding: utf-8 -*-
"""jev 语料叙事卫生红线测试（AGENTS §1.2-8，2026-11-09 龙江交通语料污染复盘）。

红线：投喂 jev 的语料叙事文本只放数据事实与最简缺失标注（「不可考」/「未生成」）；
口径说明、校准声明、采集/统计窗口注、判据指引等**开发注释一律禁止进叙事**——它们
随每次构建叙事重新注入而反复堆积，浪费 token 且干扰 jev 判定。开发口径只允许留在：
- 代码注释/文档字符串；
- 结构化落库字段（window_note / poolMissing / evidenceMissingReason 等审计载荷）；
- docs/。

本测试对全部叙事行构建函数用代表性输入逐行断言黑名单短语缺席；未来新增叙事行
（或改行文）被本测试拦住，防止污染再次堆积。黑名单新增词条须同步 AGENTS §1.2-8。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.analysis.hotlist import theme_event_digest as D
from backend.analysis.hotlist import theme_leader_ammo as A

# 开发注释黑名单：出现任一子串即违规。「不可考」「未生成」「非收盘帧」「单位待校验」
# 「弱匹配」「数据时点」「原始值」等数据事实/缺失标注不在黑名单内。
FORBIDDEN = (
    "程序直读",
    "供校准参考",
    "不作判据",
    "统计窗口",
    "未标注",
    "不自算",
    "原样透出",
    "原样 ",
    "未落库",
    "采集帧",
    "抓取",
    "不代表无催化",
    "≠",
    "事实披露",
    "非方向信号",
    "非当日重问",
    "两源口径差",
    "口径自证",
    "如实标注",
    "注意：",
    "断流/见顶",
    "本行不适用",
    "截断",
    "（另 ",
    "近并列",
    "口径哨兵",
    "fail-visible",
    "状态机",
    "匹配方式",
    "弱匹配",
    "最近记录日",
    "梯队串",
    "全窗",
    "日历源",
    "取数日",
    "节点",
    "层1",
    "层2",
    "拉取失败",
    "KPL直播播报",
    # 2026-11-18 用户红线裁决：开发语义/版本号/源口径注禁入投喂文本
    "停牌分支",
    "语料源",
    "新增监管",
    "零新增",
    "日线数据洞",
    "停牌前口径",
    "截至最近可用日线",
    # 2026-11-18 用户裁决：「无匹配」占位行整行缺席（2026-11-10 保留例外收窄）
    "无匹配",
)

# 版本号形态：题面代际标签（v12）/（v13 修订）与 AMMO 日期版本 2026-11-18c
# 一律禁入叙事（纯日期 2026-11-19 是数据事实，不在禁列）。
_VERSION_RE = re.compile(r"（v\d+[^）]*）|\d{4}-\d{2}-\d{2}[a-z]")


def _assert_clean(text: str | None, ctx: str) -> None:
    if text is None:
        return   # 缺数据 → 整行缺席，同样合规（AGENTS §1.2-8）
    assert isinstance(text, str) and text, f"{ctx}: 出行必须非空"
    hits = [w for w in FORBIDDEN if w in text]
    hits += _VERSION_RE.findall(text)
    assert not hits, f"{ctx}: 语料叙事含开发注释/版本号 {hits}\n---\n{text}\n---"


def _assert_absent(text: str | None, ctx: str) -> None:
    """缺数据/无信息量场景：必须整行缺席（None），不留占位。"""
    assert text is None, f"{ctx}: 缺数据应整行缺席，实际出行：\n---\n{text}\n---"


# ── 市场情绪周期语料段（relay v8 融合，2026-11-12）────────────────────

class _McCol:
    def __init__(self, doc):
        self._doc = doc

    def find_one(self, q, projection=None):
        return self._doc


class _McDb:
    def __init__(self, doc):
        self._c = _McCol(doc)

    def __getitem__(self, k):
        return self._c


def _mc_doc(events):
    return {"_id": "2026-11-11:MARKET_CYCLE", "state": "wzs", "daysInState": 2,
            "transition": {"from": "ice", "to": "wzs"}, "events": events,
            "ceiling": {"maxBoard": 7, "threePlusN": 6, "prevCeiling20": 11},
            "anchor": {"main": {"code": "002578", "name": "闽发铝业", "height": 7,
                                "poolDay": "2026-11-10", "leaderSealedToday": False},
                       "growth": {"code": "301697", "name": "贝特利", "height": 3,
                                  "poolDay": "2026-11-06", "leaderSealedToday": True}}}


def test_hygiene_market_cycle_lines_all_event_variants():
    from backend.operations import jev_relay_index as R
    variants = [
        [],
        [{"type": "highTolerance", "code": "002578", "name": "闽发铝业", "subtype": "rebound"}],
        [{"type": "highCollapse", "code": "600111", "name": "昨龙", "subtype": "1day"}],
        [{"type": "spaceBreakthrough", "maxBoard": 8, "prevCeiling": 7,
          "stocks": [{"code": "600825", "name": "新华传媒"}]}],
        [{"type": "spaceCompress", "maxBoard": 3, "lowStreak": 2, "maxBoardThreshold": 4}],
    ]
    for evs in variants:
        lines = R.market_cycle_lines(_McDb(_mc_doc(evs)), "2026-11-11")
        assert lines and lines[0] == "【市场情绪周期】"
        for ln in lines:
            _assert_clean(ln, f"market_cycle_lines(events={evs})")
    # 缺档 → 整段缺席（fail-visible，3 题落 insufficient_evidence）
    assert R.market_cycle_lines(_McDb(None), "2026-11-11") == []


def test_hygiene_prev_phase_line_all_variants():
    """v9 昨日相位软参照行（relay-v9 §五）：全相位中文变体过黑名单；无开发注释。"""
    from backend.operations import jev_relay_index as R
    for ph, cn in R._PHASE_CN.items():
        for dip in (1, 3, 12):
            _assert_clean(f"昨日相位：{cn} · 已持续 {dip} 日", f"prev_phase({ph},{dip})")
        _assert_clean(f"昨日相位：{cn}", f"prev_phase({ph},no_dip)")


# ── 个股画像行族（theme_leader_ammo） ────────────────────────────────

GENE_ITEM = {"stock_id": "000525", "gene": {"zt_count": 4, "premium5_count": 1,
                                            "next_day_red_pct": 50, "first_seal_pct": 100,
                                            "first_broken_pct": 0, "lianban_pct": 50},
             "raw": [4, 1, 50, 100, 0, 50], "window_note": "上游未标注统计窗口",
             "same_day": True, "fetched_date": "2026-11-09"}

SEAL_ITEM = {"zt_tur": 77237472.0, "max_zt_tur": 407660096.0,
             "real_float": 4422390777.0, "real_turnover": 14.31,
             "main_net": 148080233.0, "amount": 593597266.0, "price": "",
             "pool_state": "sealed", "last_seen_ts": 1794119726.2,
             "zt_time": 1793929260.0, "last_zt_time": 1793929260.0}


def test_hygiene_structure_facts_line():
    ln = A.structure_facts_line({"streak": 2, "ladderFollowers": 4, "leaderSealedToday": True},
                                {"state": "mainrise", "stateCn": "主升"})
    _assert_clean(ln, "structure_facts_line")


def test_hygiene_gene_line_all_variants():
    _assert_clean(A.zt_gene_line([{"label": "主板龙一 X", "item": GENE_ITEM}]),
                  "zt_gene_line(同日)")
    backfill = dict(GENE_ITEM, same_day=False, fetched_date="2026-11-10")
    _assert_clean(A.zt_gene_line([{"label": "主板龙一 X", "item": backfill}]),
                  "zt_gene_line(回填)")
    _assert_absent(A.zt_gene_line([{"label": "主板龙一 X", "item": {}}]),
                   "zt_gene_line(缺语料 → 整行缺席)")


def test_hygiene_notice_count_line_all_variants():
    item = {"counts": {"announcement": 2, "report": 0, "news": None},
            "upstream_date": "20261109",
            "window_note": "计数统计窗口上游未标注（公告/研报/新闻计数原样透出，不自算不反推）"}
    _assert_clean(A.notice_count_line([{"label": "主板龙一 X", "item": item,
                                        "poolMissing": None}]),
                  "notice_count_line(公告≥1)")
    # 后端取不到 → 整行缺席，不留一个字（用户 2026-11-10 裁决）
    _assert_absent(A.notice_count_line([{"label": "主板龙一 X", "item": None,
                                         "poolMissing": "no_notice_corpus"}]),
                   "notice_count_line(取不到)")
    # 无判读信息量（公告/研报均 0，仅新闻计数）→ 整行缺席
    _assert_absent(A.notice_count_line([{"label": "主板龙一 X", "item": {
        "counts": {"announcement": 0, "report": 0, "news": 1},
        "upstream_date": "20261109"}}]),
        "notice_count_line(0/0/1 无信息量)")


def test_hygiene_theme_heat_line_all_variants():
    themes = [{"id": "80001", "name": "光伏", "number": 96.5},
              {"id": "80002", "name": "次新", "number": None}]
    _assert_clean(A.theme_heat_line([{"label": "主板龙一 X", "themes": themes,
                                      "poolMissing": None}]),
                  "theme_heat_line(含非数值 number)")
    # 缺语料/不在池/题材库为空 → 整行缺席
    _assert_absent(A.theme_heat_line([{"label": "主板龙一 X", "themes": None,
                                       "poolMissing": "no_theme_corpus"}]),
                   "theme_heat_line(缺语料)")


def test_hygiene_seal_quality_line_all_variants():
    _assert_clean(A.seal_quality_line([{"label": "主板龙一 X", "item": SEAL_ITEM,
                                        "frameAt": "21:11"}]),
                  "seal_quality_line(正常)")
    _assert_clean(A.seal_quality_line([{"label": "主板龙一 X", "item": SEAL_ITEM,
                                        "frameAt": "14:35"}]),
                  "seal_quality_line(非收盘帧)")
    # 单位待校验（题面 v16 引用的固定字样，数据事实，允许）但不带「无法自证」类口径注
    bad_unit = dict(SEAL_ITEM, zt_tur=5e11, real_float=4.4e9)   # 越界带
    line = A.seal_quality_line([{"label": "龙一 X", "item": bad_unit, "frameAt": "15:00"}])
    _assert_clean(line, "seal_quality_line(越界带)")
    _assert_clean(A.seal_quality_line([{"label": "主板龙一 X", "item": None,
                                        "frameAt": None, "unsealed": True}]),
                  "seal_quality_line(未封板，判读事实保留)")
    _assert_absent(A.seal_quality_line([{"label": "主板龙一 X", "item": None,
                                         "frameAt": None,
                                         "poolMissing": "no_archive"}]),
                   "seal_quality_line(缺档 → 整行缺席)")
    conflict = A.seal_quality_line([{"label": "主板龙一 X", "item": dict(SEAL_ITEM),
                                     "frameAt": "14:35", "unsealed": True}])
    _assert_clean(conflict, "seal_quality_line(未封板/池档矛盾)")


def test_hygiene_lhb_line_all_variants():
    facts = {"ok": True, "stocks": [
        {"code": "601188", "name": "龙江交通", "main_net_yuan": 2.7e7,
         "main_buy_yuan": 9.0e7, "main_sell_yuan": -3.8e7, "reason": "日涨幅偏离"}]}
    # 缺数据（取数失败/榜单未生成）→ 整行缺席
    _assert_absent(A.lhb_line({"ok": False, "empty_structured": True,
                               "order_sign_count": 3, "stocks": []}, codes=["601188"]),
                   "lhb_line(榜单未生成)")
    _assert_absent(A.lhb_line({"ok": False, "reason": "fetch_failed: boom"},
                              codes=["601188"]),
                   "lhb_line(取数失败)")
    _assert_absent(A.lhb_line(None, codes=["601188"]), "lhb_line(无数据)")
    _assert_clean(A.lhb_line(facts, codes=["300001"]), "lhb_line(相关个股 0 只，验证后缺席)")
    _assert_clean(A.lhb_line(facts, codes=["601188"]), "lhb_line(上榜)")
    # C（2026-11-11）：席位/机构兜底行只列已取得事实，无开发注释
    seat_facts = {"ok": False, "list_ok": True, "stock_ok": True,
                  "empty_structured": True, "groups": [], "stocks": [],
                  "stock_board": {"601188": {"name": "龙江交通", "buy_in": 2.4e8,
                                              "join_num": 3, "turnover": 12.5}},
                  "agency": {"601188": {"name": "龙江交通", "buy_in": -1.1e8,
                                         "join_num": 2, "turnover": 8.0}}}
    _assert_clean(A.lhb_line(seat_facts, codes=["601188"]),
                  "lhb_line(席位/机构兜底)")


def test_hygiene_auction_leader_lhb_self_and_peer_count_lines():
    """竞价个股档龙虎榜新行文（自身段+同伴计数）过黑名单：同伴条目折叠为
    「板内相关个股 N 只上榜」计数，不携带开发口径注。"""
    from backend.operations.auction_leader_label import _leader_lhb_line
    facts_self = {"ok": True, "list_ok": True, "stock_ok": True,
                  "stocks": [
                      {"code": "605255", "name": "天普股份",
                       "main_net_yuan": 8.6e7},
                      {"code": "603232", "name": "格尔软件",
                       "main_net_yuan": 7.3e7}],
                  "groups": [], "stock_board": {}, "agency": {}}
    codes = ["605255", "603232", "600715"]
    roles = {"605255": "待判龙头"}
    txt, n = _leader_lhb_line(facts_self, lhb_codes=codes, lhb_roles=roles,
                              self_code="605255", prev_date="2026-11-12")
    _assert_clean(txt, "个股档龙虎榜(自身在榜+同伴计数)")
    assert txt.endswith("板内相关个股另 1 只上榜") and n == 1
    facts_absent = {"ok": True, "list_ok": True, "stock_ok": True,
                    "stocks": [{"code": "603232", "name": "格尔软件",
                                "main_net_yuan": 7.3e7}],
                    "groups": [], "stock_board": {}, "agency": {}}
    txt2, _ = _leader_lhb_line(facts_absent, lhb_codes=codes, lhb_roles=roles,
                               self_code="605255", prev_date="2026-11-12")
    _assert_clean(txt2, "个股档龙虎榜(验证未上榜+同伴计数)")
    txt3, _ = _leader_lhb_line(
        {"ok": False, "list_ok": False, "stock_ok": False, "stocks": [],
         "groups": [],
         "stock_board": {"603232": {"name": "格尔软件", "buy_in": 2.4e8,
                                    "join_num": 3, "turnover": 12.5}},
         "agency": {}},
        lhb_codes=codes, lhb_roles=roles, self_code="605255",
        prev_date="2026-11-12")
    _assert_clean(txt3, "个股档龙虎榜(不可验证只出计数)")
    txt4, n4 = _leader_lhb_line(None, lhb_codes=codes, lhb_roles=roles,
                                self_code="605255", prev_date="2026-11-12")
    _assert_absent(txt4, "个股档龙虎榜(facts 缺席整行缺席)")
    assert n4 is None


def test_hygiene_reason_and_driver_cross_lines():
    _assert_clean(A.limitup_reason_line(
        [{"label": "主板龙一 龙江交通",
          "item": {"zt": "冰雪经济+中俄贸易受益", "plate": "冰雪产业"}}]),
        "limitup_reason_line")
    _assert_absent(A.limitup_reason_line([{"label": "主板龙一 龙江交通", "item": None}]),
                   "limitup_reason_line(缺原因 → 整行缺席)")
    _assert_absent(A.driver_cross_line(None),
                   "driver_cross_line(缺席 → 整行缺席)")
    _assert_absent(A.plate_strength_line({"ok": False, "reason": "unmatched"}),
                   "plate_strength_line(未匹配 → 整行缺席)")
    _assert_absent(A.plate_strength_line(
        {"ok": False, "reason": "fetch_failed: http 502"}),
        "plate_strength_line(接口异常 → 整行缺席)")
    _assert_clean(A.plate_strength_line({"ok": True, "rank": 3, "total": 100,
                                         "strength": 980, "pct": 2.1,
                                         "name": "冰雪经济"}),
                  "plate_strength_line(正常)")


def test_hygiene_plate_series_line():
    rank = [{"date": "2026-11-09", "strength": 31837, "main_net": -4.8e10,
             "amount": -4.0e11, "pct": 1.0, "pct": 1.0}]
    zt = [{"date": "2026-11-09", "zt_num": 16,
           "lz_info": "大业股份,0,2连板"}]
    _assert_clean(A.plate_series_line(rank, zt, plate_name="机器人概念",
                                      label_date="2026-11-09"),
                  "plate_series_line(正常，哨兵告警不进叙事)")
    _assert_clean(A.plate_series_line([], [], plate_name="X",
                                      label_date="2026-11-09",
                                      zt_fetch_error="http 502"),
                  "plate_series_line(拉取失败)")


def test_hygiene_live_and_market_summary_lines():
    _assert_clean(A.kpl_live_line(
        [{"time": "09:31", "comment": "冰雪产业异动拉升，龙江交通高开秒板"}],
        board="冰雪经济", total=54, window="09:15~15:00"),
        "kpl_live_line(命中)")
    _assert_clean(A.kpl_live_line([], board="冰雪经济", total=54,
                                  window="09:15~15:00"),
                  "kpl_live_line(无播报，验证后缺席)")
    _assert_absent(A.kpl_live_line([], board="冰雪经济",
                                   unavailable="实时流不可回放"),
                   "kpl_live_line(不可用 → 整行缺席)")
    _assert_clean(A.market_summary_line(
        {"comment": "三大指数高开震荡，收盘成交不足1.5万亿"}),
        "market_summary_line")


# ── 完整叙事（行序装配不得引入注释） ─────────────────────────────────

def test_hygiene_leader_and_sector_narrative_assembly():
    lines = {
        "theme_heat_line": "题材热度（KPL 题材库）：主板龙一 X=题材库语料不可考",
        "gene_line": "涨停基因：主板龙一 X=涨停6次、次日红盘100%",
        "reason_line": "涨停原因：主板龙一 龙江交通=冰雪经济",
        "notice_count_line": "公告计数（KPL 公告/研报/新闻）：主板龙一 X：公告 0/研报 0/新闻 1",
        "lhb_facts_line": "龙虎榜：--（当日分组榜单未生成）",
        "facts_line": "结构事实：周期状态=主升｜今日已封板=是",
    }
    text = A.build_leader_narrative(
        date="2026-11-09", market_line="涨停 53 家", structure="结构行", baseline="结构基线：…",
        evidence_block="【题材证据】\n题材语料未采集。", leader_name="龙江交通",
        leader_code="601188", **lines)
    _assert_clean(text, "build_leader_narrative")
    sector = A.build_sector_narrative(
        date="2026-11-09", market_line="涨停 53 家", structure="结构行", baseline="结构基线：…",
        evidence_block="【题材证据】\n板块级催化：产业树未映射（「冰雪经济」）",
        board="冰雪经济", reason_line="涨停原因：主板龙一 龙江交通=冰雪经济",
        lhb_facts_line="龙虎榜：--（当日分组榜单未生成）")
    _assert_clean(sector, "build_sector_narrative")


# ── 题材证据块（theme_event_digest，含未采集/未映射/热度序列形态） ────

class _FakeCol:
    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    def find(self, query=None, projection=None):
        return list(self.docs)

    def find_one(self, query=None, projection=None, sort=None):
        return self.docs[0] if self.docs else None

    def count_documents(self, query=None):
        return len(self.docs)


class _FakeDb:
    def __init__(self):
        self.cols = {}

    def __getitem__(self, name):
        return self.cols.setdefault(name, _FakeCol())


def test_hygiene_theme_evidence_block_empty_corpus():
    out = D.build_theme_evidence_block(_FakeDb(), board_name="冰雪经济",
                                       date="2026-11-09")
    _assert_clean(out["text"], "evidence_block(语料未采集)")


def test_hygiene_theme_evidence_block_unmapped_and_heat_series():
    db = _FakeDb()
    db.cols["jiuyan_ai_industry"] = _FakeCol([])
    out = D.build_theme_evidence_block(db, board_name="冰雪经济", date="2026-11-09")
    _assert_clean(out["text"], "evidence_block(未映射+热度序列空)")


def test_hygiene_theme_evidence_block_with_content():
    db = _FakeDb()
    db.cols["jiuyan_ai_industry"] = _FakeCol([
        {"code": "0400", "name": "冰雪经济", "level": 1, "hot": 9.43,
         "content": "2026年10月13日，黑龙江省冰雪旅游推介会举行。",
         "contentChangedDate": "2026-10-20", "lastFetchDate": "2026-11-09"}])
    out = D.build_theme_evidence_block(db, board_name="冰雪经济", date="2026-11-09")
    _assert_clean(out["text"], "evidence_block(有催化正文)")


def test_hygiene_s3_supplement_member_and_unverifiable():
    """2026-11-18 B9（review major-1 闭环，§1.2-8 程序性门禁）：S3 补充映射行族
    member / unverifiable 两变体全块过黑名单——「成分未核验」是数据事实标注
    （与「未证实」来源可靠性标注同类），非开发注；残桩缺席行「节点」违禁词已删。"""
    industry = [
        {"code": "B1", "name": "商业航天", "level": 1, "hot": 9.9,
         "content": "1、2026年9月23日晚，我国成功发射卫星互联网低轨 26 组卫星。",
         "contentChangedDate": "2026-10-20", "lastFetchDate": "2026-10-22",
         "path": ["商业航天"]},
    ]
    action = [{"_id": "2026-10-22:final", "fields": [
        {"name": "大消费", "count": 1, "stocks": [
            {"code": "sh600327", "name": "大东方",
             "expound": "零售+商业航天\n1、公司商业零售门店情况。"},
        ]},
    ]}]
    # member 变体：快照在场且龙头 ∈ 成分
    db = _FakeDb()
    db.cols["jiuyan_ai_industry"] = _FakeCol(industry)
    db.cols["jiuyan_industry_stocks"] = _FakeCol([
        {"_id": "B1", "kind": "jiuyan_industry_stocks", "name": "商业航天",
         "stocks": [{"code": "600327", "name": "大东方"}]}])
    db.cols["jiuyan_action"] = _FakeCol(action)
    out = D.build_theme_evidence_block(db, board_name="大消费", date="2026-10-22",
                                       leader_code="600327")
    assert out["s3State"] == "injected"
    _assert_clean(out["text"], "evidence_block(S3 member 注入)")
    # unverifiable 变体：快照缺席 → 披露式注入（成分未核验标注）
    db2 = _FakeDb()
    db2.cols["jiuyan_ai_industry"] = _FakeCol(industry)
    db2.cols["jiuyan_action"] = _FakeCol(action)
    out2 = D.build_theme_evidence_block(db2, board_name="大消费", date="2026-10-22",
                                        leader_code="600327")
    assert out2["s3State"] == "injected_unverifiable"
    assert "成分未核验" in out2["text"]
    _assert_clean(out2["text"], "evidence_block(S3 unverifiable 披露注入)")


def test_hygiene_20261111_new_lines():
    """2026-11-11 语料缺口补全新行（①→④）：黑名单零命中；缺数据整行缺席。"""
    rank_item = {"zt": "冰雪经济+中俄贸易受益", "plate": "冰雪产业", "rank": 15,
                 "rank_total": 5575, "rank_top": ["美邦服饰"], "zt_group": "2板",
                 "fx": "异动提醒", "jc": "股东拟减持", "jj": "", "pledge": ""}
    entries = [{"label": "主板龙一 龙江交通", "item": rank_item},
               {"label": "双创龙一 斯迪克", "item": None}]
    _assert_clean(A.limitup_reason_line(entries), "limitup_reason_line(热点摘引)")
    _assert_clean(A.popularity_rank_line(entries), "popularity_rank_line")
    _assert_clean(A.risk_profile_line(entries), "risk_profile_line")
    _assert_clean(A.bid_line([{"label": "主板龙一 龙江交通",
                               "item": {"bidding_pct": 4.32, "bidding_amount": 1.23e7}}]),
                  "bid_line")
    _assert_clean(A.board_zhaban_line({"zhabanN": 3}, detail=[
        {"name": "某股", "zt_time": 1794119726.2, "open_time": None}]),
        "board_zhaban_line(明细升级)")
    _assert_clean(A.board_dt_line([], lane_ok=True), "board_dt_line(验证缺席)")
    _assert_clean(A.board_dt_line(["A 股"], lane_ok=True), "board_dt_line(名单)")
    _assert_clean(A.lhb_forecast_line(
        [{"label": "待判龙一 603278", "item": {"stock_name": "某股", "hot_val": 35214,
                                               "hot_change": 1234,
                                               "main_net_amount": 1.48e8}}],
        lane_ok=True), "lhb_forecast_line")
    _assert_clean(A.lhb_realtime_line(
        [{"label": "相关个股 603278", "item": {"name": "某股"}}], lane_ok=True),
        "lhb_realtime_line")
    _assert_clean(A.zt_big_order_line(
        [{"label": "主板龙一 某股", "item": {"zt_tur": 77237472, "buy_tur": 100}}]),
        "zt_big_order_line")
    _assert_clean(A.bf_reason_line(
        [{"label": "主板龙一 某股", "item": {"desc": "光伏订单放量"}}]),
        "bf_reason_line")
    _assert_clean(A.abnormal_price_line(
        [{"label": "主板龙一 某股", "item": {"next_day_zf": 3.21}}]),
        "abnormal_price_line")
    _assert_clean(A.related_plate_line(
        [{"label": "主板龙一 某股", "board": "机器人", "knownThemes": [],
          "item": {"plates": [{"plate_name": "人形机器人", "plate_inc_rate": -1.63,
                               "stock_inc_rate": None}]}}]),
        "related_plate_line")
    # 缺数据 → 整行缺席
    _assert_absent(A.lhb_forecast_line([{"label": "X", "item": None}], lane_ok=False),
                   "lhb_forecast_line(无档)")
    _assert_absent(A.lhb_realtime_line([{"label": "X", "item": None}], lane_ok=False),
                   "lhb_realtime_line(无档)")
    _assert_absent(A.board_dt_line([], lane_ok=False), "board_dt_line(无档)")
    _assert_absent(A.bid_line([{"label": "X", "item": None}]), "bid_line(缺竞价)")


def test_hygiene_v17_sector_judgment_and_base_rate_lines():
    """v17 两新叙事行接入 §1.2-8 强制黑名单回归（review m3）；缺数据整行缺席。"""
    ans = {"theme_speculation_depth": {"choice": "fermenting", "confidence": 0.68},
           "theme_continuation": {"choice": "strong_extend", "confidence": 0.92}}
    _assert_clean(A.sector_judgment_line(ans), "sector_judgment_line")
    _assert_clean(A.base_rate_line({"n": 143, "ratePct": 21.7, "start": "2026-10-23",
                                    "end": "2026-11-10",
                                    "sealed": {"n": 100, "ratePct": 26.6},
                                    "broken": {"n": 43, "ratePct": 5.9}}),
                  "base_rate_line")
    _assert_absent(A.sector_judgment_line(None), "sector_judgment_line(缺判答)")
    _assert_absent(A.sector_judgment_line(
        {"theme_speculation_depth": {"choice": "insufficient"},
         "theme_continuation": {"choice": "insufficient"}}),
        "sector_judgment_line(双侧 insufficient)")
    _assert_absent(A.base_rate_line(None), "base_rate_line(无已结算行)")


def test_hygiene_auction_leader_vA1_lines():
    """竞价龙头 vA1 新叙事行接入 §1.2-8 强制黑名单回归（预登记 auction-leader-vA1）。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL
    push = [{"time": "09:15", "comment": "竞价看龙头：机器人中重科技",
             "stocks": [{"code": "603135", "name": "中重科技", "pct": 3.05,
                         "board": "机器人", "boardRaw": "机器人"}]}]
    _assert_clean(AL.auction_push_line(push), "auction_push_line")
    # 时点语义标注（2026-11-13 用户裁决）：双时点并存消解矛盾锚，措辞属市场机制语义
    pl = AL.auction_push_line(push)
    assert pl.startswith("竞价看龙头推送（09:15 试盘价）："), pl
    _assert_clean(AL.auction_push_line(push, codes=["603135"]), "auction_push_line(个股)")
    _assert_absent(AL.auction_push_line([]), "auction_push_line(无推送)")
    bid = [{"label": "中重科技", "item": {"bidding_pct": 3.05, "bidding_amount": 1.2e8,
                                          "bidding_turnover": 1.8, "bidding_net": 2e7},
            "peers": [{"name": "天普股份", "pct": 10.0, "amount": 1.2e8}]}]
    _assert_clean(AL.auction_bid_line(bid), "auction_bid_line")
    assert AL.auction_bid_line(bid).startswith("竞价（09:25 匹配价）："), "双时点语义标注"
    assert "额 1.20亿" in AL.auction_bid_line(bid), "peers 竞价额入叙事（身位题判据证据）"
    _assert_absent(AL.auction_bid_line([{"label": "X", "item": None}]), "auction_bid_line(缺竞价)")
    _assert_clean(AL.auction_structure_line(
        {"streak": 2, "sealedPrev": True, "ztTime": "09:41", "gain10": 21.5},
        prev_date="2026-11-12"), "auction_structure_line")
    _assert_absent(AL.auction_structure_line(None, prev_date="2026-11-12"),
                   "auction_structure_line(全缺)")
    _assert_clean(AL.auction_board_structure_line(
        [{"streak": 2, "sealedPrev": True}, {"streak": 1, "sealedPrev": True}],
        prev_date="2026-11-12"), "auction_board_structure_line")
    _assert_clean(AL.auction_base_rate_line(
        {"n": 40, "rate": 32.5, "start": "2026-11-13", "end": "2026-11-20"}),
        "auction_base_rate_line")
    _assert_absent(AL.auction_base_rate_line(None), "auction_base_rate_line(无已结算)")
    narr = AL.build_auction_leader_narrative(
        date="2026-11-13", prev_date="2026-11-12",
        leader_name="中重科技", leader_code="603135", board="机器人",
        push_line=AL.auction_push_line(push, codes=["603135"]),
        bid_line=AL.auction_bid_line(bid),
        structure=AL.auction_structure_line({"streak": 2, "sealedPrev": True},
                                            prev_date="2026-11-12"),
        base_rate=AL.auction_base_rate_line({"n": 40, "rate": 32.5}),
        evidence_block="题材证据块：测试")
    _assert_clean(narr, "build_auction_leader_narrative")
    sec = AL.build_auction_sector_narrative(
        date="2026-11-13", prev_date="2026-11-12", market_line="盘面事实：测试",
        board="机器人", push_line=AL.auction_push_line(push),
        board_structure=AL.auction_board_structure_line(
            [{"streak": 2, "sealedPrev": True}], prev_date="2026-11-12"),
        evidence_block="题材证据块：测试")
    _assert_clean(sec, "build_auction_sector_narrative")


def test_hygiene_auction_absorb_and_sector_follow_lines():
    """竞价承接行/板块竞价跟风行接入 §1.2-8 强制黑名单回归；行序=竞价行之后、
    昨日结构行之前（先承接后跟风）。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL
    _assert_clean(AL.auction_absorb_line(
        {"jj_amount": 2.047e7, "last_amount": 5.28e8, "circulated_value": 1.8e9,
         "amt0920": 6.5e7, "end_time": "09:25:00"}), "auction_absorb_line")
    _assert_clean(AL.auction_absorb_line(
        {"jj_amount": 2e6, "last_amount": 4.22e7, "end_time": "09:21:43"}),
        "auction_absorb_line(离池)")
    _assert_clean(AL.auction_absorb_line(
        {"jj_amount": 2e6, "last_amount": 1e7, "end_time": "09:25:00"}),
        "auction_absorb_line(流通缺)")
    _assert_absent(AL.auction_absorb_line({"end_time": "09:25:00"}),
                   "auction_absorb_line(委买额+成交额双缺)")
    _assert_absent(AL.auction_absorb_line(None), "auction_absorb_line(缺行)")
    _assert_clean(AL.auction_sector_follow_line(
        {"follow_n": 3, "state": "counted",
         "follow": [("600003", 5.2), ("600004", 5.1), ("600002", 5.0)]}),
        "auction_sector_follow_line")
    _assert_clean(AL.auction_sector_follow_line(
        {"follow_n": 4, "state": "counted",
         "follow": [("600003", 5.2), ("600004", 5.1), ("600002", 5.0),
                    ("600008", 5.0)]}),
        "auction_sector_follow_line(多于3只)")
    _assert_clean(AL.auction_sector_follow_line(
        {"follow_n": 0, "follow": [], "state": "counted"}),
        "auction_sector_follow_line(0只)")
    _assert_clean(AL.auction_sector_follow_line(
        {"follow_n": None, "follow": [], "state": "no_board"}),
        "auction_sector_follow_line(无板块归属)")
    _assert_absent(AL.auction_sector_follow_line(
        {"follow_n": None, "follow": [], "state": "missing"}),
        "auction_sector_follow_line(missing)")
    _assert_absent(AL.auction_sector_follow_line(None),
                   "auction_sector_follow_line(缺载荷)")
    _sb = {"poolN": 61, "nearN": 0, "strongN": 8, "amtRank": 3}
    _assert_clean(AL.auction_sector_follow_line(
        {"follow_n": 2, "state": "counted",
         "follow": [("600100", 10.0), ("600101", 9.9)]}, _sb),
        "auction_sector_follow_line(宽度全段)")
    _assert_clean(AL.auction_sector_follow_line(
        {"follow_n": 0, "follow": [], "state": "counted"},
        {"poolN": 61, "nearN": None, "strongN": None, "amtRank": None}),
        "auction_sector_follow_line(0只+部分宽度段)")
    _assert_clean(AL.auction_sector_follow_line(
        {"follow_n": 1, "state": "counted", "follow": [("600100", 10.0)]},
        {"poolN": 1, "nearN": None, "strongN": None, "amtRank": 1}),
        "auction_sector_follow_line(单板宽度)")
    _wide = AL.auction_sector_follow_line(
        {"follow_n": 2, "state": "counted",
         "follow": [("600100", 10.0), ("600101", 9.9)]}, _sb)
    assert "板内试盘 61 只、板内涨停价开盘 0 只、" \
           "峰值额不低于 2000 万 8 只、本股竞价成交额板内第 3" in _wide
    # 宽度载荷缺席/形状不合法 → 行与原版一致（宽度段不出，各段缺席不占位）
    assert AL.auction_sector_follow_line(
        {"follow_n": 0, "follow": [], "state": "counted"}, None) == \
        "板块竞价跟风：同板块撮合涨幅不低于限制一半 0 只。"
    assert AL.auction_sector_follow_line(
        {"follow_n": 0, "follow": [], "state": "counted"}, "bad") == \
        "板块竞价跟风：同板块撮合涨幅不低于限制一半 0 只。"
    absorb = AL.auction_absorb_line(
        {"jj_amount": 2e6, "last_amount": 1e7, "circulated_value": 5e8,
         "end_time": "09:25:00"})
    follow = AL.auction_sector_follow_line({"follow_n": 0, "follow": [],
                                            "state": "counted"})
    narr = AL.build_auction_leader_narrative(
        date="2026-12-18", prev_date="2026-12-17", leader_name="中重科技",
        leader_code="603135", board="机器人", push_line=None,
        bid_line="竞价（09:25 匹配价）：中重科技 竞价涨幅 +4.78%",
        absorb_line=absorb, sector_follow_line=follow,
        structure="昨日（2026-12-17）结构：连板 2 板，昨日封板",
        evidence_block="题材证据块：测试")
    _assert_clean(narr, "build_auction_leader_narrative(承接+跟风)")
    lines = narr.split("\n")
    i_bid = lines.index("竞价（09:25 匹配价）：中重科技 竞价涨幅 +4.78%")
    i_absorb = lines.index(absorb)
    i_follow = lines.index(follow)
    i_struct = lines.index("昨日（2026-12-17）结构：连板 2 板，昨日封板")
    assert i_bid < i_absorb < i_follow < i_struct


def test_hygiene_board_belong_push_concept_suffix():
    """2026-11-13 裁决：板块归属=韭研板块名 + 推送概念事实并列（非开发注释）。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL
    narr = AL.build_auction_leader_narrative(
        date="2026-11-13", prev_date="2026-11-12",
        leader_name="日出东方", leader_code="603366", board="寒潮",
        push_line=None, bid_line=None, structure=None, ladder_line=None,
        base_rate=None, sector_judgment=None, theme_heat_line=None,
        push_board="光伏", evidence_block="【题材证据】\n测试")
    _assert_clean(narr, "board_belong_push_suffix")
    assert "板块归属：寒潮（竞价推送概念：光伏）" in narr


def test_hygiene_auction_no_unverifiable_noise():
    """2026-11-13 用户裁决：竞价链叙事与题面禁「不可考」——缺位字段/整行缺席，不留噪声。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL
    import json as _json
    # 叙事全参缺位（structure/bid_line/board 全 None）→ 无一行占位噪声
    narr = AL.build_auction_leader_narrative(
        date="2026-11-13", prev_date=None,
        leader_name="中重科技", leader_code="603135", board=None,
        push_line=None, bid_line=None, structure=None, ladder_line=None,
        base_rate=None, sector_judgment=None, theme_heat_line=None,
        push_board=None, evidence_block="题材证据块：测试")
    assert "不可考" not in narr
    assert "板块归属" not in narr, "板块缺席 = 整行缺席"
    assert "昨日（" not in narr, "无 T−1 = 市场行缺席"
    # 结构行缺 prev_date / 缺字段 → 缺位段不出现
    assert AL.auction_structure_line({"sealedPrev": False}, prev_date=None) is None
    ln = AL.auction_structure_line({"sealedPrev": False}, prev_date="2026-11-12")
    assert "连板" not in ln and "不可考" not in ln
    # 竞价行缺字段 → 缺位字段不出现
    bid = [{"label": "中重科技", "item": {"bidding_pct": 3.05}}]
    bl = AL.auction_bid_line(bid)
    assert "不可考" not in bl and "竞价涨幅 +3.05%" in bl
    # 题面措辞同步：竞价三新题无「不可考」（theme_continuation 为 v17 复用共享对象，
    # 题面属题材链裁决范围，本轮不动，保持 is 同一对象身份）
    for qk in ("auction_leader_seal_today", "leader_catalyst_hardness",
               "auction_process_shape", "leader_carry_base"):
        assert "不可考" not in _json.dumps(AL.QUESTIONS_AUCTION_LEADER[qk], ensure_ascii=False)
    # 2026-11-13f review G1/G4：竞价专项禁词集（全局 FORBIDDEN 属 theme 链裁决不动）：
    # 「不可算」（theme 共享梯队行占位段经消费点过滤，见 test_auction_leader_label），
    # 补源/来源注类新词（只在 corpusState/代码注释，禁渗叙事）。
    # G3（记录裁决）：基础率锚行「窗 {start}~{end}」是锚样本人群日期=数据事实，
    # 与 v17 base_rate_line 同款先例，不入禁词；若未来加严需用户显式裁决。
    auction_forbidden = ("不可算", "补源", "腾讯", "tencent_auction", "榜外补")
    narr2 = AL.build_auction_leader_narrative(
        date="2026-11-13", prev_date="2026-11-12",
        leader_name="中重科技", leader_code="603135", board="机器人",
        push_board="机器人",
        push_line="竞价看龙头推送：09:15 中重科技 +3.00%",
        bid_line="竞价：中重科技 竞价涨幅 +3.05% 竞价成交额 0.10亿",
        structure="昨日（2026-11-12）结构：连板 2 板，昨日封板",
        ladder_line="昨日（2026-11-12）板块梯队形态：首板 3 家 / 2板 1 家",
        base_rate="竞价封板基础率：历史竞价龙头当日封板率 50.0%（2 样本，窗 2026-11-06~2026-11-12）",
        sector_judgment=None, theme_heat_line=None,
        evidence_block="题材证据块：测试")
    for w in auction_forbidden:
        assert w not in narr2, f"竞价叙事含禁词 {w}"
    assert "板块归属：机器人" in narr2


def test_hygiene_review_20261113f_fixes():
    """2026-11-13f review 修复回归：evidence 空名不掏占位、负额渲染量级一致。"""
    from backend.analysis.hotlist import theme_event_digest as TD
    from backend.analysis.hotlist import theme_leader_ammo as TA

    class _EmptyDb:
        def __getitem__(self, name):
            class _C:
                def find(self, *a, **k):
                    return []
                def find_one(self, *a, **k):
                    return None
            return _C()

    blk = TD.build_theme_evidence_block(_EmptyDb(), board_name="", date="2026-11-13",
                                        leader_code="603135", sealed_codes=None)
    assert "产业树未映射" not in blk["text"], "空名段 = 整段缺席（finding-4）"
    # 负额渲染（finding-3）：负亿/负万与正额同口径判门
    assert TA._fmt_amount_yuan(-2.5e8) == "-2.50亿"
    assert TA._fmt_amount_yuan(-5e5) == "-50.0万"
    assert TA._fmt_amount_yuan(2.5e8) == "2.50亿"


def test_hygiene_auction_leader_vA4_anchor_structure():
    """vA4 锚构成/板结构入选措辞接入 §1.2-8 黑名单回归（龙序行已退役删除）。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL
    _assert_clean(AL.auction_base_rate_line(
        {"n": 40, "rate": 32.5, "nPush": 25, "nTrial": 15,
         "start": "2026-11-13", "end": "2026-11-20"}), "auction_base_rate_line(构成)")
    bs = AL.auction_board_structure_line(
        [{"streak": 2, "sealedPrev": True}], prev_date="2026-11-12")
    _assert_clean(bs, "auction_board_structure_line(入选)")
    assert "入选 1 只" in bs


def test_auction_question_texts_no_calibration_leak():
    """vA3 §2 纪律（2026-11-14 裁决）：题面禁嵌历史基数率/校准措辞——题面随每次投喂
    重复注入，嵌率烧 token 且形成锚定偏差；校准梯度只进预登记文档与评估层。
    档位定义百分比（45%-65%/<25% 等）不在禁列；vA10 起五档刻度 35%/15% 同属
    档位定义（封板档位键 = 结构锚档 bandKey），同不入禁列。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL3
    banned_words = ("基率", "回测", "校准", "抽样", "分桶")
    banned_stats = ("70%", "73%", "41%", "36%", "18%", "74%", "72%", "34%",
                    "19%", "22%", "13%", "12%", "23%", "61%", "78%", "44%",
                    "14%", "4%",
                    # 60 日复校新数（base-rate-60d-evaluation §2/§3，同入禁列；
                    # "5%" 与档位定义 "95%" 子串碰撞不单列，由其余禁数覆盖）
                    "76%", "43%", "16%", "75%", "48%", "34%", "11%", "77%")
    for key, q in AL3.QUESTIONS_AUCTION_LEADER.items():
        txt = q["instructions"] + "".join(q["criteria"].values())
        for w in banned_words:
            assert w not in txt, f"{key} 题面含校准措辞 {w!r}"
        for s in banned_stats:
            assert s not in txt, f"{key} 题面嵌基数率 {s!r}"


# ── 2026-11-14 盘前催化增量 B/C 新叙事节（早报/快讯）黑名单回归 ──
# 预登记 §B3/§C3 合同：新叙事行必须过本黑名单；缺席=整行零字。

def _morning_ok_doc():
    return {"_id": "2026-11-14", "kind": "jiuyan_morning_report", "date": "2026-11-14",
            "state": "ok", "title": "早报",
            "content": "1、热点事件\n1）物理AI：英伟达GTC大会11月14日在柏林举行。",
            "paragraphs": ["1、热点事件",
                           "1）物理AI：英伟达GTC大会11月14日在柏林举行。"],
            "fetchedAt": "2026-11-14T08:31:00", "quality": {"tokenSource": "cache+minted"}}


def _flash_docs():
    return [{"_id": "2026-11-13:2001", "kind": "ths_flash", "id": "2001", "seq": "3001",
             "title": "物理AI产业链获大额订单", "digest": "物理AI产业链获大额订单",
             "ctimeEpoch": 1763023800, "ctimeDate": "2026-11-13", "ctimeHHMM": "21:30",
             "source": "", "stocks": [], "tags": ["AI"], "firstSeenDate": "2026-11-14"}]


def test_hygiene_evidence_block_morning_flash_rendered():
    """早报节/快讯节命中渲染：逐行过黑名单；匹配口径只进结构化字段。"""
    db = _FakeDb()
    db.cols["jiuyan_morning_report"] = _FakeCol([_morning_ok_doc()])
    db.cols["ths_flash"] = _FakeCol(_flash_docs())
    out = D.build_theme_evidence_block(db, board_name="物理AI", date="2026-11-14",
                                       include_morning=True, include_flash=True)
    assert "早盘催化（韭研早报 2026-11-14）：" in out["text"]
    assert "隔夜快讯（同花顺7×24）：" in out["text"]
    for line in out["text"].splitlines():
        _assert_clean(line, "evidence_block(早报+快讯渲染)")
    # 口径留痕只在结构化字段，不进叙事
    assert out["morningHits"][0]["matchHow"] and out["flashHits"][0]["matchHow"]
    assert "matchHow" not in out["text"] and "弱匹配" not in out["text"]


def test_hygiene_evidence_block_article_rendered():
    """栏目文章节（盘前机会早知道）命中渲染：逐行过黑名单；匹配口径只进结构化字段。"""
    epoch = int(__import__("datetime").datetime(2026, 11, 13, 20, 30,
        tzinfo=__import__("datetime").timezone(__import__("datetime").timedelta(hours=8))
    ).timestamp())
    doc = {"_id": "2026-11-13:43228", "kind": "kpl_article", "msgId": "43228",
           "title": "全国性新经济产业盛会隆重开幕",
           "contentText": "【物理AI】产业盛会开幕，算力需求攀升。相关个股：中科曙光。",
           "createTime": epoch, "ctimeDate": "2026-11-13", "ctimeHHMM": "20:30",
           "columnId": "11", "columnName": "盘前机会早知道"}
    db = _FakeDb()
    db.cols["kpl_article"] = _FakeCol([doc])
    out = D.build_theme_evidence_block(db, board_name="物理AI", date="2026-11-14",
                                       include_article=True)
    assert "盘前机会早知道（开盘啦）：" in out["text"]
    for line in out["text"].splitlines():
        _assert_clean(line, "evidence_block(栏目文章渲染)")
    assert out["articleHits"][0]["matchHow"] and "matchHow" not in out["text"]


def test_hygiene_evidence_block_morning_flash_absent_zero_lines():
    """语料无档/未命中：整行零字（无空头节头、无占位）。"""
    db = _FakeDb()
    out = D.build_theme_evidence_block(db, board_name="物理AI", date="2026-11-14",
                                       include_morning=True, include_flash=True)
    assert "早盘催化" not in out["text"] and "隔夜快讯" not in out["text"]
    assert out["morningState"] == "missing" and out["flashState"] == "missing"
    out2 = D.build_theme_evidence_block(db, board_name="物理AI", date="2026-11-14",
                                        include_article=True)
    assert "盘前机会早知道" not in out2["text"] and out2["articleState"] == "missing"
    for line in out["text"].splitlines() + out2["text"].splitlines():
        _assert_clean(line, "evidence_block(缺席)")


# ── 2026-11-15 监管风险行（预登记 theme-leader-regulatory-risk）黑名单回归 ──

def test_hygiene_regulatory_risk_line():
    """监管风险行：五组事实渲染过黑名单；缺数据整行缺席（§1.2-8）。"""
    hit = {
        "monitor_current": {"stock_id": "605255", "stock_name": "天普股份",
                            "start_date": "2026-11-13", "end_date": "2026-11-26"},
        "monitor_history": {"stock_id": "605255", "stock_name": "天普股份",
                            "start_date": "2026-10-01", "end_date": "2026-10-14"},
        "recent": [{"stock_id": "605255", "stock_name": "天普股份",
                    "abnormal_date": "2026-11-16", "suspended_flag": True,
                    "resume_date": "2026-11-19", "monitor_flag": True,
                    "triggered_flag": False, "period": None},
                   {"stock_id": "605255", "stock_name": "天普股份",
                    "abnormal_date": "2026-11-11", "suspended_flag": False,
                    "resume_date": None, "monitor_flag": False,
                    "triggered_flag": True, "period": "30日200%"}],
        "today": {"stock_id": "600327", "stock_name": "大东方", "trigger_pct": 7.8,
                  "space_pct": 17.83, "period": "10日100%", "streak_tag": "昨5连板"},
        "tomorrow": {"stock_id": "301578", "stock_name": "辰奕智能", "trigger_pct": 17.9,
                     "space_pct": 17.9, "period": "10日100%", "streak_tag": None},
    }
    line = A.regulatory_risk_line([{"label": "主板龙一", "hit": hit}])
    _assert_clean(line, "regulatory_risk_line(五组渲染)")
    assert "重点监控(2026-11-13~2026-11-26)" in line
    assert "停牌 预计复牌2026-11-19" in line
    assert "今日涨停即触发严重异动" in line and "明日涨停即触发严重异动" in line
    assert "昨5连板" in line and "历史重点监控" in line
    # 缺位字段不补 0：trigger_pct 缺失 → 该段不带触发涨幅
    hit2 = {"today": {"stock_id": "600327", "stock_name": "大东方",
                      "trigger_pct": None, "space_pct": None, "period": None}}
    l2 = A.regulatory_risk_line([{"label": "x", "hit": hit2}])
    _assert_clean(l2, "regulatory_risk_line(缺位)")
    assert "触发涨幅" not in l2 and "0%" not in l2
    # 整行缺席纪律
    _assert_absent(A.regulatory_risk_line([]), "regulatory_risk_line(空entries)")
    _assert_absent(A.regulatory_risk_line([{"label": "x", "hit": {}}]),
                   "regulatory_risk_line(空hit)")
    _assert_absent(A.regulatory_risk_line([{"label": "x", "hit": None}]),
                   "regulatory_risk_line(None hit)")


def test_hygiene_auction_multi_source_lines():
    """多源选股叙事行：入选来源/盘前机会行纯数据事实过黑名单；缺数据整行缺席。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL
    from backend.operations.auction_selection_sources import selection_source_line
    ln_src = selection_source_line(["manual_pick", "auction_push", "preopen_opportunity"])
    _assert_clean(ln_src, "selection_source_line")
    assert "入选来源：手动、直播、机会" == ln_src
    # 空源 → 整行缺席（不留占位）
    _assert_absent(selection_source_line(None), "source_line(无源)")
    _assert_absent(selection_source_line([]), "source_line(空源)")
    opp = AL.auction_opportunity_line(
        {"title": "盘前催化", "ctimeHHMM": "08:31", "note": "测试说明"},
        board_hint="算力")
    _assert_clean(opp, "auction_opportunity_line")
    assert "盘前机会早知道：《盘前催化》（08:31）【算力】" in opp
    # 原文段标签写明出处：文章里该股锚点后的原文，不得用易被读作操作说明的泛称
    assert "原文要点：测试说明" in opp and "说明：" not in opp
    # 分段缺席：无标题/时点 → 只出题材与原文要点段
    ln_opp2 = AL.auction_opportunity_line({"title": None, "ctimeHHMM": "",
                                           "note": "只有要点"}, board_hint=None)
    _assert_clean(ln_opp2, "auction_opportunity_line(分段缺席)")
    assert ln_opp2 == "原文要点：只有要点"   # 头部三段全缺 → 不出裸头
    _assert_absent(AL.auction_opportunity_line(None), "opportunity(无载荷)")
    _assert_absent(AL.auction_opportunity_line({"title": "", "ctimeHHMM": "",
                                                "note": ""}), "opportunity(全缺)")
    # 锚行：合并桶无构成段；分桶锚带来源徽章（人群构成数据事实）
    ln3 = AL.auction_base_rate_line({"n": 10, "rate": 40.0,
                                     "start": "2026-11-13", "end": "2026-11-14"})
    _assert_clean(ln3, "auction_base_rate_line")
    assert "10 样本" in ln3
    ln4 = AL.auction_base_rate_line({"n": 3, "rate": 33.3,
                                     "start": "2026-11-13", "end": "2026-11-14"},
                                    bucket_badge="手动")
    _assert_clean(ln4, "auction_base_rate_line(分桶)")
    assert "竞价封板基础率（手动入选）" in ln4 and "3 样本" in ln4


def test_hygiene_auction_bidding_series_line():
    """§1.2-8：竞价过程事实行过中心黑名单；缺帧整段缺席。"""
    from backend.analysis.hotlist.auction_leader_ammo import bidding_series_line
    facts = {"first": {"ts": 1765275305, "bidding_pct": 2.1},
             "max": {"ts": 1765275760, "zt_buy_amount": 3.0e8},
             "last": {"ts": 1765275910, "bidding_pct": 4.2}}
    line = bidding_series_line(facts)
    assert line, "正常 facts 应产出事实行"
    _assert_clean(line, "bidding_series_line(facts)")
    assert bidding_series_line(None) is None
    assert bidding_series_line({"first": {"ts": 1, "bidding_pct": None}}) is None


def test_hygiene_auction_bid_line_state_gate_20261119():
    """竞价三字段投影层叙事卫生（2026-11-19 用户裁决）：掉池股缺位净额整段
    缺席（src/口径不进叙事）；留池真 0 照出；黑名单不变。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL
    dropped = [{"label": "华胜天成", "item": {
        "bidding_pct": 9.99, "bidding_amount": 124381050.0,
        "bidding_turnover": 0.6132, "bidding_net": None,
        "zt_buy_amount": 124802850.0, "trio_state": "dropped_pre_match",
        "bidding_amount_src": "mbl_col10_preexit", "bidding_net_state": "missing"}}]
    ln = AL.auction_bid_line(dropped)
    _assert_clean(ln, "auction_bid_line(掉池缺位)")
    assert "竞价净额" not in ln
    assert "mbl_col10" not in ln and "派生" not in ln and "掉池" not in ln, \
        "src/口径/状态注只进结构化与 tooltip，不进叙事（红线 8）"
    true0 = [{"label": "天目药业", "item": {
        "bidding_pct": 10.03, "bidding_amount": 0.0, "bidding_turnover": 0.0,
        "bidding_net": 0.0, "zt_buy_amount": 5e6, "trio_state": "in_pool_matched"}}]
    _assert_clean(AL.auction_bid_line(true0), "auction_bid_line(留池真0)")
    assert "竞价净额 0.0万" in AL.auction_bid_line(true0)


def test_hygiene_auction_theme_library_line():
    """vA8 题材库归属行：黑名单/版本号缺席；空输入整行缺席；余量计数披露。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL
    assert AL.auction_theme_library_line(["稀土永磁"], "稀土永磁") == "题材库归属：稀土永磁"
    line = AL.auction_theme_library_line(["稀土永磁", "出口管制概念"], "稀土永磁")
    assert line == "题材库归属：稀土永磁；另属：出口管制概念"
    _assert_clean(line, "auction_theme_library_line")
    many = [f"题材{i}" for i in range(9)]
    line9 = AL.auction_theme_library_line(many, "题材0")
    assert "等 8 个题材" in line9
    _assert_clean(line9, "auction_theme_library_line(余量)")
    _assert_absent(AL.auction_theme_library_line(None), "auction_theme_library_line(None)")
    _assert_absent(AL.auction_theme_library_line([]), "auction_theme_library_line([])")
    _assert_absent(AL.auction_theme_library_line(["", "  "]), "auction_theme_library_line(空白名)")


def test_hygiene_auction_tomorrow_topic_line():
    """第4源「明天炒什么」叙事行（2026-12-03 预登记）：head 栏目名覆写复用
    机会行纯数据事实渲染；分段缺席规则同机会行；口径桥「明天炒什么题材」轨。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL
    ln = AL.auction_opportunity_line(
        {"title": "明天炒什么·事件", "ctimeHHMM": "20:31", "note": "回购要点",
         "tName": "机器人", "eventId": "2591"},
        board_hint="机器人", head="明天炒什么：")
    _assert_clean(ln, "auction_topic_line")
    assert ln == "明天炒什么：《明天炒什么·事件》（20:31）【机器人】；原文要点：回购要点"
    # 分段缺席：无标题/时点 → 只出题材与原文要点段（与机会行同规则）
    ln2 = AL.auction_opportunity_line({"note": "只有要点"}, board_hint=None,
                                      head="明天炒什么：")
    _assert_clean(ln2, "auction_topic_line(分段缺席)")
    assert ln2 == "原文要点：只有要点"
    _assert_absent(AL.auction_opportunity_line(None, head="明天炒什么："),
                   "topic(无载荷)")
    # 板块归属口径桥：明天炒什么题材轨（与归属板名异名才出）
    n1 = AL.build_auction_leader_narrative(
        date="2026-12-03", prev_date="2026-12-02", leader_name="甲股",
        leader_code="600001", board="机器人", push_board=None, trial_board=None,
        opportunity_board=None, topic_board="回购", industry_name=None,
        source_line=None, opportunity_line=None, topic_line=ln,
        push_line=None, bid_line=None, trial_line=None,
        bidding_series_line=None, peer_line=None, limit_line=None,
        structure=None, evidence_block="题材证据块：测试")
    assert "明天炒什么题材：回购" in n1
    assert "明天炒什么：《明天炒什么·事件》（20:31）" in n1
    # 同名不占位：topic_board == board → 桥轨缺席
    n2 = AL.build_auction_leader_narrative(
        date="2026-12-03", prev_date="2026-12-02", leader_name="甲股",
        leader_code="600001", board="机器人", push_board=None, trial_board=None,
        opportunity_board=None, topic_board="机器人", industry_name=None,
        source_line=None, opportunity_line=None, topic_line=None,
        push_line=None, bid_line=None, trial_line=None,
        bidding_series_line=None, peer_line=None, limit_line=None,
        structure=None, evidence_block="题材证据块：测试")
    assert "明天炒什么题材" not in n2


def test_hygiene_auction_struct_anchor_line():
    """结构锚档行（程序直算五级锚档）过黑名单；缺席整行零字（状态只在
    structFacts 结构化字段）。"""
    from backend.analysis.hotlist import auction_leader_ammo as AL
    l3 = AL.auction_struct_anchor_line(AL.struct_anchor(
        code="600120", matched_pct=4.0, matched_src="mbl_terminal",
        first_pct=4.5, sealed_prev=True,
        structure_line="昨日（2026-12-03）结构：昨日封板",
        gene_line="涨停基因：涨停5次", popularity_rank_line="热度排名：28/5575"))
    _assert_clean(l3, "auction_struct_anchor_line(L3)")
    assert l3.startswith("结构锚档：L3 低；"), "低位 L1–L3 同属低档且不带括注"
    l4 = AL.auction_struct_anchor_line(AL.struct_anchor(
        code="600120", matched_pct=9.0, first_pct=12.5,
        matched_src="tencent_open"))
    _assert_clean(l4, "auction_struct_anchor_line(L4)")
    l5 = AL.auction_struct_anchor_line(AL.struct_anchor(
        code="600120", matched_pct=9.9, first_pct=9.95, matched_src="mbl_terminal",
        trial_row={"start_time": "09:15:00", "end_time": "09:25:00",
                   "jj_amount": 1e6, "last_amount": 1e7, "amt0920": 2e6,
                   "circulated_value": 5e8}))
    _assert_clean(l5, "auction_struct_anchor_line(封单不稳)")
    assert l5.startswith("结构锚档：L4 高（涨停价开盘、承接厚、封单不稳）；")
    # 档位缺席（撮合涨幅缺席/限制不可得）→ 整行缺席
    _assert_absent(AL.auction_struct_anchor_line(None),
                   "auction_struct_anchor_line(缺席)")
    _assert_absent(AL.auction_struct_anchor_line(
        AL.struct_anchor(code="600120", matched_pct=None)),
        "auction_struct_anchor_line(撮合缺席)")
    _assert_absent(AL.auction_struct_anchor_line(
        AL.struct_anchor(code="", matched_pct=4.0)),
        "auction_struct_anchor_line(限制不可得)")
