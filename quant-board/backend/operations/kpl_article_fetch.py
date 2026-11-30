# -*- coding: utf-8 -*-
"""KPL 文章栏目（发现→文章）协议层——【盘前机会早知道】采集源（竞价链盘前催化第 3 源）。

端点合同（反编译源码 ox0.s5().G/.d0 + H5 PContent2.js ReqContent 定案；2026-11-30 探针
4 发实测验证，样本 data/backups/kpl-article-*-probe-20261130.json，gitignored）：
- 域名 https://apparticle.longhuvip.com/w1/api/index.php（ApiConfig.API_ARTICLE，
  le0.n() 默认值）；凭据/五件套走 KPL_APP_BASE_PARAMS 公共出口（禁另拷）；
- 栏目列表 c=ForumsMsgColumn&a=GetList&Index&st（App AllColumnsPresenterImpl.P 基线
  st=15/10）→ {List:[{ID,Name,Orders,Focus,...}], Vote, errcode}；
- 栏目文章列表 c=ForumsMsgColumn&a=GetInfo&ColumnID&st&Index&PreIndex（j00.H 基线）
  → {Base(栏目卡), EvnArt, List:[{ID,Title,ZhaiYao,CreateTime,MsgType,Stock,...}]}；
- 单篇正文 c=ForumsMsgJX&a=GetInfo&MsgID&Tag=1（H5 ReqContent）→ Msg.Content（HTML 全文）
  ；付费墙由 BtnStr.Pay/Open 承载，本栏目已订阅（CSub=1）全文可读。

App 同页面的 AddReadCount / ArtXT/ReaderCount / AddVote / AddShare 等写副作用接口
采集一律不调用（只读 GetList/GetInfo）；MarkHasRead 是客户端本地行为无网络请求。

pytest 纪律：parse 纯函数全 mock；fetch 仅运维路径真实调用（红线 7，_pytest_guard）。
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict

from datetime import datetime, timedelta, timezone

from backend.services.kpl_ranking_service import (
    KplRankingError,
    _UA_STOCKS,
    _check_errcode,
    _post_form,
)
from backend.services.theme.mapping_refresh import KPL_APP_BASE_PARAMS

# ApiConfig.API_ARTICLE（le0.n() 默认值；App 段配置可覆盖，PC 端固定默认域）
HOST_ARTICLE = "https://apparticle.longhuvip.com/w1/api/index.php"
TARGET_COLUMN_NAME = "盘前机会早知道"
_UA = _UA_STOCKS

_TZ = timezone(timedelta(hours=8))


def _global_params() -> Dict[str, Any]:
    """公共参数（凭据单一事实源=KPL_APP_BASE_PARAMS；其余按 2026-11-30 探针实测组合）。"""
    creds = {k: KPL_APP_BASE_PARAMS[k] for k in ("UserID", "DeviceID", "Token")}
    return {"apiv": "w48", "VerSion": "6.3.20.2", "PhoneOSNew": 1, "Red": 0, **creds}


def _real_post_form() -> bool:
    """`_post_form` 是否仍为生产实现（未被测试 monkeypatch）——pytest 护栏判据。"""
    return getattr(_post_form, "__module__", "") == "backend.services.kpl_ranking_service"


def _pytest_guard() -> None:
    if os.environ.get("PYTEST_CURRENT_TEST") and _real_post_form():
        raise RuntimeError(
            "pytest 禁止真实调用 KPL 上游 HTTP（红线 7）：请 monkeypatch _post_form 或注入 fetcher")


def _fetch(url: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """POST + errcode 校验 → {ok, payload|error} 信封（ths_flash.fetch_flash_page 同款合同）。"""
    _pytest_guard()
    try:
        data = _post_form(url, params, _UA)
        _check_errcode(data)
    except KplRankingError as exc:
        detail = " ".join(f"{k}={v}" for k, v in (exc.detail or {}).items())
        return {"ok": False, "error": f"kpl_article: {exc.reason} {detail}".strip()}
    return {"ok": True, "payload": data}


def fetch_column_list(index: int = 0, st: int = 15) -> Dict[str, Any]:
    """栏目列表（真实调用仅运维路径，pytest 全 mock）。"""
    return _fetch(HOST_ARTICLE,
                  {"c": "ForumsMsgColumn", "a": "GetList",
                   "Index": str(int(index)), "st": str(int(st)), **_global_params()})


def fetch_column_articles(column_id: str, index: int = 0, st: int = 15,
                          pre_index: int = 0) -> Dict[str, Any]:
    """栏目文章列表（j00.H 基线：st=页大小、Index=页偏移、PreIndex=上一页）。"""
    return _fetch(HOST_ARTICLE,
                  {"c": "ForumsMsgColumn", "a": "GetInfo", "ColumnID": str(column_id),
                   "st": str(int(st)), "Index": str(int(index)),
                   "PreIndex": str(int(pre_index)), **_global_params()})


def fetch_article_detail(msg_id: str, tag: int = 1) -> Dict[str, Any]:
    """单篇正文（H5 ReqContent 合同：MsgID + Tag=1；非 VIP 走 ForumsMsgJX）。"""
    return _fetch(HOST_ARTICLE,
                  {"c": "ForumsMsgJX", "a": "GetInfo", "MsgID": str(msg_id),
                   "Tag": str(int(tag)), **_global_params()})


def strip_html(html: str | None) -> str:
    """正文 HTML → 纯文本（块级标签开闭均转换行、剔标签/脚本、合并连续空行；消费端匹配用）。"""
    s = re.sub(r"<(br|p|div|h[1-6]|li|tr)[^>]*>", "\n", str(html or ""), flags=re.I)
    s = re.sub(r"</(p|div|h[1-6]|li|tr)>", "\n", s, flags=re.I)
    s = re.sub(r"<script[^>]*>.*?</script>", " ", s, flags=re.I | re.S)
    s = re.sub(r"<style[^>]*>.*?</style>", " ", s, flags=re.I | re.S)
    s = re.sub(r"<[^>]+>", "", s)
    s = (s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<")
          .replace("&gt;", ">").replace("&quot;", '"'))
    s = re.sub(r"\n[ \t]+", "\n", re.sub(r"[ \t]+\n", "\n", s))
    return re.sub(r"\n{2,}", "\n", s).strip()


def _ctime_parts(create_time: Any) -> tuple[int, str, str]:
    try:
        epoch = int(str(create_time).strip())
    except (TypeError, ValueError):
        epoch = 0
    if epoch <= 0:
        return 0, "", ""
    dt = datetime.fromtimestamp(epoch, _TZ)
    return epoch, dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")


def _base_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """文章列表行/正文 Msg 的公共字段归一（原样透传为主，缺位不补 0）。"""
    epoch, cdate, chhmm = _ctime_parts(row.get("CreateTime"))
    stocks = row.get("Stock") if isinstance(row.get("Stock"), list) else []
    return {
        "msgId": str(row.get("ID") or ""),
        "title": str(row.get("Title") or "").strip(),
        "zhaiyao": str(row.get("ZhaiYao") or "").strip(),
        "msgType": row.get("MsgType"),
        "createTime": epoch or None,
        "ctimeDate": cdate,
        "ctimeHHMM": chhmm,
        "stocks": stocks,
    }


def parse_column_list(payload: Dict[str, Any]) -> Dict[str, Any]:
    """栏目列表响应 → {ok, columns:[{id,name,orders,focus,recommend,total}]}；形状异常结构化。"""
    rows = (payload or {}).get("List")
    if not isinstance(rows, list):
        return {"ok": False, "error": f"kpl_article: List 形状异常 {type(rows).__name__}",
                "columns": []}
    columns = []
    for r in rows:
        if not isinstance(r, dict) or not str(r.get("ID") or "").strip():
            continue
        columns.append({
            "id": str(r.get("ID")),
            "name": str(r.get("Name") or "").strip(),
            "orders": r.get("Orders"),
            "focus": r.get("Focus"),
            "recommend": r.get("Recommend"),
            "total": r.get("Total"),
        })
    return {"ok": True, "columns": columns}


def find_target_column(columns: list[dict]) -> dict | None:
    """按栏目名精确匹配【盘前机会早知道】；多个同名取 Orders 最小（App 排序首位，
    数值序——Orders 上游为串，两位数字典序会错排）。"""
    hits = [c for c in columns or [] if c.get("name") == TARGET_COLUMN_NAME]
    if not hits:
        return None

    def _order(c: dict) -> int:
        s = str(c.get("orders") or "").strip()
        return int(s) if s.isdigit() else 10 ** 9
    return sorted(hits, key=_order)[0]


def parse_column_articles(payload: Dict[str, Any]) -> Dict[str, Any]:
    """栏目文章列表响应 → {ok, items:[...], column}；缺 ID/标题/时间的残条剔除（不伪造）。"""
    rows = (payload or {}).get("List")
    if not isinstance(rows, list):
        return {"ok": False, "error": f"kpl_article: List 形状异常 {type(rows).__name__}",
                "items": [], "column": None}
    items = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        item = _base_row(r)
        if not item["msgId"] or not item["title"] or not item["createTime"]:
            continue
        items.append(item)
    base = (payload or {}).get("Base")
    column = {"id": str(base.get("ID") or ""), "name": str(base.get("Name") or "")} \
        if isinstance(base, dict) else None
    return {"ok": True, "items": items, "column": column}


def parse_article_detail(payload: Dict[str, Any]) -> Dict[str, Any]:
    """单篇正文响应 → {ok, article}；Msg 缺失/残条结构化不伪造。"""
    msg = (payload or {}).get("Msg")
    if not isinstance(msg, dict):
        return {"ok": False, "error": f"kpl_article: Msg 形状异常 {type(msg).__name__}",
                "article": None}
    article = _base_row(msg)
    if not article["msgId"] or not article["title"]:
        return {"ok": False, "error": "kpl_article: Msg 缺 ID/Title", "article": None}
    content_html = msg.get("Content")
    article["contentHtml"] = content_html if isinstance(content_html, str) else None
    article["contentText"] = strip_html(content_html) if content_html else None
    for key in ("BtnStr", "Column", "Author"):
        raw = msg.get(key)
        article[key] = raw if isinstance(raw, dict) else None
    img = msg.get("imgList")
    article["imgList"] = [str(x) for x in img if str(x or "").strip()] \
        if isinstance(img, list) else []
    return {"ok": True, "article": article}
