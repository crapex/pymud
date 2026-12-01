"""日志子包：默认日志配置、可选落库、日志查询 Provider。"""
from __future__ import annotations

from app_framework.logs.models import LogBase, LogEntry
from app_framework.logs.routers import LogsProvider
from app_framework.logs.setup import setup_logging
from app_framework.logs.store import LogStore, get_log_session

__all__ = [
    "LogBase",
    "LogEntry",
    "LogStore",
    "LogsProvider",
    "get_log_session",
    "setup_logging",
]