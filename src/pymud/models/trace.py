"""
与会话 Session 有关的 Event 相关的模型定义
 - Telnet / MUD 协议有关的 event
 - 用户输入的 event
 - 调用 session.info 等产生的 event
"""

from collections.abc import Callable
from functools import cached_property
import logging
import time
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, computed_field

from pymud.core.constants import PLAIN_TEXT_REGX
from pymud.extras import RingBuffer

logger = logging.getLogger(__name__)

class TracePayloadBase(BaseModel):
    model_config = ConfigDict(
        extra = "forbid",
        frozen = True
        )

class ConnectionOpened(TracePayloadBase):
    kind: Literal["connection_opened"] = "connection_opened"
    local_addr: str | None = None
    proxy: str | None = None

class ConnectionClosed(TracePayloadBase):
    kind: Literal["connection_closed"] = "connection_closed"
    reason: str | None = Field(default = None, description="closed reason, EOF, Timeout, or ClosedByUser")
    clean: bool = Field(default = False, description = "closed normally or with exception")

class ServerText(TracePayloadBase):
    "来自服务端的纯文本数据（带有ANSI）"
    kind: Literal["server_text"] = "server_text"
    raw: str = Field(..., description = "original server text decode from bytes")
    display: str | None = Field(default = None, description = "display text after trigger processing (width correction moved to frontend)")

    @computed_field
    @cached_property
    def plain(self) -> str:
        if self.display is not None:
            return PLAIN_TEXT_REGX.sub("", self.display)
        return PLAIN_TEXT_REGX.sub("", self.raw)

class ServerGMCP(TracePayloadBase):
    "来自服务端的GMCP协议的数据，尚未考虑好使用bytes还是str"
    kind: Literal["server_gmcp"] = "server_gmcp"
    name: str
    data: bytes | str

class ServerMSDP(TracePayloadBase):
    "来自服务端的MSDP协议的数据，尚未考虑好使用bytes还是str"
    kind: Literal["server_msdp"] = "server_msdp"
    name: str
    data: bytes | str

class ClientInput(TracePayloadBase):
    kind: Literal["client_input"] = "client_input"
    text: str
    submitted: bool = False

class InfoMessage(TracePayloadBase):
    kind: Literal["info"] = "info"
    caption: str
    message: str
    level: Literal["info", "warning", "error"] = "info"


class TelnetCommand(TracePayloadBase):
    kind: Literal["telnet_command"] = "telnet_command"
    command: int
    option: int | None = None
    data: bytes = b""


TracePayload = Annotated[
    ServerText | ServerGMCP | ServerMSDP | ClientInput | InfoMessage | TelnetCommand,
    Field(discriminator="kind"),
]

payload_adapter = TypeAdapter(TracePayload)


class Trace(BaseModel):
    model_config = ConfigDict(extra = "forbid", frozen = True)

    seq: int
    timestamp_ns: int = Field(default_factory = time.time_ns)
    version: int = 1
    payload: TracePayload

# 窄回调：只收 Trace，不认识 Event / WS
TracePublisher = Callable[[Trace], None]


class TraceHistory(RingBuffer[Trace]):
    def __init__(self, capacity, index_restore: int = 0, publisher: TracePublisher | None = None):
        # DB config
        # Read/Write from DB
        super().__init__(capacity)
        self._seq_index: int = index_restore
        self._publisher: TracePublisher | None = publisher

    def _makeTrace(self, payload: TracePayload) -> Trace:
        """分配 seq 并构造本次 Trace（此时尚未进入历史）。"""
        self._seq_index += 1
        return Trace(seq = self._seq_index, payload = payload)

    def _appendTrace(self, trace: Trace) -> None:
        """把已构造好的 Trace 落入历史环形缓冲。"""
        self.append(trace)

    def _publish(self, trace: Trace) -> None:
        """把本次 Trace 交给外部发布回调（无回调时为空操作）。"""
        if self._publisher is None:
            return
        try:
            self._publisher(trace)
        except Exception:
            logger.exception("trace 发布失败：seq=%s kind=%s", trace.seq, trace.payload.kind)

    def appendInfoMessage(self, caption: str, message: str, level: Literal["info", "warning", "error"] = "info"):
        payload = InfoMessage(caption = caption, message = message, level = level)
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    def appendServerText(self, raw: str, display: str | None = None):
        payload = ServerText(raw = raw, display = display)
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    def appendServerGMCP(self, name: str, data: str):
        payload = ServerGMCP(name = name, data = data)
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    def appendClientInput(self, text):
        payload = ClientInput(text = text, submitted = True)
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    @property
    def seq_range(self) -> tuple[int, int] | None:
        """(最旧 seq, 最新 seq)；空历史返回 None。"""
        if self._size == 0:
            return None
        return (self[0].seq, self[-1].seq)

    def traces_since(self, seq: int) -> list[Trace]:
        """seq 之后（不含）的全部 Trace，从旧到新。"""
        return [trace for trace in self if trace.seq > seq]
    