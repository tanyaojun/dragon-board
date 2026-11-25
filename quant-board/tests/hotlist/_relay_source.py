# -*- coding: utf-8 -*-
"""relay_page 静态守卫共享源读取。

页面拆分后代码分布在 index.html 与 static/js/*.js 多文件，守卫不再假设单一
内联 <script> 块：标记断言打 index.html，函数/常量断言打聚合源文本
（JS 按 index.html 的 script 标签加载顺序拼接，语义与浏览器执行面一致）。
"""
from __future__ import annotations

import re
from pathlib import Path

_RELAY = Path(__file__).resolve().parents[2] / "backend" / "relay_page"


def relay_page_source() -> str:
    return (relay_html_source() + "\n" + relay_js_source()
            + "\n" + _RELAY.joinpath("static", "styles.css").read_text(encoding="utf-8"))


def relay_html_source() -> str:
    return _RELAY.joinpath("index.html").read_text(encoding="utf-8")


def relay_js_source() -> str:
    html = relay_html_source()
    srcs = re.findall(r'<script src="/static/js/([^"]+)"></script>', html)
    assert srcs, "index.html 应按加载顺序引用 static/js/*.js"
    return "\n".join(
        _RELAY.joinpath("static", "js", name).read_text(encoding="utf-8")
        for name in srcs
    )
