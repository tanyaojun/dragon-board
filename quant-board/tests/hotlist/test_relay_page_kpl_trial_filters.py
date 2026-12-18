# -*- coding: utf-8 -*-
"""relay_page 竞价试盘页【多选下拉筛选 + 表头全选/反选 + 日期不写回】静态守卫（无浏览器零网络）。

钉住四件事：
1. 承接度/开盘涨幅/连板/来源四字段与页签同构的多选下拉：不勾=全部（并集语义），
   无数据档（na/--）显式兜住缺值行，不用空结果伪装缺失。
2. 「回最新」态不得把服务交易日写回日期输入框（写回会钉成历史日，轮询按 T-1 取数，
   左侧板块节点列回落 T-1——已复现的 bug）；页头小字退役后服务日只经 KPI 日期条展示。
3. 个股表表头勾选框=全选当前筛选结果，再点反选；提交中（pickBusy）禁用。
4. KPI 日期条「回最新」态读服务日（AT.doc.tradingDate / FK.doc.day），输入框保持用户语义。
"""
from __future__ import annotations

import pytest


@pytest.fixture(scope="module")
def html(relay_html: str, relay_js: str) -> str:
    return relay_html + "\n" + relay_js


def test_band_filters_are_multiselect_dropdowns(html):
    for cid in ("atTabDD", "atSrcDD", "atAccDD", "atOpenDD", "atLbDD"):
        assert f'id="{cid}"' in html, f"多选下拉容器在册：{cid}"
    assert "function atDDHtml(" in html, "多选下拉渲染单实现"
    assert "function atDDPick(" in html, "勾选改值单入口"
    assert "atDDToggle('${key}', event)" in html, "五下拉共用的开合入口"
    for key, cid, label in (("tab", "atTabDD", "页签"), ("src", "atSrcDD", "来源"),
                            ("acc", "atAccDD", "成交消耗率"), ("open", "atOpenDD", "开盘涨幅"),
                            ("lb", "atLbDD", "连板")):
        assert f"atDDMount('{key}', '{cid}', '{label}'" in html, f"下拉 {label} 挂载在册"


def test_band_union_semantics_and_na_fail_visible(html):
    assert "accBands: [], openBands: [], lbBands: [], srcSel: []" in html, "默认不勾=全部"
    assert "AT.accBands.includes(atAccBandOf(r))" in html, "承接度并集过滤"
    assert "AT.openBands.includes(atOpenBandOf(r))" in html, "开盘涨幅并集过滤"
    assert "AT.lbBands.includes(String(kplBoardBoards(r.state)))" in html, "连板并集过滤"
    assert "'na'" in html and "无数据" in html, "承接度/开盘涨幅缺值显式档不吞行"
    assert "--（无连板串）" in html, "无连板串个股显式档不吞行"


def test_source_filter_matches_chips_or_missing(html):
    assert "AT.srcSel.some(s => s === '--' ? !chips.length : chips.includes(s))" in html, \
        "来源并集过滤：多源命中任一即入选，-- 档只接无来源行"
    assert "--（无来源）" in html, "无来源个股显式档不伪装"


def test_band_options_carry_day_counts(html):
    assert "for (const r of atRows()) cnt[atAccBandOf(r)]++;" in html, "承接度档位计数按当日全量"
    assert "for (const r of atRows()) cnt[atOpenBandOf(r)]++;" in html, "开盘涨幅档位计数按当日全量"
    assert "AT.lbBands = AT.lbBands.filter(v => vals.includes(v))" in html, "换日后失效连板档剔除"
    assert "AT.srcSel = AT.srcSel.filter(v => vals.includes(v))" in html, "换日后失效来源档剔除"


def test_served_date_not_written_back_to_date_input(html):
    assert "$('atDate').value = AT.doc.tradingDate" not in html, \
        "回最新态禁写回日期输入框（写回会钉成历史日，轮询按 T-1 取数致节点列回落）"
    assert "$('fkDate').value = r.day" not in html, "封口页同款写回退役"
    # 页头小字退役（2026-12-02 裁决）：服务日 tooltip 挂点随小字删除，服务日只经 KPI 日期条展示
    assert "'atStats'" not in html and "'fkStats'" not in html, "页头小字挂点应退役"
    assert "实际数据交易日" not in html or "kplKpiDate" in html, "服务日展示收敛到 KPI 日期条"


def test_kpi_date_reads_served_doc_in_latest_mode(html):
    assert "(AT.doc && AT.doc.tradingDate) || kplSelDate()" in html, "竞价试盘 KPI 优先读服务日"
    assert "(FK.doc && FK.doc.day) || kplSelDate()" in html, "封口页 KPI 优先读服务日"


def test_pick_header_select_all_then_invert(html):
    assert 'id="atPickHead"' in html, "表头勾选框在册"
    assert "function atPickHeadToggle(" in html, "全选/反选入口在册"
    assert "if (all) delete AT.picks[r.code6];" in html, "全选态再点＝反选"
    assert "pickHead.indeterminate" in html, "部分勾选呈半选态"
    assert "if (AT.pickBusy) return;" in html, "提交中禁点表头"
    assert "AT.lastDecorated = []" in html, "换日清空全选基准，防旧日行混入新日 picks"


def test_consume_rate_column_reads_api_field(html):
    """成交消耗率/剩余封单两列读接口字段（与龙头读口同一实现），页面不再自算；
    旧「竞价成交额÷峰值额」口径与色档退役。"""
    assert "acceptN: atNum(r.consume_pct)," in html
    assert "residualN: atNum(r.residual_queue)," in html
    assert "atNum(r.residual_float_pct) >= 1" in html, "色档：剩余封单占实际流通≥1% 红"
    assert "lbThSort('成交消耗率', 'acceptN'" in html and "lbThSort('剩余封单', 'residualN'" in html
    assert "承接度" not in html and "atNum(r.max_amount) * 100" not in html
    assert "jjAmtN > 20000000) return 'kpl-up'" not in html, "旧红档规则退役"
    for key, label in (("lt20", "<20%"), ("20_50", "20%~50%"), ("50_80", "50%~80%"),
                       ("ge80", "≥80%")):
        assert f"{{v: '{key}', label: '{label}'" in html, f"消耗率档位 {label}"
    assert "竞价成交额÷撮合时涨停委买额×100%" in html
