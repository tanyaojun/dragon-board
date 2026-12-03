# -*- coding: utf-8 -*-
"""开盘啦（longhuvip）题材语料三端点 HTTP 封装（2026-10-23，v4 换源）。

端点 a/c 映射最初逆向自 wzslinker 代理 JS，但**实际调用一律 KPL 直连**
（applhb/apparticle.longhuvip.com + 凭据；2026-11-19 全直连裁决复核：无 wzs 活依赖），
2026-10-22/23 单发实测全部打通（证据 `data/backups/kpl-corpus-probe-20261022/`）：

- `applhb.longhuvip.com  c=Topic&a=InfoList`      题材事件列表（按日分组，带热度/投票）
- `applhb.longhuvip.com  c=Topic&a=InfoGet&ID=`   题材事件详情（全文+来源+精确时间）
- `applhb.longhuvip.com  c=Topic&a=InfoJiYao&ID=`  事件要点个股（SummaryItem.Stks="|"分隔
                                                   StockID；App 详情页要点节同源）
- `apparticle.longhuvip.com c=ThemeNews&a=GetList` 题材新闻流（Type=-1，Kword 题材标签+关联个股）
                                                   / 题材日历（Type=3，前瞻事件+日期+类型）

鉴权身份（UserID/DeviceID/Token）**复用** `mapping_refresh.KPL_APP_BASE_PARAMS`
（同一账号体系，零新增凭据；Token 失效只改 mapping_refresh 一处）。
解析函数全部纯函数化（bytes/str → dict），HTTP 与解析分离，测试全 mock。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from backend.services.theme.mapping_refresh import KPL_APP_BASE_PARAMS

REQUEST_TIMEOUT_SECONDS = 15

KPL_TOPIC_HOST = "https://applhb.longhuvip.com/w1/api/index.php"
KPL_NEWS_HOST = "https://apparticle.longhuvip.com/w1/api/index.php"

# 各端点基础参数（a/c/apiv/分页由调用方给）：VerSion 与 PhoneOSNew 按 wzslinker 代理层实测值。
_TOPIC_BASE = {**KPL_APP_BASE_PARAMS, "PhoneOSNew": "2", "VerSion": "5.16.0.3", "apiv": "w38"}
_NEWS_BASE = {**KPL_APP_BASE_PARAMS, "PhoneOSNew": "2", "VerSion": "5.18.0.1", "apiv": "w39"}


def _get_json(url: str) -> dict:
    """GET + JSON 解析；HTTP 层异常抛出，业务层 errcode 由调用方结构化处理。"""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}, method="GET")
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _check_errcode(data: dict) -> dict | None:
    """KPL 业务错误：errcode≠0 → 结构化错误（照抄韭研 errCode=9 教训：不信 msg 只看码）。"""
    code = data.get("errcode")
    if code in (0, "0", None):
        return None
    return {"ok": False, "errorCode": str(code), "error": str(data.get("errmsg") or "")[:120]}


# ── 解析（纯函数） ──────────────────────────────────────────────────────────
def parse_topic_list(data: dict) -> list[dict]:
    """`c=Topic&a=InfoList` → 逐事件扁平化：[{eventId, day, title, hotVal, isVote, time}]。"""
    out: list[dict] = []
    for day in data.get("List") or []:
        d = str(day.get("Day") or "")
        for ev in day.get("List") or []:
            out.append({
                "eventId": str(ev.get("ID") or ""),
                "day": d,
                "title": str(ev.get("Title") or ""),
                "hotVal": ev.get("HotVal"),
                "isVote": str(ev.get("IsVote") or ""),
                "time": ev.get("Time"),
            })
    return out


def parse_topic_detail(data: dict) -> dict:
    """`c=Topic&a=InfoGet` → {title, content, source, time, hotVal, num,
    zsCode, themeID, themeClassID, jiYaoID}。

    结构化题材关联（2026-12-03 P2 探针，预登记 §7）：新题材事件带非空
    ZSCode/ThemeID（App 详情页「相关个股」=ZSCode、「题材库」=ThemeID 页签），
    公告类事件两者为空；JiYaoID 为列表。"""
    return {
        "title": str(data.get("Title") or ""),
        "content": str(data.get("Content") or ""),
        "source": str(data.get("Source") or ""),
        "time": str(data.get("Time") or ""),
        "hotVal": data.get("HotVal"),
        "num": data.get("Num"),
        "zsCode": str(data.get("ZSCode") or ""),
        "themeID": str(data.get("ThemeID") or ""),
        "themeClassID": str(data.get("ThemeClassID") or ""),
        "jiYaoID": [str(x) for x in (data.get("JiYaoID") or [])],
    }


def parse_topic_summary(data: dict) -> list[dict]:
    """`c=Topic&a=InfoJiYao` → 逐要点：[{id, title, tName, time, stocks:[code6]}]。

    根对象 = TopicSummaryItem{List:[SummaryItem{ID,Title,Stks,TName,Time}]}；
    Stks="|"分隔 StockID（App 每要点只展示前 3 只，全量在此），StockID 取末 6 位，
    末 6 位非数字（指数/水印占位）剔除。"""
    out: list[dict] = []
    for it in data.get("List") or []:
        if not isinstance(it, dict):
            continue
        stocks: list[str] = []
        for sid in str(it.get("Stks") or "").split("|"):
            c6 = sid.strip()[-6:]
            if len(c6) == 6 and c6.isdigit() and c6 not in stocks:
                stocks.append(c6)
        out.append({
            "id": str(it.get("ID") or ""),
            "title": str(it.get("Title") or ""),
            "tName": str(it.get("TName") or ""),
            "time": str(it.get("Time") or ""),
            "stocks": stocks,
        })
    return out


def _ts_to_date(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return ""


def parse_news_list(data: dict) -> list[dict]:
    """`c=ThemeNews&a=GetList` → [{cid, title, kword, zsName, source, timeStamp, eventDate, stocks}]。

    `zsName`（2026-11-02 用户裁决①）：KPL 官方板块归属（实测近 50 条覆盖 15 条，
    如光伏研讨会带「光伏」、Neuralink 带「脑机接口」）——确定性板块↔新闻链接第二通道。
    """
    out: list[dict] = []
    for it in data.get("List") or []:
        stocks = [{"code": str(s.get("Code") or "")[-6:], "name": s.get("Name"),
                   "rate": s.get("Rate"), "setTop": s.get("SetTop")}
                  for s in (it.get("Stocks") or []) if s]
        ts = it.get("TimeStamp")
        out.append({
            "cid": str(it.get("CID") or ""),
            "title": str(it.get("Title") or ""),
            "kword": str(it.get("Kword") or ""),
            "zsName": str(it.get("ZSName") or ""),
            "source": str(it.get("Source") or ""),
            "timeStamp": ts,
            "eventDate": _ts_to_date(ts),
            "stocks": stocks,
        })
    return out


def parse_calendar_list(data: dict) -> list[dict]:
    """`Type=3` → [{pid, brief, date, tagName, stocks}]（前瞻事件）。"""
    out: list[dict] = []
    for it in data.get("List") or []:
        stocks = [{"code": str(s.get("Code") or "")[-6:], "name": s.get("Name")}
                  for s in (it.get("Stocks") or []) if s]
        out.append({
            "pid": str(it.get("PID") or ""),
            "brief": str(it.get("Brief") or ""),
            "date": str(it.get("Date") or ""),
            "tagName": str(it.get("TagName") or ""),
            "stocks": stocks,
        })
    return out


# ── HTTP 封装（返回 {ok, ...} 或 {ok: False, errorCode, error}） ─────────────
def fetch_topic_list(*, st: int = 15, index: int = 0) -> dict:
    params = {**_TOPIC_BASE, "a": "InfoList", "c": "Topic", "st": str(st), "Index": str(index)}
    try:
        data = _get_json(f"{KPL_TOPIC_HOST}?{urlencode(params)}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"ok": False, "errorCode": "http_error", "error": f"{type(exc).__name__}: {exc}"[:160]}
    err = _check_errcode(data)
    if err:
        return err
    events = parse_topic_list(data)
    return {"ok": True, "events": events, "empty": not events}


def fetch_topic_detail(event_id: str) -> dict:
    params = {**_TOPIC_BASE, "a": "InfoGet", "c": "Topic", "ID": str(event_id)}
    try:
        data = _get_json(f"{KPL_TOPIC_HOST}?{urlencode(params)}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"ok": False, "errorCode": "http_error", "error": f"{type(exc).__name__}: {exc}"[:160]}
    err = _check_errcode(data)
    if err:
        return err
    return {"ok": True, "detail": parse_topic_detail(data)}


def fetch_topic_summary(event_id: str) -> dict:
    params = {**_TOPIC_BASE, "a": "InfoJiYao", "c": "Topic", "ID": str(event_id)}
    try:
        data = _get_json(f"{KPL_TOPIC_HOST}?{urlencode(params)}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"ok": False, "errorCode": "http_error", "error": f"{type(exc).__name__}: {exc}"[:160]}
    err = _check_errcode(data)
    if err:
        return err
    items = parse_topic_summary(data)
    return {"ok": True, "items": items, "empty": not items}


def fetch_news_list(*, news_type: int = -1, st: int = 50, index: int = 0) -> dict:
    params = {**_NEWS_BASE, "c": "ThemeNews", "a": "GetList", "Type": str(news_type),
              "st": str(st), "Index": str(index)}
    try:
        data = _get_json(f"{KPL_NEWS_HOST}?{urlencode(params)}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"ok": False, "errorCode": "http_error", "error": f"{type(exc).__name__}: {exc}"[:160]}
    err = _check_errcode(data)
    if err:
        return err
    if news_type == 3:
        items = parse_calendar_list(data)
    else:
        items = parse_news_list(data)
    return {"ok": True, "items": items, "empty": not items}


def parse_news_detail(data: dict) -> dict:
    """`c=ThemeNews&a=GetInfo&NewsID=` → {cid, content(HTML), kwordDesc, zsCode, isChoice}。

    实证（2026-11-02）：参数名必须是 `NewsID`（InfoID/CID/ID 均只返回空壳 {Info:{Coll:0}}）。
    正文为 HTML（财联社等），存储保留原文、消费端剥标签（单一事实源）。
    """
    info = data.get("Info") or {}
    return {
        "cid": str(info.get("CID") or ""),
        "content": str(info.get("Content") or ""),
        "kwordDesc": str(info.get("KwordDesc") or ""),
        "zsCode": str(info.get("ZSCode") or ""),
        "isChoice": info.get("IsChoice"),
    }


def fetch_news_detail(cid: str) -> dict:
    params = {**_NEWS_BASE, "c": "ThemeNews", "a": "GetInfo",
              "NewsID": str(cid), "st": "1"}
    try:
        data = _get_json(f"{KPL_NEWS_HOST}?{urlencode(params)}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"ok": False, "errorCode": "http_error", "error": f"{type(exc).__name__}: {exc}"[:160]}
    err = _check_errcode(data)
    if err:
        return err
    detail = parse_news_detail(data)
    if not detail.get("content"):
        # 空壳响应（参数名错误/条目无正文）也结构化——与空载荷=降级同款纪律
        return {"ok": False, "errorCode": "empty_detail", "error": "Info 无 Content"}
    return {"ok": True, "detail": detail}
