"""REST 只读连接列表的响应模型。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ConnectionInfo(BaseModel):
    """一个活跃 WebSocket 客户端连接的只读快照。"""

    id: str
    ip: str = ""
    scope: Literal["loopback", "private", "global", "link_local", "unknown"] = "unknown"
    is_local: bool = False
    user: str | None = None
    connected_at: str = ""
    connected_seconds: int = 0
    subscribed_sessions: list[str] = Field(default_factory=list)
    user_agent: str = ""
    origin: str = ""


class ConnectionListResponse(BaseModel):
    """连接列表现状（只读端点响应）。"""

    total: int
    connections: list[ConnectionInfo] = Field(default_factory=list)
