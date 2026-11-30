# -*- coding: utf-8 -*-
"""【盘前机会早知道】文章正文个股锚点解析（机会源原料，纯函数零 IO 零外呼）。

个股代码只存在于正文 contentHtml 锚点属性（上游 Stock 字段恒空，见
kpl_article_fetch._base_row；2026-11-30 探针样本 data/backups/
kpl-article-detail-probe-20261130.json 实证形态）：
- 个股锚：`<a ... data-id="000519" data-name="中兵红箭" onclick="redirect_app(...)">中兵红箭</a>`
- 题材锚：`<a ... onclick="kplarticle.redirect(1000, '801377','金刚石概念')">【金刚石概念】</a>`

线索合同：boardHint = 个股锚点前方最近的题材锚点名（文章题材语境）；note = 个股锚点
之后至下一锚点/段尾的说明文本（去标签、实体反转义、截 120 字）。同篇文章同 code
首见保留（dupSkipped 计数）。解析零命中/正文缺失返回空 stocks + parseState 计数
（§3.1 fail-visible，不伪造名单）。
"""
from __future__ import annotations

import html as _html
import re
from typing import Any

# 逐锚点文档序扫描：group1=开标签属性，group2=锚文本
_ANCHOR_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.I | re.S)
_STOCK_ID_RE = re.compile(r"""data-id\s*=\s*["'](\d{6})["']""", re.I)
_STOCK_NAME_RE = re.compile(r"""data-name\s*=\s*["']([^"']*)["']""", re.I)
_THEME_REDIRECT_RE = re.compile(
    r"""kplarticle\.redirect\s*\(\s*\d+\s*,\s*['"]\d+['"]\s*,\s*['"]([^'"]+)['"]""")
_THEME_TEXT_RE = re.compile(r"【([^【】]{1,30})】")
_NOTE_MAX = 120
# 说明文本截断边界：下一锚点开标签处（防吞入后续个股/题材段）
_NOTE_BLOCK_TAGS_RE = re.compile(
    r"<(br|p|div|h[1-6]|li|tr)\b[^>]*>|</(p|div|h[1-6]|li|tr)>", re.I)


def _strip_inline(raw: str) -> str:
    """片段去标签 + 常见实体反转义（块级标签已作段落边界前置处理）。"""
    s = re.sub(r"<[^>]+>", "", raw)
    s = _html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def _first_text_segment(raw: str) -> str:
    """段界（换行）切分后首个非空文本段（个股说明止于段尾，不吞后续段落）。"""
    for part in re.split(r"\n+", raw):
        txt = _strip_inline(part)
        if txt:
            return txt
    return ""


def extract_stock_mentions(content_html: str | None) -> dict[str, Any]:
    """单篇文章正文 HTML → {stocks, parseState}（机会源 provider 原料）。

    stocks = [{code, name, boardHint, note}]（文档序；同 code 首见保留）；
    boardHint = 前方最近题材锚点名（正文无题材锚 → None）；note = 锚点后说明
    文本（截 120 字，段尾/下一锚点截断；无说明 → None）。
    parseState = {anchorN, stockAnchorN, themeAnchorN, dupSkipped, noteMissing}
    （纯计数披露，零命中不报错）。
    """
    state = {"anchorN": 0, "stockAnchorN": 0, "themeAnchorN": 0,
             "dupSkipped": 0, "noteMissing": 0}
    if not isinstance(content_html, str) or not content_html:
        return {"stocks": [], "parseState": state}
    matches = list(_ANCHOR_RE.finditer(content_html))
    stocks: list[dict] = []
    seen: set[str] = set()
    last_theme: str | None = None
    for i, m in enumerate(matches):
        attrs, inner = m.group(1) or "", m.group(2) or ""
        state["anchorN"] += 1
        # 题材锚（kplarticle.redirect 跳转特征；名取锚文本「【X】」，退 onclick 参数）
        theme_hit = _THEME_REDIRECT_RE.search(_html.unescape(attrs))
        if theme_hit:
            state["themeAnchorN"] += 1
            tm = _THEME_TEXT_RE.search(_strip_inline(inner))
            name = (tm.group(1).strip() if tm else None) \
                or (theme_hit.group(1) or "").strip() or None
            if name:
                last_theme = name
            continue
        sm = _STOCK_ID_RE.search(attrs)
        if not sm:
            continue
        state["stockAnchorN"] += 1
        code = sm.group(1)
        nm = _STOCK_NAME_RE.search(attrs)
        name = (_html.unescape(nm.group(1)).strip() if nm else "") \
            or _strip_inline(inner)
        # 说明=锚点后至下一锚点开标签（末锚截 400 字防整篇拖入）；块级标签=段界
        seg_end = matches[i + 1].start() if i + 1 < len(matches) \
            else min(len(content_html), m.end() + 400)
        seg = content_html[m.end():seg_end]
        note = _first_text_segment(_NOTE_BLOCK_TAGS_RE.sub("\n", seg)) or None
        if note:
            # 去锚点后紧跟的连接标点（「，全球最大…」→「全球最大…」）
            note = re.sub(r"^[，、；：,;:\s]+", "", note) or None
        if note:
            note = note[:_NOTE_MAX]
        else:
            state["noteMissing"] += 1
        if code in seen:
            state["dupSkipped"] += 1
            continue
        seen.add(code)
        stocks.append({"code": code, "name": name or None,
                       "boardHint": last_theme, "note": note})
    return {"stocks": stocks, "parseState": state}
