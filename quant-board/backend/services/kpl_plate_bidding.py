# -*- coding: utf-8 -*-
"""KPL 板块竞价 HTTP 直连数据层（App 板块竞价页 PC 复刻，纯读口不落库）。

端点合同（2026-11-25 逆向自反编译源码，.tmp_review/main_src）：
- 三段异动列表：PlateBiddingChangeFragment + PlateBiddingChangePresenterImpl
  → POST ``c=StockBidYiDong&a=GetBKJJ_W36``（实时走 API_HQ=apphq 域；带 Day 走
  API_HISTORY=apphis 域）；响应 ``{List1, List2, List3, Day, State, errcode}``；
  List1=今日新增竞价异动、List2=昨日爆发板块延续异动、List3=其他异动板块；
  行=字符串数组：``[0]板块ID [1]板块名 [2]竞价爆量 [3]异动金额(元) [4]昨日强度
  [5]主力净额(元,可负)``（列位=PlateChangeStockListAdapter 硬编码 + App 同屏）。
  空段文案为客户端计算：当日 9:00-9:27 且三段全空 →「竞价异动数据计算中」，
  否则「暂无数据」（dg0.S 同款）。
- 板块竞价个股：PlateBiddingActivity + PlateBiddingPresenterImpl
  → POST ``c=StockBidYiDong&a=GetBKJJBL``，参数 ``StockID/filter/Type/Order/
  Isst/IsLB/IsZT/Index/STAT_SDK_TYPE``（STAT_SDK_TYPE=页大小，App 翻页/可见窗
  重请求两处同款，ox0.Y2 + Presenter.U）；响应 ``{List, Day, State, errcode}``，
  行=字符串数组：``[0]代码 [1]名称 [3]实时涨幅% [4]竞价量比 [5]竞价金额(元)
  [6]竞价涨幅% [7]竞价净额 [8]竞价换手 [9]实际流通 [10]所属板块 [11]labelType
  [12]板块标签串 [13]连板天数``（列位=资产 PlateBiddingDynamicQuota arrayPosition）。
  filter：0=全部、1=大于100万、2=大于300万、3=大于800万；Type=排序列 serverType
  （1竞价量比/2实际流通/3竞价金额/4竞价涨幅/5竞价净额/6实时涨幅/7竞价换手/10所属板块）；
  Order：App 表头点击切换 0/1，基线 1；Isst/IsLB/IsZT：App 基线 1/0/0。
  State=0 为上游 VIP 锁（App 置模糊名单+解锁蒙层），PC 端如实透出不伪装。
  上游无个股历史归档（apphis+Day 实测任意历史日空 List），历史回放走自建日档
  kpl_plate_bidding_stocks（kpl_plate_bidding_archiver.py：archive-on-read +
  交易日 09:26 扫盘/09:36 补漏，缺档回退上游如实标注）。
- 全局参数五件套（DeviceID/apiv/PhoneOSNew/VerSion/Red）+ 凭据（UserID/Token）
  走 ``mapping_refresh.KPL_APP_BASE_PARAMS`` 公共出口，仅进请求参数不入库不落日志。

频控预算（红线 10，App 源码证据）：App 两页均为 MVPTimerTask 页面可见期 3s 定时
重请求（BaseTimerTaskFragment 默认 3000ms；滚动暂停/静止恢复）。PC 复刻：后端
TTL 缓存（实时 3s/历史 30s）兜前端轮询，上游实际速率 ≤1 发/3s/端点；全局单发
间隔 ≥2s（kpl_ranking_service 同款纪律）；历史模式一次性拉取不轮询。
pytest 全 mock HTTP，不发真实请求。
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

from backend.services.theme.mapping_refresh import KPL_APP_BASE_PARAMS

_LOG = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 15
_MIN_INTERVAL_SECONDS = 2.0  # 单发间隔纪律（禁连发，kpl_ranking_service 同款）
_REALTIME_TTL_SECONDS = 3.0  # App 页面 3s 重请求同款节奏
_HISTORY_TTL_SECONDS = 30.0

_HOST_REALTIME = "https://apphq.longhuvip.com/w1/api/index.php"
_HOST_HISTORY = "https://apphis.longhuvip.com/w1/api/index.php"
_UA = "Dalvik/2.1.0 (Linux; U; Android 9; HPB-AN00 Build/PQ3A.190605.003)"

_SECTION_DEFS = [
    ("today_new", "List1", "今日新增竞价异动"),
    ("yesterday_burst", "List2", "昨日爆发板块延续异动"),
    ("other", "List3", "其他异动板块"),
]
_STOCK_SERVER_TYPES = {1, 2, 3, 4, 5, 6, 7, 10}  # 资产 PlateBiddingDynamicQuota serverType 全集
_STOCK_COUNT_MAX = 200  # 面帽护栏（App 翻页 20/页；PC 首屏放宽，上限防失控）
_STOCK_INDEX_MAX = 2000  # Index 翻页偏移上界（App 同位参数无上界，PC 设面帽防失控）
STOCK_COUNT_DEFAULT = 30  # 对外公开：路由层 count 默认值取此常量
_ALLOWED_FLAG_VALUES = (0, 1)  # Isst/IsLB/IsZT 开关位白名单

_lock = threading.Lock()
_last_request_at = 0.0
_cache: Dict[str, tuple] = {}  # key -> (expires_at, payload)


class KplPlateBiddingError(RuntimeError):
    """结构化业务错误：errcode≠0 / 上游不可达（fail-visible）。"""

    def __init__(self, reason: str, **detail: Any):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail

    def to_payload(self) -> Dict[str, Any]:
        return {"ok": False, "degraded": True, "reason": self.reason, **self.detail}


# ── HTTP 层（测试 mock 点） ─────────────────────────────────────────────────

def _post_form(url: str, params: Dict[str, Any], ua: str = _UA) -> dict:
    """POST form + JSON 解析；HTTP 层异常抛 KplPlateBiddingError（结构化）。"""
    global _last_request_at
    with _lock:
        wait = _MIN_INTERVAL_SECONDS - (time.time() - _last_request_at)
        if wait > 0:
            time.sleep(wait)
        _last_request_at = time.time()
    body = urlencode(params).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"User-Agent": ua,
                 "Content-Type": "application/x-www-form-urlencoded; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise KplPlateBiddingError(f"upstream_http_{exc.code}", url=url) from exc
    except Exception as exc:
        raise KplPlateBiddingError(f"upstream_unreachable: {type(exc).__name__}: {exc}", url=url) from exc


def _cached(key: str) -> Optional[Dict[str, Any]]:
    hit = _cache.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    return None


def _store(key: str, payload: Dict[str, Any], ttl: float) -> None:
    _cache[key] = (time.time() + ttl, payload)


def _base_params() -> Dict[str, Any]:
    """五件套 + 凭据（App HttpUtils 全局参数 + mo0.e；公共出口，禁另拷）。"""
    return {
        "apiv": "w48", "VerSion": "6.3.20.2", "PhoneOSNew": 1, "Red": 0,
        "DeviceID": KPL_APP_BASE_PARAMS["DeviceID"],
        "UserID": KPL_APP_BASE_PARAMS["UserID"],
        "Token": KPL_APP_BASE_PARAMS["Token"],
    }


def _check_errcode(data: dict) -> None:
    errcode = str(data.get("errcode", "0"))
    if errcode != "0":
        raise KplPlateBiddingError("upstream_errcode", errcode=errcode, msg=data.get("msg"))


def _parse_state(data: dict) -> Optional[int]:
    """State 缺失/空=未知（None，不判 VIP 锁）；非数值=结构化错误（不裸 500）。"""
    raw = data.get("State")
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        raise KplPlateBiddingError("invalid_state", state=raw) from None


def _maybe_num(v: Any) -> Any:
    """可转 float 的转 float，不可转原样字符串保留（fail-visible，不猜换算）。"""
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return v


# ── 解析（纯函数） ──────────────────────────────────────────────────────────

def parse_change_row(row: List[Any]) -> Dict[str, Any]:
    """三段异动行：[0]板块ID [1]名称 [2]竞价爆量 [3]异动金额 [5]主力净额。"""
    return {
        "plate_id": str(row[0] or ""),
        "name": str(row[1] or ""),
        "bid_burst": row[2] if len(row) > 2 else None,          # 原样（如「4倍」）
        "change_amount": _maybe_num(row[3]) if len(row) > 3 else None,
        "prev_strength": _maybe_num(row[4]) if len(row) > 4 else None,
        "main_net": _maybe_num(row[5]) if len(row) > 5 else None,
        "raw": [str(x) for x in row],
    }


def parse_stock_row(row: List[Any]) -> Dict[str, Any]:
    """板块竞价个股行（列位=资产 PlateBiddingDynamicQuota arrayPosition）。"""
    return {
        "stock_id": str(row[0] or ""),
        "name": str(row[1] or ""),
        "pct": _maybe_num(row[3]) if len(row) > 3 else None,                # 实时涨幅%
        "bid_ratio": _maybe_num(row[4]) if len(row) > 4 else None,          # 竞价量比
        "bid_amount": _maybe_num(row[5]) if len(row) > 5 else None,         # 竞价金额(元)
        "bid_pct": _maybe_num(row[6]) if len(row) > 6 else None,            # 竞价涨幅%
        "bid_net": _maybe_num(row[7]) if len(row) > 7 else None,            # 竞价净额
        "bid_turnover": _maybe_num(row[8]) if len(row) > 8 else None,       # 竞价换手%
        "real_float": _maybe_num(row[9]) if len(row) > 9 else None,         # 实际流通
        "plate": str(row[10] or "") if len(row) > 10 else "",               # 所属板块
        "label_type": _maybe_num(row[11]) if len(row) > 11 else None,       # ≠0=融资标
        "gang_name": str(row[12] or "") if len(row) > 12 else "",           # 基金/北向等标签串
        "boards": str(row[13] or "") if len(row) > 13 else "",              # 连板天数
        "raw": [str(x) for x in row],
    }


def _empty_message(day: str, now: Optional[float] = None) -> str:
    """空段文案（dg0.S 同款）：当日 9:00-9:27 三段全空=竞价异动数据计算中。"""
    import datetime as _dt
    t = _dt.datetime.fromtimestamp(now if now is not None else time.time(),
                                   tz=_dt.timezone(_dt.timedelta(hours=8)))
    if day and t.hour == 9 and t.minute <= 27 and t.strftime("%Y-%m-%d") == day:
        return "竞价异动数据计算中"
    return "暂无数据"


def parse_change_payload(data: dict, now: Optional[float] = None) -> Dict[str, Any]:
    """GetBKJJ_W36 响应 → 三段结构化载荷（空段文案客户端计算，dg0.S 同款）。"""
    day = str(data.get("Day") or "")
    state = _parse_state(data)
    sections: List[Dict[str, Any]] = []
    empty = _empty_message(day, now)
    for key, list_key, title in _SECTION_DEFS:
        rows = data.get(list_key) or []
        items = [parse_change_row(r) for r in rows if isinstance(r, (list, tuple)) and r]
        sections.append({"key": key, "title": title, "empty": empty if not items else "",
                         "items": items})
    return {"ok": True, "day": day, "state": state, "sections": sections}


def parse_stock_payload(data: dict, plate_id: str) -> Dict[str, Any]:
    """GetBKJJBL 响应 → 个股载荷（State=0 为 VIP 锁；State 未知不判锁）。"""
    day = str(data.get("Day") or "")
    state = _parse_state(data)
    rows = data.get("List") or []
    items = [parse_stock_row(r) for r in rows if isinstance(r, (list, tuple)) and r]
    return {"ok": True, "plate_id": plate_id, "day": day, "state": state,
            "items": items, "vip_locked": state == 0}


# ── 读口 ────────────────────────────────────────────────────────────────────

def get_plate_bidding_change(date: str = "") -> Dict[str, Any]:
    """三段板块竞价异动（date 空=实时 apphq；date=YYYY-MM-DD 历史 apphis+Day）。"""
    mode = "history" if date else "realtime"
    key = f"pb_change:{date or 'rt'}"
    cached = _cached(key)
    if cached is not None:
        return cached
    params: Dict[str, Any] = {"a": "GetBKJJ_W36", "c": "StockBidYiDong", **_base_params()}
    if date:
        params["Day"] = date
    data = _post_form(_HOST_HISTORY if date else _HOST_REALTIME, params)
    _check_errcode(data)
    payload = parse_change_payload(data)
    payload["mode"] = mode
    # 空 payload 不缓存（同族先例纪律）：errcode=0+全空=限频窗口/数据未生成的瞬时态，
    # 缓存会把瞬时空态钉住（历史 30s）；「计算中」窗口由前端文案承载，不靠缓存
    if any(s["items"] for s in payload["sections"]):
        _store(key, payload, _HISTORY_TTL_SECONDS if date else _REALTIME_TTL_SECONDS)
    return payload


def _archive_read(plate_id: str, day: str, filter_: int, type_: int, order: int,
                  index: int, count: int) -> Optional[Dict[str, Any]]:
    """历史日读档（上游 GetBKJJBL 无历史归档，实测任意历史日空 List）；缺档回 None。"""
    try:
        from backend.data.repositories.repository_factory import (
            get_runtime_mongodb_database)
        from backend.services.kpl_plate_bidding_archiver import (
            _apply_archive_query, load_stock_day)
        row = load_stock_day(get_runtime_mongodb_database(), day, plate_id)
    except Exception:
        return None
    if not row:
        return None
    items = _apply_archive_query(row.get("items") or [], filter_, type_,
                                 order, index, count)
    return {"ok": True, "plate_id": plate_id, "day": day,
            "state": row.get("state"), "vip_locked": row.get("state") == 0,
            "items": items, "source": "archive",
            "archived_at": row.get("last_ts"),
            "archive_filter": row.get("filter"), "archive_fetched_at": row.get("first_ts")}


def _archive_write(plate_id: str, payload: Dict[str, Any]) -> None:
    """实时读成功即归档（archive-on-read，页面被浏览的板块随轮询刷新）；
    归档失败只记日志不阻断读路（历史回放缺档在读侧如实标注，fail-visible）。"""
    try:
        from backend.data.repositories.repository_factory import (
            get_runtime_mongodb_database)
        from backend.services.kpl_plate_bidding_archiver import archive_stock_snapshot
        day = payload.get("day") or time.strftime("%Y-%m-%d")
        if day and payload.get("items"):
            archive_stock_snapshot(get_runtime_mongodb_database(), day,
                                   plate_id, payload)
    except Exception as exc:
        _LOG.warning("plate_bidding archive write failed plate=%s: %s", plate_id, exc)


def get_plate_bidding_stocks(plate_id: str, date: str = "", filter_: int = 1,
                             type_: int = 1, order: int = 1, index: int = 0,
                             count: int = STOCK_COUNT_DEFAULT,
                             isst: int = 1, is_lb: int = 0, is_zt: int = 0) -> Dict[str, Any]:
    """板块竞价个股（App GetBKJJBL 同款参数；date 空=实时，带 date=历史）。"""
    if not plate_id:
        raise KplPlateBiddingError("missing_plate")
    if filter_ not in (0, 1, 2, 3):
        raise KplPlateBiddingError("invalid_filter")
    if type_ not in _STOCK_SERVER_TYPES:
        raise KplPlateBiddingError("invalid_type", type_=type_)
    if order not in (0, 1):
        raise KplPlateBiddingError("invalid_order")
    if index < 0 or index > _STOCK_INDEX_MAX:
        raise KplPlateBiddingError("invalid_index", index=index, max=_STOCK_INDEX_MAX)
    if count < 1 or count > _STOCK_COUNT_MAX:
        raise KplPlateBiddingError("invalid_count", count=count, max=_STOCK_COUNT_MAX)
    if isst not in _ALLOWED_FLAG_VALUES or is_lb not in _ALLOWED_FLAG_VALUES \
            or is_zt not in _ALLOWED_FLAG_VALUES:
        raise KplPlateBiddingError("invalid_flag")
    key = (f"pb_stocks:{plate_id}:{date or 'rt'}:{filter_}:{type_}:{order}:"
           f"{index}:{count}:{isst}:{is_lb}:{is_zt}")
    cached = _cached(key)
    if cached is not None:
        return cached
    if date:
        archived = _archive_read(plate_id, date, filter_, type_, order, index, count)
        if archived is not None:
            archived.update({"filter": filter_, "type": type_, "order": order,
                             "index": index, "count": count})
            return archived
    params: Dict[str, Any] = {"a": "GetBKJJBL", "c": "StockBidYiDong",
                              "StockID": plate_id,
                              "filter": filter_, "Type": type_, "Order": order,
                              "Isst": isst, "IsLB": is_lb, "IsZT": is_zt,
                              "Index": index, "STAT_SDK_TYPE": count,
                              **_base_params()}
    if date:
        params["Day"] = date
    data = _post_form(_HOST_HISTORY if date else _HOST_REALTIME, params)
    _check_errcode(data)
    payload = parse_stock_payload(data, plate_id)
    payload.update({"filter": filter_, "type": type_, "order": order,
                    "index": index, "count": count})
    if not date:
        payload["source"] = "upstream"
        # 空 List 不缓存：同空 payload 纪律，瞬时态不被 TTL 钉住
        if payload["items"]:
            _store(key, payload, _REALTIME_TTL_SECONDS)
            _archive_write(plate_id, payload)
    else:
        payload["source"] = "upstream"  # 历史回源空 List=上游无归档（实测），如实透出
        if payload["items"]:
            _store(key, payload, _HISTORY_TTL_SECONDS)
    return payload
