# -*- coding: utf-8 -*-
"""relay_page 静态守卫共享夹具（源读取逻辑见 _relay_source.py）。"""
from __future__ import annotations

import pytest

from tests.hotlist import _relay_source as _rs


@pytest.fixture(scope="session")
def relay_html() -> str:
    return _rs.relay_html_source()


@pytest.fixture(scope="session")
def relay_js() -> str:
    return _rs.relay_js_source()


@pytest.fixture(scope="session")
def relay_page_source() -> str:
    return _rs.relay_page_source()
