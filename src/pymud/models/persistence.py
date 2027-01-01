"""会话事件回查端点的响应模型。"""
from __future__ import annotations

from typing import Any, Dict, List

from pydantic import BaseModel, Field


class EventItem(BaseModel):
    """单条回查事件（payload 已从 JSON 字符串还原为对象）。"""

    seq: int = Field(..., description="会话内 Trace 序号")
    ts: str = Field(..., description="事件产生时刻（UTC ISO8601）")
    kind: str = Field(..., description="Trace 载荷 kind")
    payload: Dict[str, Any] = Field(default_factory=dict, description="Trace 载荷内容")


class PersistedSessionInfo(BaseModel):
    """已持久化会话库的一项概况（``GET /api/v1/pymud/sessions/persisted``）。"""

    name: str = Field(..., description="会话名（取库内 meta.session_name，缺失时回落目录名）")
    rows: int = Field(0, description="traces 表行数")
    logger_rows: int = Field(0, description="logger_logs 表行数")
    first_ts: str | None = Field(None, description="最早事件时间（UTC ISO8601）")
    last_ts: str | None = Field(None, description="最晚事件时间（UTC ISO8601）")
    size_bytes: int = Field(0, description="会话库文件大小（字节）")
    created_at: str | None = Field(None, description="库创建时间（meta.created_at）")
    error: str | None = Field(None, description="该库不可读时的错误说明")


class EventsResponse(BaseModel):
    """``GET /api/v1/session/{name}/events`` 的响应数据。"""

    persistence: bool = Field(..., description="该会话是否启用了持久化并命中会话库")
    items: List[EventItem] = Field(default_factory=list, description="事件列表")
    total: int = Field(0, description="满足筛选条件的总条数")
    limit: int = Field(500, description="本次请求的分页大小")
    offset: int = Field(0, description="本次请求的偏移量")
    has_more: bool = Field(False, description="按当前顺序后面是否还有更多条目")


class LoggerLogIndexItem(BaseModel):
    """Logger 日志索引项（按 logger + run 聚合）。"""

    logger: str = Field(..., description="记录器名称")
    run: str = Field("", description="批次标签；a/w 模式为空")
    rows: int = Field(0, description="记录条数")
    first_ts: str | None = Field(None, description="最早时间（UTC ISO8601）")
    last_ts: str | None = Field(None, description="最晚时间（UTC ISO8601）")


class LoggerLogsResponse(BaseModel):
    """``GET /api/v1/session/{name}/logger_logs`` 的响应数据。"""

    persistence: bool = Field(..., description="该会话是否启用了持久化并命中会话库")
    items: List[EventItem] = Field(default_factory=list, description="日志项（kind=logger_log）")
    total: int = Field(0, description="满足筛选条件的总条数")
    limit: int = Field(500, description="本次请求的分页大小")
    offset: int = Field(0, description="本次请求的偏移量")
    has_more: bool = Field(False, description="按当前顺序后面是否还有更多条目")
