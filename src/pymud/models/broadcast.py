"""APP_MESSAGE 广播历史：app.db ORM 模型、记录结构与查询响应模型。"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from sqlalchemy import BigInteger, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app_framework.persistence.models import Base


class BroadcastMessage(Base):
    """广播消息历史表（app.db；所有 APP_MESSAGE 无论是否在线都会写入）。"""

    __tablename__ = "broadcast_messages"
    __table_args__ = (
        Index("ix_broadcast_messages_created", "created_at_ns"),
        Index("ix_broadcast_messages_session_created", "session_name", "created_at_ns"),
        Index("ix_broadcast_messages_panel_created", "panel", "created_at_ns"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at_ns: Mapped[int] = mapped_column(BigInteger, default=0)
    timestamp: Mapped[str] = mapped_column(String(64), default="")
    session_name: Mapped[str] = mapped_column(String(255), default="")
    panel: Mapped[str] = mapped_column(String(255), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    # 图片字段以 JSON 保存（可能是字符串或字符串列表）
    img_json: Mapped[str] = mapped_column(Text, default='""')
    payload_json: Mapped[str] = mapped_column(Text, default="{}")


@dataclass(slots=True)
class BroadcastHistoryRecord:
    """写入广播历史所需的最小记录（与 WS/缓存解耦）。"""

    message_id: str
    created_at_ns: int
    timestamp: str
    session_name: str
    panel: str
    text: str
    img_json: str
    payload_json: str


class BroadcastHistoryItem(BaseModel):
    """单条广播历史（API 响应）。"""

    id: int
    message_id: str
    timestamp: str
    session: str
    panel: str
    text: str
    img: Any = ""


class BroadcastHistoryPage(BaseModel):
    """广播历史分页响应。"""

    items: list[BroadcastHistoryItem]
    total: int = 0
    has_more: bool = False
    next_before_id: int | None = None


def decode_img(img_json: str) -> Any:
    """把数据库中的 img JSON 还原为原字段值。"""
    try:
        return json.loads(img_json) if img_json else ""
    except Exception:
        return img_json
