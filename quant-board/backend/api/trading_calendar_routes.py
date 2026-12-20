# -*- coding: utf-8 -*-
"""上交所交易日历读口（relay_page 顶栏日期分页依赖：节假日=非交易日，页面=单日档）。

- GET /api/hotlist-jev/trading-calendar：休市日集合 + 抓取时间；源不可用
  ok:false + degraded（fail-visible，前端降级周末判定，不伪造日历）。
纯读；外部源适配与缓存见 market_proxy/tdx_calendar（单日历单源，不做后端侧
交易日判定，判定语义在前端 isTradingDay）。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from backend.market_proxy.tdx_calendar import sse_holidays

router = APIRouter(prefix="/api/hotlist-jev", tags=["hotlist-jev"])


@router.get("/trading-calendar")
def get_trading_calendar() -> Any:
    data = sse_holidays()
    if data is None:
        return JSONResponse(status_code=200, content={
            "ok": False, "degraded": True, "reason": "tdx_holiday_unavailable"})
    return {"ok": True, "source": "tdx_sse_holiday", **data}
