# -*- coding: utf-8 -*-
"""板块读数层模式开关：legacy（各链自有成员口径）| master（主数据统一成员）。

单一开关控制整条读数层（名字解析、成员、主归属、事件桶），默认 legacy 与既有
行为逐字一致；回退 = 改环境变量 + 重启。读取失败按 legacy 处理（不因配置异常
阻断读口主链）。
"""
from __future__ import annotations

from typing import Any


def master_mode(settings: Any = None) -> bool:
    """当前是否 master 模式（settings 缺省取进程单例）。"""
    try:
        if settings is None:
            from backend.core.settings import get_settings
            settings = get_settings()
        return str(getattr(settings, "sector_master_mode", "legacy") or "").strip().lower() == "master"
    except Exception:  # noqa: BLE001 — 配置不可得按 legacy，不阻断主链
        return False
