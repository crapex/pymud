"""会话事件抽象：EventType + MudEvent（架构契约 §4.1 / §4.2）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


class EventType(str, Enum):
    """会话事件类型（§4.2，v0.1 只实现三个方向）。

    继承 ``str``，便于直接落 WS 帧 / JSON 序列化。
    ``protocol_event`` / ``trigger_fired`` 等未来扩展位当前不实现。
    """

    # SERVER_LINE = "server_line"
    # CLIENT_INPUT = "client_input"
    # SCRIPT_OUTPUT = "script_output"

    SESSION_DATA  = "session_data"  # 由服务端发往客户端的会话数据（WS 帧 / JSON）
    SESSION_TEXT  = "session_text"  # 由服务端发往客户端的会话文本（WS 帧 / JSON）
    SESSION_VIEW  = "session_view"  # 一次性视图内容：进终端，但不进 trace、不占 seq、不被补发重放
    SESSION_IMAGE = "session_image" # 由服务端发往客户端的会话图片（WS 帧 / base64）
    APP_MESSAGE   = "app_message"   # 由应用层发往客户端的消息（WS 帧 / JSON）
    APP_CONTROL   = "app_control"   # 由应用层发往客户端的控制指令（WS 帧 / JSON）


@dataclass(slots=True)
class MudEvent:
    """统一事件抽象（§4.1）：timestamp / type / raw_data 三要素。"""

    type: EventType
    # 事件原始数据（由 Trace payload 序列化生成），可直接落 WS 帧 / JSON 反序列化
    raw_data: str
    # 事件产生时刻（UTC），默认取构造时刻——不是入队/消费时刻
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    # SESSION_TEXT = Trace 序号（会话内单调递增）；其它类型 = -1
    seq: int = -1
