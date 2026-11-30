# -*- coding: utf-8 -*-
"""【盘前机会早知道】正文个股锚点解析单测（形态锚=data/backups 探针样本 2026-11-30）。"""
from backend.analysis.hotlist.auction_opportunity import extract_stock_mentions

# 探针样本正文截选（形态保真：属性顺序/实体转义/段结构同上游）
SAMPLE_HTML = (
    '<p><strong><a href="javascript:void(\'801377\')" style="color:red;" '
    'onclick="kplarticle.redirect(1000, &#39;801377&#39;,&#39;金刚石概念&#39;)">'
    '【金刚石概念】</a>全国多地加快构建发展</strong></p>'
    '<p>近日河南省将推动超硬材料产业创新能力提升。</p>'
    '<p><span style="color: rgb(255, 0, 0);"><strong>相关个股：</strong></span></p>'
    '<p><a href="javascript:void(\'000519\')" target="_self" style="color:#548dd8;" '
    'data-id="000519" data-name="中兵红箭" '
    'onclick="redirect_app(&#39;000519&#39;,&#39;中兵红箭&#39;)">中兵红箭</a>，'
    '全球最大培育钻石供应商，市占率约30%，业务由子公司中南钻石运营</p>'
    '<p><a href="javascript:void(\'688485\')" target="_self" '
    'data-id="688485" data-name="九州一轨" '
    'onclick="redirect_app(&#39;688485&#39;,&#39;九州一轨&#39;)">九州一轨</a>，'
    '公司对外投资设立了北京通创九州金刚石科技</p>'
    '<p><a href="javascript:void(\'000519\')" data-id="000519" data-name="中兵红箭" '
    'onclick="redirect_app(&#39;000519&#39;,&#39;中兵红箭&#39;)">中兵红箭</a>，'
    '重复提及段</p>'
    '<p><span style="color: rgb(191, 191, 191); font-size: 14px;">风险提示：本文中'
    '提及的相关个股基于公开数据和智能算法生成。</span></p>'
)


def test_probe_sample_four_segments_shape():
    out = extract_stock_mentions(SAMPLE_HTML)
    codes = [s["code"] for s in out["stocks"]]
    # 同 code 首见保留（中兵红箭第二次提及计 dupSkipped）
    assert codes == ["000519", "688485"]
    st = out["parseState"]
    assert st["stockAnchorN"] == 3 and st["themeAnchorN"] == 1
    assert st["dupSkipped"] == 1 and st["anchorN"] == 4


def test_board_hint_from_nearest_theme_anchor():
    out = extract_stock_mentions(SAMPLE_HTML)
    assert all(s["boardHint"] == "金刚石概念" for s in out["stocks"])


def test_note_truncated_at_paragraph_end():
    out = extract_stock_mentions(SAMPLE_HTML)
    first = out["stocks"][0]
    assert first["name"] == "中兵红箭"
    assert first["note"].startswith("全球最大培育钻石供应商")
    assert "重复提及段" not in first["note"]
    assert "风险提示" not in first["note"]


def test_note_entity_unescape_and_max_len():
    html = ('<p><a data-id="300001" data-name="甲股" '
            'onclick="redirect_app(&#39;300001&#39;,&#39;甲股&#39;)">甲股</a>，'
            '研发投入 &amp; 产能扩张双轮驱动，' + "很" * 200 + '</p>')
    out = extract_stock_mentions(html)
    note = out["stocks"][0]["note"]
    assert note.startswith("研发投入 & 产能扩张双轮驱动")
    assert len(note) == 120


def test_multi_theme_articles_attribute_by_nearest_anchor():
    html = (
        '<p><a onclick="kplarticle.redirect(1000, \'1\',\'机器人\')">【机器人】</a>机身段</p>'
        '<p><a data-id="600001" data-name="乙股">乙股</a>，机器人本体</p>'
        '<p><a onclick="kplarticle.redirect(1000, \'2\',\'算力\')">【算力】</a>算力段</p>'
        '<p><a data-id="600002" data-name="丙股">丙股</a>，服务器</p>')
    out = extract_stock_mentions(html)
    by = {s["code"]: s for s in out["stocks"]}
    assert by["600001"]["boardHint"] == "机器人"
    assert by["600002"]["boardHint"] == "算力"


def test_stock_anchor_without_theme_anchor_hint_none():
    html = '<p><a data-id="600003" data-name="丁股">丁股</a>，无题材语境</p>'
    out = extract_stock_mentions(html)
    assert out["stocks"][0]["boardHint"] is None
    assert out["parseState"]["themeAnchorN"] == 0


def test_plain_anchor_not_stock():
    html = ('<p><a href="https://example.com">外链</a>正文'
            '<a data-id="600004" data-name="戊股">戊股</a>，说明</p>')
    out = extract_stock_mentions(html)
    assert [s["code"] for s in out["stocks"]] == ["600004"]
    assert out["parseState"]["anchorN"] == 2


def test_note_missing_counted_not_fabricated():
    html = '<p><a data-id="600005" data-name="己股">己股</a></p><p>下一段无涉该股</p>'
    out = extract_stock_mentions(html)
    # 下一锚点缺失 → 截 400 字窗内仅有无关段（「下一段无涉该股」），如实作为说明
    assert out["stocks"][0]["note"] == "下一段无涉该股"


def test_empty_or_invalid_html_zero_hits():
    for bad in (None, "", 123, "<p>无锚点纯文本</p>"):
        out = extract_stock_mentions(bad)
        assert out["stocks"] == []
        assert out["parseState"]["stockAnchorN"] == 0
