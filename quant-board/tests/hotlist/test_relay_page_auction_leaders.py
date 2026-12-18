# -*- coding: utf-8 -*-
"""relay_page【竞价龙头】子视图静态守卫（vA1；无浏览器零网络零 jev）。

需求（预登记 auction-leader-vA1 §6）：竞价龙头为连板指数子视图 rv-auction（不是独立页），
与 rv-themes 同构：共用页头 KPI 与时间范围控件、60s 静默轮询、叙事抽屉、重跑按钮、
推送缺席/竞价缺徽章；行源 = labels ∪ 推送 roster（labelMissing 不进表）。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from tests.hotlist._relay_source import _RELAY as RELAY_DIR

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
    for el in ("alBoardRow", "alFilterBar", "alTable", "alPagerHost"):
        assert f'id="{el}"' in html
    assert '<div class="al-pager-float" id="alPagerHost"></div>' in html, "分页浮层容器固定右下角（rv-auction 内随视图显隐）"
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
    """档位代表概率单一事实源锁（按题集代际取表）：现行表三档键值逐一等于后端
    STRUCT_ANCHOR_LEVELS 同档历史当日封板率；上一代表逐一等于
    STRUCT_ANCHOR_LEVELS_VA10；更早代际四档中值保持既有刻度；alProb 加权按行代际取表。"""
    import json

    from backend.analysis.hotlist.auction_leader_ammo import (
        STRUCT_ANCHOR_LEVELS, STRUCT_ANCHOR_LEVELS_VA10)
    assert "AL_CHOICE_CN" in html and "AL_MIDPOINTS" in html

    def _table(name):
        m = re.search(r"const " + name + r" = \{([^}]+)\}", html)
        assert m, f"{name} 常量必须在场（单行 const 形式）"
        return json.loads("{" + re.sub(r"([A-Za-z_][A-Za-z0-9_]*):", r'"\1":', m.group(1)) + "}")

    front = _table("AL_MIDPOINTS")
    for level, meta in STRUCT_ANCHOR_LEVELS.items():
        band = meta["bandKey"]
        assert band in front, f"AL_MIDPOINTS 缺档键 {band}"
        assert front[band] == meta["rate"], \
            f"AL_MIDPOINTS[{band}] 必须等于 STRUCT_ANCHOR_LEVELS[{level}]['rate']（单一事实源）"
    assert set(front) == {meta["bandKey"] for meta in STRUCT_ANCHOR_LEVELS.values()}
    v10 = _table("AL_MIDPOINTS_VA10")
    for level, meta in STRUCT_ANCHOR_LEVELS_VA10.items():
        assert v10[meta["bandKey"]] == meta["rate"], "上一代表与后端冻结五档表逐一相等"
    assert v10["vhigh_ge65"] != front["vhigh_ge65"], "同名档键跨代际费率不同，禁共用一张表"
    old4 = _table("AL_MIDPOINTS_LEGACY4")
    assert old4 == {"high_ge65": 0.75, "mid_45_65": 0.55, "low_25_45": 0.35,
                    "verylow_lt25": 0.125}
    assert "alMidpointsOf(row)" in _fn(html, "alProb")
    mid = _fn(html, "alMidpointsOf")
    assert "row.questionSetVersion === AL_QS_VA10" in mid
    assert "AL_MIDPOINTS_VA10, ...AL_MIDPOINTS_LEGACY4" in mid
    assert "AL_MIDPOINTS, ...AL_MIDPOINTS_LEGACY4" in mid
    assert "low_lt15: '低'" in html and "low_lt15: '<15%'" in html
    # 档位筛选=复选下拉（AL_CHOICE_DD_KEYS 生成，不散落拼接）；旧档四键
    # 已退出候选项（行内徽章/概率加权仍消费 AL_CHOICE_CN/RANGE/MIDPOINTS）
    assert "AL_CHOICE_DD_KEYS.concat(['--'])" in html, "候选须经 AL_CHOICE_DD_KEYS 生成"
    labels = re.findall(r"AL_CHOICE_CN\['([a-z0-9_]+)'\] \+ ' ' \+ AL_CHOICE_RANGE", html)
    assert not labels, "档位选项须经 AL_CHOICE_DD_KEYS 生成，不得散落拼接"
    assert "（旧档）" not in html and "AL_LEGACY_CHOICE_KEYS" not in html, "旧档候选/后缀已删"
    dd = re.search(r"const AL_CHOICE_DD_KEYS = \[([^\]]*)\]", html)
    assert dd, "AL_CHOICE_DD_KEYS 常量必须在场"
    for k in ("high_ge65", "mid_45_65", "low_25_45", "verylow_lt25",
              "mid_15_35", "low_8_15", "vlow_lt8"):
        assert f"'{k}'" not in dd.group(1), f"旧档键 {k} 不在候选项"
    assert "'low_lt15'" in dd.group(1), "现行低档键在候选项"


def test_choice_filter_multiselect_dd(html):
    """档位筛选改复选（复刻试盘页 atDD 交互，表驱动 alDD* 组件）：不勾=全部并集；
    -- 档披露无档位行；choice 为数组（alMatches/alClear/core 初始）；外部点击收起；
    弹层打开态 bar 不整体重建（防轮询吞弹层）。"""
    bar = _fn(html, "alRenderBar")
    assert "AL_DD[key].box" in bar, "档位复选下拉占位在册（表驱动拼接）"
    assert "alPagerHost" not in bar, "分页不在筛选条内（已移至右下角浮层）"
    assert "alSel(" not in bar, "单选 select 全部退役（含档位）"
    assert "STATE.alUi[key + 'DDOpen']) return" in bar, "任一弹层打开态不重建 bar"
    assert "alDDMount(key)" in bar, "渲染后逐下拉挂载"
    dd = _fn(html, "alDDHtml")
    assert "AL_CHOICE_DD_KEYS.concat(['--'])" in html, "候选=现行五档+证据不足+无档位档"
    assert "cfg.cnt()" in dd and "cnt[o.k] || 0" in dd, "候选项带计数"
    assert "已选 " in dd and "全部" in dd, "按钮态=已选 N/全部"
    matches = _fn(html, "alMatches")
    assert "alPickOn(f.choice)" in matches, "choice 数组并集语义"
    assert "k === '--' ? !ck : k === ck" in matches, "-- 档=无档位行"
    clear_fn = _fn(html, "alClear")
    assert "Object.keys(AL_DD)" in clear_fn and "u[key] = []" in clear_fn, "alClear 泛化数组化（choice/evid 全覆盖）"
    assert "board: [], boardDDOpen: false, source: [], sourceDDOpen: false" in html, "core 初始结构数组化（8 键复选）"
    assert "alDDOutsideBound" in html, "外部点击收起防重复绑定"
    assert "alDDPick" in dd and "alRenderRows()" in _fn(html, "alDDPick"), "勾选即过滤"
    assert "alRenderBoards()" in _fn(html, "alDDPick"), "板块分布计数随过滤联动"


def test_event_column_filter_multiselect_dd(html):
    """事件列筛选复选下拉（与事件列 evidenceCellHtml 展示分支同源）：候选=
    事件/新闻/题材/无证据/证据缺料五态；键集=三证据在场性 + 归属/缺料分支；
    并集语义；监管徽章为异步档不纳入筛选。"""
    keys = _fn(html, "alEvidKeys")
    assert ("evidenceEventTitles" in keys and "evidenceNewsTitles" in keys
            and "evidenceKwordTags" in keys), "事件键与事件列徽章同源（三证据字段）"
    assert "r.evidenceIndustry || r.evidenceBoardResolved" in keys, "已归属无证据=无证据档"
    assert "evidenceMissingReason" in keys, "未归属带缺料原因=证据缺料档"
    assert ("const AL_EVID_CN = { evt: '有事件', news: '有新闻', tag: '有题材', "
            "none: '无证据', missing: '证据缺料' }") in html, "五态候选在册"
    assert "box: 'alEvidDD'" in html and "label: '事件'" in html, "事件复选下拉表驱动注册"
    assert "cnt: alEvidCnt" in html and "for (const k of alEvidKeys(r)) cnt[k]" in html, "事件候选计数按键集展开"
    matches = _fn(html, "alMatches")
    assert "alPickOn(f.evid)" in matches and "alEvidKeys(row).includes(k)" in matches, "evid 并集语义"
    assert "alEvidKeys(row)" in matches, "筛选与展示同键集"
    clear_fn = _fn(html, "alClear")
    assert "Object.keys(AL_DD)" in clear_fn and "u[key + 'DDOpen'] = false" in clear_fn, "alClear 泛化含 evid"
    assert "evid: [], evidDDOpen: false" in html, "core 初始 evid 结构在册"


def test_filter_bar_all_multiselect_dd(html):
    """筛选条 9 维全部复选下拉（板块/来源/档位/事件/形态/续板基础/催化/结局/
    开盘涨幅）：
    AL_DD 表驱动注册；alMatches 各键并集语义（不勾=全部）；alClear/core 初始
    数组化；板块分布 chip 点击=复选 toggle（可多板块同高亮）；alSel/alSet 单选
    实现退役。"""
    expect = [
        ('board', 'alBoardDD', '板块'),
        ('source', 'alSourceDD', '来源'),
        ('choice', 'alChoiceDD', '档位'),
        ('evid', 'alEvidDD', '事件'),
        ('shape', 'alShapeDD', '形态'),
        ('carry', 'alCarryDD', '续板基础'),
        ('hard', 'alHardDD', '催化'),
        ('outcome', 'alOutcomeDD', '结局'),
        ('openVs', 'alOpenVsDD', '开盘涨幅'),
        ('absorb', 'alAbsorbDD', '承接'),
        ('follow', 'alFollowDD', '跟风'),
    ]
    for key, box, label in expect:
        assert f"{key}: {{\n    box: '{box}'," in html, f"{label}下拉在 AL_DD 注册"
        assert f"label: '{label}'" in html, f"{label}按钮标签在册"
    matches = _fn(html, "alMatches")
    for key in ("board", "source", "shape", "carry", "hard", "outcome"):
        assert f"alPickOn(f.{key})" in matches, f"{key} 复选并集语义"
    assert "alPickOn(f.choice)" in matches and "alPickOn(f.evid)" in matches
    assert "alPickOn(f.openVs)" in matches
    assert "alPickOn(f.absorb)" in matches and "alAbsorbKey(row)" in matches
    assert "alPickOn(f.follow)" in matches and "alFollowKey(row)" in matches
    core_src = open(RELAY_DIR.joinpath("static", "js", "core.js"), encoding="utf-8").read()
    assert "absorb: [], absorbDDOpen: false, follow: [], followDDOpen: false" in core_src
    clear_fn = _fn(html, "alClear")
    assert "Object.keys(AL_DD)" in clear_fn and "u[key] = []" in clear_fn, "alClear 泛化数组化"
    assert "alSel(" not in html and "alSet(" not in html, "单选实现（alSel/alSet）退役"
    boards_fn = _fn(html, "alRenderBoards")
    assert "{ board: [] }" in boards_fn, "板块分布池不受板块筛选影响"
    assert "(f.board || []).includes(kv[0])" in boards_fn, "chip 高亮=复选成员判定"


def test_search_pinyin_initials(html):
    """搜索框拼音首字母：名称/代码/首字母走 kplStockHit 统一出口（单一源
    /api/stocks/initials，映射缺席退回名称/代码，不伪装命中）；板块保持包含
    匹配（不接首字母——单一源为名称映射，前端不自算第二拼音源）；首字母映射
    就绪后重绘竞价龙头行。"""
    matches = _fn(html, "alMatches")
    assert "kplStockHit(row.name, row.code, q)" in matches, "首字母统一出口在册"
    assert "String(row.board || '').toLowerCase().includes(q)" in matches, "板块包含匹配保留"
    core_src = open(RELAY_DIR.joinpath("static", "js", "core.js"), encoding="utf-8").read()
    assert "function kplStockHit" in core_src, "统一出口定义于 core"
    assert "relayView === 'auction'" in _fn(core_src, "stkIniRepaint"), "首字母映射就绪后重绘竞价龙头行"
    assert "名称（拼音首字母）" in _fn(html, "alRenderBar"), "搜索框占位披露首字母能力（限名称）"
    assert "kplStockHit(row.name, row.code, q) && !String(row.board || '').toLowerCase().includes(q)" in matches, "板块不接首字母（仅包含匹配）"


def test_open_vs_pct_filter_multiselect_dd(html):
    """开盘涨幅下拉三态（<竞价涨幅/=竞价涨幅/>竞价涨幅）：键与两列显示同源
    （竞价=pct0915→realtimePct、开盘=pct0925→auctionPct 回退）；相等=两位小数
    显示口径同值；任一侧缺值不归任何档（勾选任意档均排除缺值行）；复选并集。"""
    key_fn = _fn(html, "alOpenVsKey")
    assert "r.pct0925 != null ? r.pct0925 : r.auctionPct" in key_fn, "开盘取值与开盘列同源"
    assert "r.pct0915 != null ? r.pct0915 : r.realtimePct" in key_fn, "竞价取值与竞价列同源"
    assert "toFixed(2) === a.toFixed(2)" in key_fn, "相等=两位小数显示口径"
    assert "'eq' : o > a ? 'gt' : 'lt'" in key_fn, "三态划分"
    assert ("const AL_OPEN_VS_CN = { lt: '<竞价涨幅', eq: '=竞价涨幅', "
            "gt: '>竞价涨幅' }") in html, "三态候选在册"
    assert "if (k) cnt[k] = (cnt[k] || 0) + 1" in _fn(html, "alOpenVsCnt"), "缺值不计入候选计数"
    matches = _fn(html, "alMatches")
    assert "alPickOn(f.openVs) && !f.openVs.includes(alOpenVsKey(row))" in matches, "缺值键不在候选即排除"
    assert "openVs: [], openVsDDOpen: false" in html, "core 初始 openVs 结构在册"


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


def test_auction_column_count(html):
    """竞价表 16 列：colspan 同步 16，旧列数不残留（防列数漂移）；题材深度/
    延续性两列已退场。"""
    head = _fn(html, "alRenderRows")
    assert "th('领涨'" not in head
    assert 'colspan="16"' in head
    assert 'colspan="19"' not in head and 'colspan="18"' not in head and 'colspan="17"' not in head
    assert "题材深度" not in head and "延续性" not in head, "题材深度/延续性两列已退场"
    row = _fn(html, "alRowHtml")
    assert 'colspan="16"' in row
    assert 'colspan="19"' not in row and 'colspan="18"' not in row and 'colspan="17"' not in row
    assert "depthCell" not in row and "contCell" not in row


def test_max_amount_column_replicates_trial(html):
    """峰值额列：参照竞价试盘页峰值额（同源字段同格式）——承接列退场；
    排序键与显示值同源（maxAmount，试盘页 max_amount 同源）、缺值 null 后置；
    tooltip 首句与试盘页峰值额逐字同文；默认排序=峰值额降序。"""
    head = _fn(html, "alRenderRows")
    assert "th('峰值额', 'max')" in head
    assert "th('承接" not in head, "承接列退场（防回潮）"
    body = _fn(html, "alRowHtml")
    assert "atNum(r.maxAmount)" in body, "峰值额格读 maxAmount（试盘页同源字段）"
    assert "alMaxAmtTxt(maxV)" in body, "峰值额格经同一格式化出口"
    assert "alAccept" not in html, "承接计算链退役（承接读数由读口透传，页面不自算）"
    tip = "峰值额＝竞价期间委买金额的最高观测值（元）。"
    assert tip in body and tip in _fn(html, "atRender"), "tooltip 首句与试盘页峰值额同文"
    assert "无数据显 -" in body, "缺值显示口径披露"
    sort = _fn(html, "alSorted")
    assert "max: (r) => atNum(r.maxAmount)" in sort, "排序键与显示值同源"
    assert "st.key === 'max'" in sort, "峰值额缺值排序 null 后置"
    core_src = open(RELAY_DIR.joinpath("static", "js", "core.js"), encoding="utf-8").read()
    assert "alSort: { key: 'max', dir: -1 }" in core_src, "默认排序=峰值额降序"


def test_shape_and_carry_columns_filters_and_seal_audit(html):
    """vA9：形态/续板基础两列 + 两筛选（两题判答此前零消费面）；档位×形态方向
    不一致标记（sealShapeMismatch，只披露不覆盖）；偏离依据不回潮。"""
    head = _fn(html, "alRenderRows")
    assert "<th>形态</th>" in head and "<th>续板基础</th>" in head
    bar = _fn(html, "alRenderBar")
    assert "box: 'alShapeDD'" in html and "box: 'alCarryDD'" in html, "形态/续板基础复选下拉注册"
    row = _fn(html, "alRowHtml")
    assert "AL_SHAPE_CN[r.auctionProcessShape]" in row
    assert "AL_CARRY_CN[r.leaderCarryBase]" in row
    assert "alChoiceAudit(r)" in row
    assert "sealShapeMismatch" in _fn(html, "alChoiceAudit"), \
        "历史档档位×形态方向审计保留在档位审计函数内"
    assert "shapeCell" in row and "carryCell" in row
    assert "auction_process_shape: r.auctionProcessShapeConfidence" in html
    assert "leader_carry_base: r.leaderCarryBaseConfidence" in html
    assert "f.shape" in _fn(html, "alMatches") and "f.carry" in _fn(html, "alMatches")
    assert "Object.keys(AL_DD)" in _fn(html, "alClear"), "alClear 泛化含 shape/carry"
    assert "sealDeviationBasis" not in row and "sealDeviation" not in bar


def test_seal_bands_and_shapes_cn_kept_with_legacy(html):
    """封板档位五档键与历史四档键并存；过程形态四格键与历史三格键并存；
    结构锚档五级中文名表在场。"""
    for band, cn in (
        ("vhigh_ge65", "极高"), ("high_35_65", "高"), ("mid_15_35", "中"),
        ("low_8_15", "低"), ("vlow_lt8", "极低"), ("low_lt15", "低"),
    ):
        assert f"{band}: '{cn}'" in html, f"档键 {band} 中文名必须在场"
    for band, cn in (
        ("high_ge65", "高"), ("mid_45_65", "中"), ("low_25_45", "低"), ("verylow_lt25", "极低"),
    ):
        assert f"{band}: '{cn}'" in html, f"历史四档键 {band} 必须保留"
    for shape, cn in (
        ("steady_strong", "稳强"), ("high_fade", "高位回落"),
        ("low_flat", "低位平稳"), ("low_fade", "低位回落"),
    ):
        assert f"{shape}: '{cn}'" in html, f"四格新键 {shape} 中文名必须在场"
    for shape in ("spike_fade: '冲高回落'", "weak_open: '弱开'", "oneword_seal: '一字封板'"):
        assert shape in html, f"历史形态键 {shape} 必须保留"
    for rng in ("≥65%", "35-65%", "15-35%", "8-15%", "<8%", "<15%"):
        assert rng in html, f"档位区间文案 {rng} 必须在场"


def test_anchor_gap_columns_filters_absent(html):
    """锚档/偏移两列与其两下拉筛选不在页面显示：表头/行格/筛选/匹配/重置/
    初始状态全链无 anchor/gap 痕迹（后端字段与档位 ⚠ 审计保留）。"""
    assert "<th>锚档</th>" not in html and "<th>偏移</th>" not in html
    assert "alSel('锚档'" not in html and "alSel('偏移'" not in html
    assert "f.anchor" not in html and "f.gap" not in html
    assert "anchor: ''" not in html and "gap: ''" not in html
    assert "alAnchorCell" not in html and "alGapTxt" not in html
    assert "AL_ANCHOR_CN" not in html
    head = _fn(html, "alRenderRows")
    assert "<th>形态</th>" in head and "<th>续板基础</th>" in head
    assert "alSel('形态'" not in html and "alSel('续板基础'" not in html, "形态/续板基础已入复选下拉"


def test_anchor_audit_rules_and_row_badges(html):
    """档位⚠三因（禁令/偏移两档/移档证据不足，只披露不覆盖档位）；形态⚠
    （规则形态不一致）；行内「已重建」「撮合档缺席」徽章。"""
    audit = _fn(html, "alChoiceAudit")
    assert "structAnchorLevel != null" in audit or "r.structAnchorLevel != null" in audit
    # 是否带锚只看落库锚档，不写死题集代际；代际字符串只在常量定义处出现
    assert "questionSetVersion === 'vA" not in audit
    assert "r.questionSetVersion === AL_QS_VA10" in audit
    literals = re.findall(r"'vA\d+'", html)
    assert literals.count("'vA10'") == 1 and literals.count("'vA11'") == 1,         "版本字面量只允许出现在常量定义处"
    assert "const AL_CURRENT_QS = 'vA11'" in html and "const AL_QS_VA10 = 'vA10'" in html
    assert "sealShapeMismatch === true" in audit, "历史代仍按档位×形态方向审计"
    assert "sealAnchorProhibition === true" in audit
    assert "触犯禁令：锚档 L1/L2 不得判高/极高，锚档 L5 不得判极低/低" in audit
    assert "触犯禁令：锚档 L1–L3 不得判极高，锚档 L5 不得判低" in audit
    assert "相对锚档偏移两档及以上" in audit
    assert "sealMoveSupported === false" in audit
    assert "移档清单证据不足：上调须 2 条（涨停委买额≥1亿、板内排位前1/4）" in audit
    assert "下调须 2 条（涨停委买额<0.1亿、板内排位后1/4、昨日未封板）" in audit
    row = _fn(html, "alRowHtml")
    assert "r.shapeRuleMismatch === true" in row
    assert "撮合位×首帧→撮合是否回落≥3个百分点" in row
    assert "已重建" in row and "rebuiltAt" in row and "rebuildReason" in row
    assert "撮合档缺席" in row and "matchedReady === false" in row
    # 结构锚档四轴轴标触发条件仍在档位格渲染函数（一字轴标，alGlyph 单一出口）
    risk = re.sub(r"\s+", "", _fn(html, "alRiskBadges"))
    for cond in (
        "r.absorbThin===true",
        "r.sectorFollowState==='counted'&&r.sectorFollowN===0",
        "r.sectorFollowState==='no_board'",
        "r.breakRiskLevel==='high'",
        "r.breakRiskLevel==='mid'",
    ):
        assert cond in risk, cond
    assert "alGlyph(" in risk


def test_anchor_row_cells_absent(html):
    """行渲染无锚档/偏移格：在池轴措辞只存在于后端叙事行，页面不渲染锚档单元；
    档位 ⚠ 审计（alChoiceAudit）保留，仍消费 sealAnchorGap 等审计字段。"""
    row = _fn(html, "alRowHtml")
    assert "alAnchorCell" not in row and "alGapTxt" not in row
    assert "alChoiceAudit(r)" in row


def test_source_column_and_filter_multisource(html):
    """多源选股（2026-11-30 用户裁决）：「来源」列=selectionSources 徽章
    （首位=主来源）；「来源」筛选；手动名单待打标行（status=pending）入表并显
    待打标徽章；展示文案精简（播/机），读口注册表徽章保持原文案（叙事语料
    「入选来源」行不变）。"""
    head = _fn(html, "alRenderRows")
    assert ">来源</th>" in head   # 表头带图例 tooltip（五源图例，与试盘页同文）
    bar = _fn(html, "alRenderBar")
    assert "box: 'alSourceDD'" in html, "来源复选下拉注册"
    row = _fn(html, "alRowHtml")
    assert "alSourceBadges" in row and "待打标" in row
    assert "manual_pick: '手动'" in html and "auction_push: '播'" in html
    assert "preopen_opportunity: '机'" in html
    assert "auction_push: '直播'" not in html and "preopen_opportunity: '机会'" not in html
    assert "auction_trial_strength: '试盘强度'" in html
    assert "f.source" in _fn(html, "alMatches")
    assert "Object.keys(AL_DD)" in _fn(html, "alClear"), "alClear 泛化含 source"
    rows_fn = _fn(html, "alRows")
    assert "r.status === 'pending'" in rows_fn, "手动待打标行必须入表"
    # 初始态与视图切换守卫（core.js alUi / atSetView 冻结列与提交条显隐）
    assert "source: [], sourceDDOpen: false" in html, "alUi 初始结构含 source 键（复选数组化）"
    assert "frzPin($('atStockTable'), [0, 1, 2])" in _fn(html, "atSetView")
    sv = _fn(html, "atSetView")
    assert "$('atPickBar')" in sv, "提交条绑定在册"
    assert ("pickBar.style.display = trial ? 'inline-flex' : 'none'" in sv), \
        "切实时视图须隐藏提交条"
    assert "$('atPagerFloat')" in sv, "浮动翻页窗绑定在册"
    assert ("pagerFloat.style.display = trial ? '' : 'none'" in sv), \
        "切实时视图须隐藏浮动翻页窗"
    assert 'id="atPickBar"' in html and 'id="atPagerFloat"' in html, \
        "头部提交条与浮动翻页窗在册"
    assert "auction-leaders/picks" in _fn(html, "atLoad"), "勾选态回读名单读口"


def test_source_badge_short_labels(html):
    """来源徽章文案精简（直播→播、机会→机）：仅展示层映射（试盘页
    AT_SRC_CN 芯片/筛选标签 + 龙头页 AL_SOURCE_CN），筛选值/后端芯片保持
    注册表徽章原文案，叙事语料措辞不变。"""
    assert "const AT_SRC_CN = { '直播': '播', '机会': '机' }" in html
    assert "esc(AT_SRC_CN[b] || b)" in _fn(html, "atRender"), "试盘页芯片展示精简"
    assert "AT_SRC_CN[v] || v" in _fn(html, "atRenderSrcFilter"), "来源筛选标签精简"
    assert "播＝09:15 竞价看龙头直播推送" in html and "机＝盘前机会早知道文章" in html, "tooltip 用精简标签保语义"
    # 筛选值保持原文案（注册表徽章）：排序/过滤逻辑不随展示文案漂移
    assert "['直播', '手动', '机会', '--']" in _fn(html, "atRenderSrcFilter")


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


def test_pct_columns_color_by_sign(html, tmp_path):
    """竞价涨幅/开盘涨幅两格涨红跌绿：色类与显示文本取同一值（单一取值出口），经
    试盘页同两列的同一 kcls；Node 实跑 alPctTxt+kcls：正值红、负值绿、0 与缺位无色。"""
    row = _fn(html, "alRowHtml")
    assert "const pctV = r.pct0915 != null ? r.pct0915 : r.realtimePct" in row, "竞价涨幅取值单一出口"
    assert "const openV = r.pct0925 != null ? r.pct0925 : r.auctionPct" in row, "开盘涨幅取值单一出口"
    assert "alPctTxt(pctV)" in row and "kcls(pctV)" in row, "竞价涨幅显示与色类同值"
    assert "alPctTxt(openV)" in row and "kcls(openV)" in row, "开盘涨幅显示与色类同值"
    trial = _fn(html, "atRender")
    assert "kcls(r.aucPctN)" in trial and "kcls(r.openPctN)" in trial, "试盘页同两列同一色类出口"
    if shutil.which("node") is None:
        pytest.skip("node 不可用")
    src = "\n".join([
        _fn(html, "alPctTxt"), _fn(html, "kcls"),
        "const cell = (v) => [alPctTxt(v), kcls(v)];",
        "const got = [10.17, -1.82, 0, 0.004, -0.004, null, undefined].map(cell);",
        "console.log(JSON.stringify(got));",
    ])
    script = tmp_path / "al_pct_color_probe.js"
    script.write_text(src, encoding="utf-8")
    cp = subprocess.run(["node", str(script)], capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=30)
    assert cp.returncode == 0, f"node 执行失败：{cp.stderr}"
    got = json.loads(cp.stdout.strip())
    assert got[0] == ["+10.17%", "kpl-up"], "涨红"
    assert got[1] == ["-1.82%", "kpl-down"], "跌绿"
    assert got[2] == ["0.00%", ""], "平盘无色"
    assert got[3] == ["+0.00%", "kpl-up"] and got[4] == ["-0.00%", "kpl-down"], "色类按原值正负"
    assert got[5] == ["-", ""] and got[6] == ["-", ""], "缺位显 - 无色"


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
    被剔股不进表（2026-12-04 裁决，不打标不进列表）；试盘页芯片配色查表含「明」。"""
    assert "tomorrow_topic: '明'" in html
    assert "tomorrow_topic: 'b-teal'" in html
    rows_fn = _fn(html, "alRows")
    assert "r.status === 'excluded'" not in rows_fn, "被剔股不进表（不打标不进列表）"
    row = _fn(html, "alRowHtml")
    assert "未入池" not in row, "被剔股徽章已随列表裁决移除"
    assert ".b-teal{background:#ccfbf1;color:#0f766e}" in relay_page_source, \
        "b-teal 徽章色类在样式表定义"
    trial = _fn(html, "atRender")
    assert "'明': 'b-teal'" in trial, "试盘页来源芯片配色查表含明天源"


def test_first_board_badge(html, relay_page_source):
    """第5源「涨停首板」（徽章「首」）：龙头页徽章/配色查表入册；试盘页芯片配色
    查表含「首」；色类 b-orange 在样式表定义（专属色，不与本页档位红/绿语义串扰）；
    来源列 tooltip 标注语义。筛选选项随行 selectionSources 动态生成，无需登记。"""
    assert "zt_first_board: '首'" in html
    assert "zt_first_board: 'b-orange'" in html
    assert "'首': 'b-orange'" in _fn(html, "atRender"), "试盘页来源芯片配色查表含首板源"
    assert ".b-orange{background:#ffedd5;color:#c2410c}" in relay_page_source, \
        "b-orange 徽章色类在样式表定义"


def test_zt_body_badge(html, relay_page_source):
    """第6源「昨日连板」（徽章「连」）：龙头页徽章/配色查表入册；试盘页芯片配色
    查表含「连」；色类 b-red 复用样式表既有红系（语义=连板强身份，与档位红不冲突：
    分列不同区块）；来源列 tooltip 补释义；来源筛选选项随行 selectionSources 动态
    生成（AL_SOURCE_CN 供文案），无需登记。"""
    assert "zt_body_board: '连'" in html
    assert "zt_body_board: 'b-red'" in html
    assert "'连': 'b-red'" in _fn(html, "atRender"), "试盘页来源芯片配色查表含连板源"
    assert "连＝昨日连板" in html, "来源列表头 tooltip 补连板源释义"
    assert ".b-red{background:var(--red-bg);color:var(--red)}" in relay_page_source, \
        "b-red 徽章色类在样式表定义"
    assert "首＝昨日涨停首板" in html, "来源列 tooltip 标注首板源语义"
    # 两页「来源」表头共用一份五源图例（手动/直播/机会/明天/首板）：龙头页表头 1 处 +
    # 试盘页筛选标签与表头 2 处，图例正文逐字同文（龙头页仅多「主来源在前」前缀）
    legends = re.findall(r"选股源命中（([^）]*)）", html)
    assert len(legends) == 3, "龙头页来源表头 + 试盘页筛选/表头共三处图例"
    assert len({x.replace("主来源在前；", "") for x in legends}) == 1, "三处图例逐字同文"
    for key in ("手动＝已勾选；", "09:15 竞价看龙头直播推送；", "盘前机会早知道文章；",
                "明天炒什么」；", "首＝昨日涨停首板"):
        assert key in legends[0], f"图例含 {key}"
    assert '<th>来源</th>' not in _fn(html, "alRenderRows"), "龙头页来源表头须带图例 tooltip"


def test_max_amount_column_missing_semantics(html, tmp_path):
    """峰值额列缺值与排序语义（Node 实跑 atNum/kfmtAmt/alMaxAmtTxt/alSorted，非只断言字样）：
    maxAmount 缺位（null/undefined/空串/非数值）→ 值为 null，显示 '-'、排序恒末尾且
    不随方向翻转（不得被 JS 的 Number(null)===0 铸成 0）；真零值显示 0；金额格式与
    试盘页同一 kfmtAmt（亿/万）；降序大额在前。"""
    if shutil.which("node") is None:
        pytest.skip("node 不可用")
    src = "\n".join([
        _fn(html, "atNum"), _fn(html, "kfmtAmt"), _fn(html, "alMaxAmtTxt"),
        _fn(html, "alSorted"),
        "const STATE = { alSort: { key: 'max', dir: -1 } };",
        "const alProb = () => ({ val: null });",
        "const tag = (r) => { const v = atNum(r.maxAmount); return [v, alMaxAmtTxt(v)]; };",
        "const miss = [ { maxAmount: null }, { maxAmount: undefined }, { maxAmount: '' },",
        "  { maxAmount: 'abc' }, {} ].map(tag);",
        "const zero = tag({ maxAmount: 0 });",
        "const strv = tag({ maxAmount: '9360' });",
        "const fmt = [759829524, 479603886, 1937111, 9360].map(alMaxAmtTxt);",
        "const rows = [ { n: 'null', maxAmount: null }, { n: 'small', maxAmount: 1937111 },",
        "  { n: 'big', maxAmount: 759829524 }, { n: 'mid', maxAmount: 479603886 },",
        "  { n: 'zero', maxAmount: 0 } ];",
        "const desc = alSorted(rows).map((r) => r.n);",
        "STATE.alSort.dir = 1;",
        "const asc = alSorted(rows).map((r) => r.n);",
        "console.log(JSON.stringify({ miss, zero, strv, fmt, desc, asc }));",
    ])
    script = tmp_path / "al_max_amount_probe.js"
    script.write_text(src, encoding="utf-8")
    cp = subprocess.run(["node", str(script)], capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=30)
    assert cp.returncode == 0, f"node 执行失败：{cp.stderr}"
    got = json.loads(cp.stdout.strip())
    # 缺位五例：值 null、显示 '-'（不得显示 0）
    assert got["miss"] == [[None, "-"]] * 5, got["miss"]
    # 真零值：0 可显示（与缺失区分）
    assert got["zero"] == [0, "0"]
    # 字符串数值：atNum 解析路径（非缺值、非 0）
    assert got["strv"] == [9360, "9360"]
    # 金额格式：亿/万与试盘页同一出口
    assert got["fmt"] == ["7.60亿", "4.80亿", "194万", "9360"], got["fmt"]
    # 排序：缺值恒末尾，不随方向翻转
    assert got["desc"] == ["big", "mid", "small", "zero", "null"]
    assert got["asc"] == ["zero", "small", "mid", "big", "null"]


def test_morning_narrative_block_in_detail(html):
    """晨间叙事块（P1-1 落库叙事=模型所见）：详情卡在叙事区之前展示改写前原文
    + 重建说明；条件=晨间原文在场且与当前叙事不同；历史档缺席不显示该块，
    行内「已重建」徽章（alRowHtml）仍披露重建态。"""
    detail = _fn(html, "alDetailHtml")
    assert "晨间叙事（模型判答时所见）" in detail
    assert "当前叙事已于 " in detail and "r.rebuiltAt" in detail \
        and "r.rebuildReason" in detail
    # 数据经叙事惰性拉取同路取得（with_narrative=1 行携带 narrativeMorning）
    assert "narrativeMorning" in _fn(html, "alLoadNarrative")
    # 显示条件：晨间原文为非空字符串且 ≠ 当前叙事
    assert "morningTxt != null && morningTxt !== curTxt" in detail
    # 块位于叙事面板区之前
    assert detail.index("morningHtml") < detail.index("body +")


def test_absorb_follow_glyphs_and_filters(html, relay_page_source):
    """承接/开盘位/同板块跟风/封单稳定性读口的展示面：一字轴标替代胶囊徽章
    （无底色单字，不撑行高、不盖开盘涨幅文本；悬停出全称与读数）；「未到涨停价」
    默认态不出字，开盘位事实并入开盘涨幅格 title；承接、跟风复选筛选带轴标前缀；
    表仍 16 列（不新增列）。"""
    row = _fn(html, "alRowHtml")
    assert "alOpenLimitTag(r)" in row and "alRiskBadges(r)" in row
    assert "alChoiceAudit(r) +" in row and row.index("alChoiceAudit(r) +") < row.index("alRiskBadges(r)")
    # 轴标常量表五字（开盘位/承接/同板块跟风/板块归属/封单）+ 渲染走单一 alGlyph 出口
    assert ("const AL_GLYPH = { limit: '板', thin: '薄', followNone: '孤', "
            "noBoard: '散', queue: '虚' }") in html
    assert "alGlyph('limit'" in _fn(html, "alOpenLimitTag"), "开盘涨幅格走 alGlyph"
    assert "alGlyph(" in _fn(html, "alRiskBadges"), "档位格走 alGlyph"
    # 悬停全文仍含五轴全称与读数（重建倍数 toFixed(2) 不带百分号沿用既有写法）
    risk = _fn(html, "alRiskBadges")
    for text in ("承接薄：成交消耗率 ", "剩余封单占实际流通 ",
                 "无跟风：同板块撮合涨幅不低于限制一半 0 只",
                 "无板块归属，同板块跟风不可判",
                 "封单不稳：09:20 后队列重建 ", "封单波动：09:20 后队列重建 "):
        assert text in risk, text
    assert "（读口现算）" in risk and "（该档为旧规则判档）" in risk
    assert "r.questionSetVersion !== AL_CURRENT_QS" in risk
    # 「未到涨停价」不再作为页面文字出现，只在开盘涨幅格 title 留「开盘价低于当日涨停价」
    assert "未到涨停价" not in html
    assert "开盘价＝当日涨停价" in row and "开盘价低于当日涨停价" in row
    assert "r.absorbOnRead ? '（读口现算）' : ''" in row, "未到态 title 保留读口现算后缀"
    # 旧胶囊写法不残留（开盘位小标 + 五个风险徽章）
    for old in ("badge('涨停价'", "badge('未到涨停价'", "badge('承接薄'", "badge('无跟风'",
                "badge('无板块'", "badge('封单不稳'", "badge('封单波动'"):
        assert old not in html, old
    # 轴标样式类在样式表定义（最小类+颜色类，不复用 .badge）
    assert ".al-glyph{display:inline-block" in relay_page_source
    for cls in (".al-glyph-blue{color:var(--blue)}", ".al-glyph-amber{color:var(--amber)}",
                ".al-glyph-red{color:var(--red)}", ".al-glyph-muted{color:var(--muted)}"):
        assert cls in relay_page_source, cls
    # 筛选下拉标签带轴标前缀（键与其余项不变，筛选逻辑不变）
    assert "thin: '薄 承接薄', thick: '承接厚', na: '无数据'" in html
    assert ("none: '孤 无跟风（0 只）', some: '有跟风（≥1 只）', "
            "noboard: '散 无板块归属', na: '无数据'") in html
    absorb = _fn(html, "alAbsorbKey")
    assert "r.absorbThin === true ? 'thin' : r.absorbThin === false ? 'thick' : 'na'" in absorb
    follow = _fn(html, "alFollowKey")
    assert "r.sectorFollowState === 'counted') return r.sectorFollowN === 0 ? 'none' : 'some'" in follow
