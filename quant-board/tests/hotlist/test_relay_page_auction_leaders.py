# -*- coding: utf-8 -*-
"""relay_page【竞价龙头】子视图静态守卫（vA1；无浏览器零网络零 jev）。

需求（预登记 auction-leader-vA1 §6）：竞价龙头为连板指数子视图 rv-auction（不是独立页），
与 rv-themes 同构：共用页头 KPI 与时间范围控件、60s 静默轮询、叙事抽屉、重跑按钮、
推送缺席/竞价缺徽章；行源 = labels ∪ 推送 roster（labelMissing 不进表）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

@pytest.fixture(scope="module")
def html(relay_html: str, relay_js: str) -> str:
    return relay_html + "\n" + relay_js


def _fn(html: str, name: str) -> str:
    start = html.index("function " + name + "(")
    i = html.index("{", start)
    depth = 0
    while i < len(html):
        if html[i] == "{":
            depth += 1
        elif html[i] == "}":
            depth -= 1
            if depth == 0:
                return html[start:i + 1]
        i += 1
    raise AssertionError(f"function {name} unbalanced")


def test_subview_section_and_tab(html):
    assert '<div class="rv" id="rv-auction">' in html
    assert "['auction', '竞价龙头', '⚡']" in html
    for el in ("alBoardRow", "alFilterBar", "alTable"):
        assert f'id="{el}"' in html
    # 2026-11-13 用户裁决：报错/缺档信息不打页内横幅，收底部状态栏
    assert 'id="alBanner"' not in html and 'id="tlBanner"' not in html
    # （多行格式化容忍：调用参数换行后子串匹配按去空白比对）
    al_banner = re.sub(r"\s+", "", _fn(html, "alRenderBanner"))
    assert "leaderStatusNotice('[竞价龙头]'" in al_banner
    helper = _fn(html, "leaderStatusNotice")
    assert "sbLog(level, msg)" in helper and "no_data" in helper
    assert "lf-warn" not in helper, "状态栏路由不得回渲染页内黄条"


def test_fetch_wired_to_top_date_and_loadall(html):
    """2026-12-02 用户裁决：行源按顶部日期单日取（与板块节点同模式）。
    顶部日期切换走 change→loadAll 统一链；区间控件不再驱动本表。"""
    assert html.count("alFetch();") >= 1          # loadAll（顶部日期 change 链触发）
    body = _fn(html, "alFetch")
    assert "/api/hotlist-jev/auction-leaders" in body
    assert "selectedDate()" in body               # 顶部日期控件
    assert "date=" in body                        # 单日参数透传（date=空走全量）
    assert "_alSeq" in body                       # seq 守卫防过期响应


def test_labelmissing_rows_not_in_table(html):
    body = _fn(html, "alRows")
    assert "labelMissing" in body


def test_detail_card_and_rerun(html):
    detail = _fn(html, "alDetailHtml")
    assert "lg-card" in detail and "alRerun" in detail
    rerun = _fn(html, "alRerun")
    assert "/api/hotlist-jev/auction-leaders/rerun" in rerun
    assert "STATE.rerunBusy" in rerun             # 全局防并发烧 token
    narr = _fn(html, "alLoadNarrative")
    assert "with_narrative=1" in narr


def test_absence_badges_fail_visible(html):
    """2026-11-30 用户裁决：板块格徽章整排拆除——推送缺席/竞价缺行内徽章不再渲染
    （状态仍随 corpusState/auctionPushState 投影与明细卡原始 JSON 可审计）；
    结局 null=待结算不伪装未封（结局列保留）。守卫防徽章回潮。"""
    row = _fn(html, "alRowHtml")
    assert "推送缺席" not in row and "竞价缺" not in row
    assert "待结算" in row


def test_board_cell_badges_removed_20261130(html):
    """2026-11-30 用户裁决：板块格只留板块名——竞价强度/未打标/盘初确认三徽章
    整链拆除（选股来源/打标态/盘初观测仍由读口投影与明细卡 JSON 供审计）。"""
    row = _fn(html, "alRowHtml")
    assert "竞价强度" not in row and "trialBad" not in row
    assert "未打标" not in row and "unlabelBad" not in row
    assert "盘初" not in row and "ocBad" not in row and "openCheck" not in row


def test_morning_badge_removed_20261115(html):
    """2026-11-15 用户裁决：早报行内缺席徽章移除（视觉噪声）；morningState 仍留
    corpusState（明细卡原始 JSON）与叙事节，fail-visible 不丢。守卫防徽章回潮。"""
    row = _fn(html, "alRowHtml")
    assert "morningBad" not in row and '">早报' not in row


def test_flash_badge_removed_20261115(html):
    """2026-11-15 用户裁决：快讯行内缺席徽章移除；flashState 仍留 corpusState/叙事。"""
    row = _fn(html, "alRowHtml")
    assert "flashBad" not in row and '">快讯' not in row


def test_choice_cn_and_midpoints(html):
    assert "AL_CHOICE_CN" in html and "AL_MIDPOINTS" in html
    m = re.search(r"const AL_MIDPOINTS = \{([^}]+)\}", html)
    assert m, "AL_MIDPOINTS 常量必须在场"
    import importlib.util
    import json
    spec = importlib.util.spec_from_file_location(
        "al_eval", Path(__file__).resolve().parents[2] / "scripts" / "auction_leader_pilot_eval.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    front = json.loads("{" + re.sub(r"([A-Za-z_][A-Za-z0-9_]*):", r'"\1":', m.group(1)) + "}")
    assert front == mod.MIDPOINTS, "前端中值与后端 Brier 中值逐键全等（防漂移）"
    assert "AL_MIDPOINTS" in _fn(html, "alProb")


def test_status_bar_routing_and_nits(html):
    """2026-11-13 裁决 + review nits：报错收状态栏 / 页码重置 / 门中文 / 重跑预算披露。"""
    # 2026-12-02 页码重置在各自清除筛选（alClear 对象字面量 page: 1）
    assert "page: 1" in _fn(html, "alClear")
    # vA8：证据门标签抽到 alGateLabel（历史档显示层映射板块归属缺失），alDetailHtml 调它
    assert "alGateLabel(r)" in _fn(html, "alDetailHtml")
    assert "TL_GATE_CN" in _fn(html, "alGateLabel")
    # 2026-11-30 裁决：重跑=1 次 jev 调用（ok 板块档不再连带重判），披露冻结语义
    assert "1 次 jev 调用" in _fn(html, "alRerun"), "confirm 须披露冻结语义与预算"
    assert "2 次 jev 调用" not in _fn(html, "alRerun")


def test_dragon_source_removed_vA4(html):
    """vA4（2026-11-15 用户裁决）：韭研龙序第二源退役——韭研龙徽章/龙序/领涨列移除
    （推送缺席徽章后续亦随 2026-11-30 板块格徽章整排拆除）。守卫防回潮。"""
    body = _fn(html, "alRowHtml")
    assert "jiuyan_dragon_t1" not in body and "韭研龙" not in body
    assert "dragonBad" not in body and "r.dragonRoles" not in body
    assert "alLeadRole" not in body and "leadCell" not in body
    assert "srcs" not in body and "推送缺席" not in body


def test_auction_column_count_vA4(html):
    """vA4 删领涨列 + vA7 删身位列 + 2026-11-30 增连板/来源两列后竞价表 15 列：
    colspan 同步 15（防列数漂移）。"""
    head = _fn(html, "alRenderRows")
    assert "th('领涨'" not in head
    assert 'colspan="15"' in head and 'colspan="14"' not in head
    row = _fn(html, "alRowHtml")
    assert 'colspan="15"' in row and 'colspan="14"' not in row


def test_source_column_and_filter_multisource(html):
    """多源选股（2026-11-30 用户裁决）：「来源」列=selectionSources 徽章
    （首位=主来源）；「来源」筛选；手动名单待打标行（status=pending）入表并显
    待打标徽章；AL_SOURCE_CN 与读口注册表徽章同文案。"""
    head = _fn(html, "alRenderRows")
    assert "<th>来源</th>" in head
    bar = _fn(html, "alRenderBar")
    assert "alSel('来源', 'source'" in bar
    row = _fn(html, "alRowHtml")
    assert "alSourceBadges" in row and "待打标" in row
    assert "manual_pick: '手动'" in html and "auction_push: '直播'" in html
    assert "preopen_opportunity: '机会'" in html
    assert "auction_trial_strength: '试盘强度'" in html
    assert "f.source" in _fn(html, "alMatches")
    assert "source: ''" in _fn(html, "alClear")
    rows_fn = _fn(html, "alRows")
    assert "r.status === 'pending'" in rows_fn, "手动待打标行必须入表"
    # 初始态与视图切换守卫（core.js alUi / atSetView 冻结列与提交条显隐）
    assert "hard: '', source: ''" in html, "alUi 初始结构含 source 键"
    assert "frzPin($('atStockTable'), [0, 1, 2])" in _fn(html, "atSetView")
    sv = _fn(html, "atSetView")
    assert "$('atBottomBar')" in sv, "底部条绑定在册"
    assert ("bottomBar.style.display = trial ? 'flex' : 'none'" in sv), \
        "切实时视图须隐藏底部条"
    bb = html.index('id="atBottomBar"')
    assert bb < html.index('id="atPickBar"') < html.index('</div>', bb), \
        "提交条内嵌底部条，随视图切换整条显隐"
    assert "auction-leaders/picks" in _fn(html, "atLoad"), "勾选态回读名单读口"


def test_trial_pick_column_and_submit(html):
    """试盘个股表手动选股（多源选股第 1 源）：行首勾选列 + 「已选 N 只 · 加入
    竞价龙头打标链」按钮 + 来源芯片列；冻结列 0-2（选/代码/名称）。"""
    fn = _fn(html, "atRender")
    assert "atTogglePick" in fn and "atPicksSubmit" in fn
    assert "加入竞价龙头打标链" in fn
    assert "(AT.sourceChips || {})[r.code6]" in fn, "来源芯片列（直播/手动/机会）"
    assert "frzPin($('atStockTable'), [0, 1, 2])" in fn, "冻结列=选+代码+名称"
    assert "auction-leaders/pick" in _fn(html, "atPicksSubmit")
    assert "auction-leaders/unpick" in _fn(html, "atPicksSubmit"), "取消勾选须走 unpick 差集"


def test_lb_open_pct_columns_aligned_20261130(html):
    """2026-11-30 用户裁决三件：①连板列进场（lbState，KPL 竞价通道连板状态）；
    ②实时涨幅改名开盘涨幅；③竞价涨幅/开盘涨幅与竞价试盘页同字段同值
    （竞价涨幅=pct0915 序列首帧、开盘涨幅=pct0925 撮合终值；旧档无试盘行
    回落落库 09:15 推送值/09:25 竞价通道值，语义同列不串位）。"""
    head = _fn(html, "alRenderRows")
    assert "th('连板', 'lb')" in head
    assert "th('开盘涨幅', 'open')" in head
    assert "实时涨幅" not in head
    row = _fn(html, "alRowHtml")
    assert "r.pct0915 != null ? r.pct0915 : r.realtimePct" in row, "竞价涨幅=pct0915（旧档回落推送值）"
    assert "r.pct0925 != null ? r.pct0925 : r.auctionPct" in row, "开盘涨幅=pct0925（旧档回落竞价通道值）"
    assert "r.lbState || '-'" in row, "连板格读 lbState，缺位显 -"
    assert "09:15 竞价（与竞价试盘页同字段" in row and "09:25 撮合" in row, "两列 title 业务语义"
    sort = _fn(html, "alSorted")
    assert "lb: (r) => r.lbState || ''" in sort
    assert "rpct" not in sort, "旧 rpct 排序键退役"
    assert "r.pct0915 != null ? r.pct0915" in sort and "r.pct0925 != null ? r.pct0925" in sort, "排序键与显示值同源"
    assert "key === 'lb'" in _fn(html, "alSortBy"), "连板字符串列默认升序"


def test_auction_seat_column_removed_vA7(html):
    """vA7 A1 身位题退役（2026-11-28 用户裁决前端同步）：竞价龙头页身位列/
    身位筛选/seat 映射全拆除，历史档字段仅由读口透传（防回潮守卫）。"""
    body = _fn(html, "alRowHtml")
    assert "seatCell" not in body and "auctionSeatDurability" not in body
    head = _fn(html, "alRenderRows")
    assert "身位" not in head
    bar = _fn(html, "alRenderBar")
    assert "身位" not in bar and "'seat'" not in bar
    assert "f.seat" not in _fn(html, "alMatches")
    assert "auctionSeatDurability" not in _fn(html, "alMatches")
    assert "seat:" not in _fn(html, "alClear")
    assert "AL_SEAT_CN" not in html and "AL_SEAT_BADGE" not in html


def test_event_cell_single_source_with_theme(html):
    """2026-11-14 复刻：事件格 = evidenceCellHtml 单源，题材/竞价两页共用同一实现
    （防两处徽章口径漂移）；两页行渲染都必须经它出事件列。"""
    assert html.count("function evidenceCellHtml(") == 1, "事件格必须单一定义（单源）"
    assert "evidenceCellHtml(r, r.tradingDate)" in _fn(html, "tlRowHtml"), "题材龙头行必须经共用事件格（监管徽章=当日档，2026-11-15）"
    assert "evidenceCellHtml(r, (r.corpusState || {}).prevDate)" in _fn(html, "alRowHtml"), "竞价龙头行必须经共用事件格（监管徽章=T−1 收盘档，不跨日归因）"
    ev = _fn(html, "evidenceCellHtml")
    assert "r.evidenceEventTitles" in ev and "r.evidenceNewsTitles" in ev and "r.evidenceKwordTags" in ev, "事件/新闻/题材三徽章同源消费"


def test_trial_strength_source_badge_20261115(html):
    """第三源徽章已随 2026-11-30 用户裁决拆除（板块格只留板块名；原披露语义：
    撮合涨幅/全局强度升序名次——仍随 trialStrength 投影与明细卡 JSON 可审计）。
    守卫防徽章回潮。"""
    body = _fn(html, "alRowHtml")
    assert "trialBad" not in body and "竞价强度" not in body


def test_at_live_is_today_backfill_not_history(html):
    """评审 P1 回潮守卫：程序回填（当日值）不得隐藏实时区；仅显式选历史日才隐藏。"""
    body = _fn(html, "atLiveIsToday")
    assert "if (sel) return false" not in body, "vA4 前旧门控（回填即隐藏）禁止回潮"
    assert "sel === kplTodayKey()" in body, "门控必须是「选中日 == 今日」比较（日期归口全局）"


def test_series_section_wired_into_detail(html):
    """竞价过程事实节：读口消费方接线（2026-11-17 起序列产出后生效）。"""
    detail = _fn(html, "alDetailHtml")
    assert "alSeriesSectionHtml(r)" in detail, "明细卡必须挂竞价过程节"
    body = _fn(html, "alSeriesSectionHtml")
    assert "alSeriesEnsure" in _fn(html, "alToggle"), "展开行时必须惰性拉取序列档"
    assert "auction-bidding-series" in _fn(html, "alSeriesEnsure")
    # 缺席必须如实展示（fail-visible，不补 0/不隐藏）
    assert "序列档缺席" in body and "doc.reason" in body
    assert "无该股 tick" in body
    # 观测值非判据口径留在 title 提示，不进行文
    assert "均为观测时点值" in body   # a435f0e1 wording 同步（§22 同轮）


def test_series_cache_no_refetch(html):
    body = _fn(html, "alSeriesEnsure")
    assert "if (cur && !cur.loading) return" in body, "结果态按日缓存，防重复外呼"


def test_trial_two_pct_columns_20261118(html):
    """竞价涨幅(0915)/开盘涨幅(0925) 两列拆分守卫——映射/表头/排序键/业务语义 tooltip。
    2026-11-19 用户裁决：逐行源子标签删除（画蛇添足致字段溢出）；tooltip 改业务语义。"""
    fn = _fn(html, "atRender")
    assert "aucPctN: atNum(r.pct0915)" in fn
    assert "openPctN: atNum(r.pct0925)" in fn and "openPrN: atNum(r.p0925)" in fn
    assert "lbThSort('竞价涨幅', 'aucPctN'" in fn
    assert "lbThSort('开盘涨幅', 'openPctN'" in fn
    # 三级终值链 + 窗内过程口径分源 tooltip（atOpenTip）；过程口径（tencent_live/
    # series_last）带 * 标记上屏可辨
    assert "title=\"${atOpenTip(r)}\"" in fn
    assert "r.openSrc === 'tencent_live' || r.openSrc === 'series_last' ? '*'" in fn
    assert "当前源=序列末帧竞价涨幅" in html and "当前源=腾讯窗内实时快照" in html
    assert "无撮合数据时按当日开盘价推算" not in fn, "旧推算语义已退役"
    # 11-23 需求后默认峰值额降序（a435f0e1/5e1e8e46 wording 同步，§22 同轮）
    assert "stockSort: {key: 'maxN', dir: -1}" in html, "默认排序键=峰值额降序"
    assert "openSrc: r.open0925Src" in fn
    assert "open0925TdxN" not in fn, "TDX 应急退役（2026-11-20 单主链裁决）"
    # 子标签已删（用户裁决）：单元格只留值，不再渲染源标签
    assert "kpl-sub>首帧" not in fn and "KPL_BID_TRIO_SRC[r.jjTurnoverSrc]" not in fn


def test_trial_board_mean_label_0925(html):
    """左板均值列标签「开盘涨幅均值」（09:25 口径），与右表 09:15 竞价涨幅区分；
    tooltip 业务语义（2026-11-19 用户裁决：去开发术语）。"""
    fn = _fn(html, "atRender")
    assert "lbThSort('开盘涨幅均值', 'pct'" in fn
    assert "竞价涨幅均值" not in fn
    assert "开盘涨幅均值＝板块成员 09:25 开盘涨幅的平均" in fn


def test_trial_null_last_sort(html):
    """review m3：AT 数值排序 null 恒末尾不随方向翻转（新列高缺位率升序不浮顶）。"""
    fn = _fn(html, "atRender")
    assert "(a[skey] ?? null)" in fn and "(b[skey] ?? null)" in fn
    assert "if (va == null) return 1;" in fn and "if (vb == null) return -1;" in fn
    assert "-Infinity" not in fn


def test_trial_state_coverage_in_stats(html):
    """页头小字退役（2026-12-02 裁决）；覆盖缺口 fail-visible 转入 sbLog warn（不上屏）。"""
    assert "AT.trialState = (r && r.trialState) || null;" in html
    fn = _fn(html, "atRender")
    assert "'atStats'" not in fn, "页头小字写入应退役"
    # 覆盖缺口仍可观测（sbLog warn，不上屏）
    assert "cov.push(`撮合终值 腾讯补 ${AT.trialState.open0925SupN}/缺 ${AT.trialState.open0925MissingN}`)" in fn
    assert "sbLog('warn', '[竞价试盘] ' + cov.join('；'))" in fn


def test_bk_name_src_disclosure_20261119(html):
    """bk_name 来源逐股披露，业务语义（同日榜单/前日榜单/竞价推送；2026-11-19 去源编码）。"""
    # a435f0e1 tooltip 业务语义化后 wording 同步（§22 同轮 drift 修复）
    assert "名称来源：" in html
    assert "r.bkNameSrc === 'mbl_same'" in html
    assert "同日榜单" in html and "前日榜单" in html and "竞价推送" in html


def test_trial_jj_tooltip_business_semantics_20261119(html):
    """jj 换手/成交额 + start/end tooltip 业务语义（2026-11-19 用户裁决：去开发术语
    pid8/Type=7/投影状态机/源编码；保留观测值/估算/掉池前非最终/缺失不补零口径提示）；
    逐行源子标签删除（致字段溢出）。"""
    fn = _fn(html, "atRender")
    # a435f0e1 tooltip 业务语义化后 wording 同步（§22 同轮 drift 修复）
    assert "竞价成交额＝09:25 撮合成交金额；掉池股为掉池前最后观测值" in fn
    assert "竞价成交额＝试盘结束时点的撮合成交金额" in fn
    assert "竞价换手＝09:25 撮合成交量占流通股本比例" in fn
    assert "按成交额÷流通市值估算" in fn
    assert "kfmtAmt(r.jjAmtN) : '--'" in fn   # 缺失显 -- 不补零
    assert "试盘开始＝首次观测到试盘单的时间" in fn
    assert "试盘结束＝最后观测到试盘单的时间" in fn
    # 开发术语退出试盘表 tooltip（源编码映射 KPL_BID_TRIO_SRC 仍供他处 kplBidTrioTip 用）
    assert "投影状态机" not in fn and "mbl_terminal" not in fn
    assert "mbl_postmatch" not in fn and "derived_cap" not in fn
    assert "09:25 冻结 bidding_turnover（MBL→bid）优先" not in html
    assert "09:25 冻结 bidding_amount（MBL→bid）优先" not in html


def test_trial_caliber_disclosure_20261120(html):
    """分层出榜口径披露退役（2026-11-26 用户裁决：删除多余提示）——筛选栏闸门 chip
    （alCaliberChip / 过程口径·终值未到 N 只缺席）整链移除，守卫钉住不回潮。"""
    assert "function alCaliberChip()" not in html, "口径 chip 已退役"
    assert "过程口径·终值未到 " not in html, "口径 chip 文案已退役"
    assert "alCaliberChip" not in html


def test_tencent_open_supplement_disclosure_20261120(html):
    """腾讯补源（2026-11-20 用户裁决）：SRC 映射 + 页头补源计数 + 口径披露同轮更新。"""
    # a435f0e1 后 SRC 映射 wording=腾讯开盘价补充；页头计数=腾讯补 N
    assert "tencent_open:'腾讯开盘价补充'" in html and "腾讯补 " in html
    assert "open0925SupN" in html


def test_board_source_chip_and_gate_label_wiring(html):
    """题材库兜底股板名带 KPL 徽章（兜底未解析股灰徽章区分）；证据门标签历史档
    显示层映射（industry_tree_unmapped + 无板块 → 板块归属缺失）。"""
    assert "r.boardSource === 'kpl_theme'" in html
    assert "pickedBy === 'kpl_theme_fallback'" in html
    assert "b-gray" in html
    assert "boardSource" in _fn(html, "alRowHtml")
    fn = _fn(html, "alGateLabel")
    assert "industry_tree_unmapped" in fn and "板块归属缺失" in fn
    assert "board_unresolved: '板块归属缺失'" in html


def test_tomorrow_topic_badge_and_excluded_rows(html, relay_page_source):
    """第4源「明天炒什么」（2026-12-03 预登记）：徽章「明」（b-teal）；
    MBL 门禁被剔行（status=excluded）入表并显「未入池」徽章；试盘页芯片配色
    查表含「明」。"""
    assert "tomorrow_topic: '明'" in html
    assert "tomorrow_topic: 'b-teal'" in html
    rows_fn = _fn(html, "alRows")
    assert "r.status === 'excluded'" in rows_fn, "门禁被剔行必须入表（fail-visible）"
    row = _fn(html, "alRowHtml")
    assert "未入池" in row and "MBL 竞价池" in row, "被剔行来源列显未入池徽章+业务语义 title"
    assert ".b-teal{background:#ccfbf1;color:#0f766e}" in relay_page_source, \
        "b-teal 徽章色类在样式表定义"
    trial = _fn(html, "atRender")
    assert "'明': 'b-teal'" in trial, "试盘页来源芯片配色查表含明天源"
