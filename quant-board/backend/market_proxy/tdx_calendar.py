# -*- coding: utf-8 -*-
"""上交所休市日历（通达信官方节假日接口，mootdx.utils.holiday 同源解析）。

数据形态：https://www.tdx.com.cn/url/holiday/ GBK 文本，``日期|节日|国家|交易所``
textarea 块，覆盖历史与未来两个年度；取 国家=中国 且 交易所含「上海」的休市日。
交易日 = 周一~周五且不在休市集合（周末恒休市，接口列表只含节假日）。

频控预算（AGENTS 红线 10，轮询型 HTTP 源客户端自律）：日历变更粒度=年度，
进程内缓存成功结果 24h、失败结果 600s（退避重试），单请求超时 5s，
trust_env=False（系统代理对本源 TLS 干扰）——稳定态每日 1 次请求。
"""
from __future__ import annotations

import datetime as _dt
import re
import threading
import time
from typing import Any

import httpx

URL = "https://www.tdx.com.cn/url/holiday/"
_TIMEOUT = 5.0
_OK_TTL = 24 * 3600.0
_FAIL_TTL = 600.0

_lock = threading.Lock()
_cache: dict[str, Any] = {"payload": None, "ok_until": 0.0, "fail_until": 0.0}


def reset_cache_for_tests() -> None:
    with _lock:
        _cache.update({"payload": None, "ok_until": 0.0, "fail_until": 0.0})


def _parse(text: str) -> list[str]:
    m = re.findall(r'<textarea id="data"[^>]*>([\s\w\W]+)</textarea>', text)
    if not m:
        return []
    days: set[str] = set()
    for row in m[0].strip().split("\n"):
        parts = row.split("|")
        if len(parts) < 4:
            continue
        raw, country, exchange = parts[0].strip(), parts[2].strip(), parts[3].strip()
        if country != "中国" or "上海" not in exchange:
            continue
        try:
            days.add(_dt.datetime.strptime(raw, "%Y%m%d").date().isoformat())
        except ValueError:
            continue
    return sorted(days)


def sse_holidays() -> dict[str, Any] | None:
    """返回 ``{"holidays": [...], "fetchedAt": iso}``；源不可用返回 None（调用方降级）。

    覆盖窗口之外的日期（接口只有近两个年度）由调用方按「周末判定」降级，
    fetchedAt 透出供核查；本函数只做取源与解析，不做交易日判定。
    """
    now = time.time()
    with _lock:
        if _cache["payload"] is not None and now < _cache["ok_until"]:
            return _cache["payload"]
        if now < _cache["fail_until"]:
            return None
    try:
        res = httpx.get(URL, timeout=_TIMEOUT, trust_env=False)
        res.encoding = "gbk"
        days = _parse(res.text)
        if not days:
            raise ValueError("tdx_holiday_parse_empty")
        payload = {"holidays": days,
                   "fetchedAt": _dt.datetime.now().isoformat(timespec="seconds")}
        with _lock:
            _cache["payload"] = payload
            _cache["ok_until"] = now + _OK_TTL
        return payload
    except Exception:
        with _lock:
            _cache["fail_until"] = now + _FAIL_TTL
        return None
