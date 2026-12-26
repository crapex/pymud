"""会话事件抽象：EventType + MudEvent（架构契约 §4.1 / §4.2）。"""
from __future__ import annotations

from collections.abc import Callable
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

    def materialize(self) -> "MudEvent":
        """已是实体事件，物化返回自身。"""
        return self


class LazyMudEvent:
    """延迟序列化的出站事件：发送前（或外部读取 raw_data 时）才计算 JSON。

    生产者只捕获类型 / 序号 / 产生时刻与一个 raw_data 工厂；无订阅者时
    工厂不会被调用（不会做无用序列化）。``materialize()`` 之后得到标准
    ``MudEvent``，结果会缓存，保证同一事件只序列化一次。
    """

    __slots__ = ("type", "timestamp", "seq", "_raw_data_factory", "_raw_data", "_materialized")

    def __init__(
        self,
        type: EventType,
        raw_data_factory: Callable[[], str],
        *,
        seq: int = -1,
        timestamp: datetime | None = None,
    ) -> None:
        self.type = type
        self.timestamp = timestamp or datetime.now(timezone.utc)
        self.seq = seq
        self._raw_data_factory = raw_data_factory
        self._raw_data: str | None = None
        self._materialized: MudEvent | None = None

    @property
    def raw_data(self) -> str:
        if self._raw_data is None:
            self._raw_data = self._raw_data_factory()
        return self._raw_data

    def materialize(self) -> MudEvent:
        if self._materialized is None:
            self._materialized = MudEvent(
                type=self.type,
                raw_data=self.raw_data,
                timestamp=self.timestamp,
                seq=self.seq,
            )
        return self._materialized

    def __repr__(self) -> str:
        state = "materialized" if self._raw_data is not None else "lazy"
        return f"LazyMudEvent(type={self.type.value!r}, seq={self.seq}, {state})"


MudEventLike = MudEvent | LazyMudEvent
