"""
与会话 Session 有关的 Event 相关的模型定义
 - Telnet / MUD 协议有关的 event
 - 用户输入的 event
 - 调用 session.info 等产生的 event
"""

from collections.abc import Callable, Mapping
from functools import cached_property
import json
import logging
import time
from typing import Annotated, Any, Literal
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, computed_field

from pymud.constants import PLAIN_TEXT_REGX
from pymud.extras import RingBuffer
from pymud.extras.observable import MISSING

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

class Link(TracePayloadBase):
    """统一链接对象（command / url 两族，kind 为开放枚举）。"""

    kind: Literal["command", "url"]
    command: str | None = None
    url: str | None = None


class Segment(TracePayloadBase):
    """一段显示文本，可选挂一个链接（D3）。"""

    text: str
    link: Link | None = None


class TriggeredInfo(TracePayloadBase):
    """一次触发命中的快照：触发器 id / 捕获的通配组 / 所属分组 / 匹配模式。

    group 与 patterns 是**触发那一刻**的快照（触发器事后可能被改或被移除）。
    """

    id: str = Field(..., description = "触发器 id")
    wildcards: list[str | None] = Field(default_factory = list, description = "本次匹配捕获的通配组；可选组未匹配时为 null，无捕获时为空列表")
    group: str = Field(default = "", description = "触发器所属分组（触发时刻的快照），无分组时为空串")
    patterns: str | list[str] | tuple[str] = Field(default = "", description = "触发器的匹配模式（触发时刻的快照）")

class ServerText(TracePayloadBase):
    "来自服务端的纯文本数据（带有ANSI）"
    kind: Literal["server_text"] = "server_text"
    raw: str = Field(..., description = "original server text decode from bytes")
    display: str | None = Field(default = None, description = "display text after trigger processing (width correction moved to frontend)")
    # segments 为权威来源（D12）；display 由 segments 拼回。无链接时为 None，兼容旧客户端。
    segments: list[Segment] | None = Field(default = None, description = "链接分段；存在时为权威，display 由其拼回")
    # 本行实际命中的触发器（顺序 = 优先级顺序）；未命中任何触发器时为空列表。
    triggered: list[TriggeredInfo] = Field(default_factory = list, description = "本行命中的触发器快照，顺序 = 触发器优先级顺序")

    @computed_field
    @cached_property
    def plain(self) -> str:
        if self.segments:
            text = "".join(seg.text for seg in self.segments)
            return PLAIN_TEXT_REGX.sub("", text)
        if self.display is not None:
            return PLAIN_TEXT_REGX.sub("", self.display)
        return PLAIN_TEXT_REGX.sub("", self.raw)

class ServerGMCP(TracePayloadBase):
    "来自服务端的GMCP协议的数据，尚未考虑好使用bytes还是str"
    kind: Literal["server_gmcp"] = "server_gmcp"
    name: str
    data: bytes | str

class ServerMSDP(TracePayloadBase):
    """一条 MSDP 子协商（= 一条命令）的全部数据。

    协议层把一次子协商里的**全部** VAR/VAL 合成一个组合对象，这里原样记录：
    键是变量名，值是解析后的值（文本 / 数组 / 表）。
    """

    kind: Literal["server_msdp"] = "server_msdp"
    data: dict[str, Any] = Field(default_factory=dict, description="本次命令的全部 VAR/VAL")


class ServerMSSP(TracePayloadBase):
    """一条 MSSP 子协商（服务器状态）的全部数据。

    与 :class:`ServerMSDP` 同形：一次子协商 = 一个组合对象 = 一条 Trace。
    """

    kind: Literal["server_mssp"] = "server_mssp"
    data: dict[str, Any] = Field(default_factory=dict, description="本次子协商的全部状态项")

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


def jsonable(value: Any) -> Any:
    """把任意变量值转成可 JSON 序列化的形式。

    Trace payload 必须能 ``model_dump_json()``（WS 推送 / 补发重放都依赖它）。
    变量值**原样记录**，但不可序列化的值（含不可序列化元素的容器）整体降级为
    ``repr`` —— 命中记录不能因为值奇怪而写不进 Trace。
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value

    if value is MISSING:
        return repr(MISSING)  # "<MISSING>"：原先不存在 / 已被删除

    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return repr(value)

    return value


class WatcherFired(TracePayloadBase):
    """一次**条件命中**的快照（watcher 进 Trace 的唯一 payload）。

    只记命中，不记变量变化：变量变化是高频事件，与 MUD 文本共享 ring buffer 容量
    会把终端历史挤掉。是否产生由 ``client.trace_watchers`` 控制（默认关）。

    值字段（``old_value`` / ``new_value`` / ``delta`` / ``values``）经 :func:`jsonable`
    处理：可序列化时原样记录，否则降级为 ``repr``；「不存在」统一表示为 ``"<MISSING>"``。
    """

    kind: Literal["watcher_fired"] = "watcher_fired"
    watcher_id: str = Field(..., description = "命中的 watcher id")
    group: str = Field(default = "", description = "watcher 所属分组（命中时刻的快照）")
    condition: str = Field(..., description = "条件对象的 repr")
    policy: str = Field(default = "", description = "触发策略：EDGE / RISING / FALLING / ANY")
    key: str = Field(..., description = "引发本次命中的变量名")
    change: str = Field(..., description = "变化性质：set / delete / nested")
    direction: str = Field(default = "none", description = "数值方向：up / down / none")
    delta: Any = Field(default = None, description = "数值变化量；不可比较时为 None")
    old_value: Any = Field(default = None, description = "旧值；原先不存在时为 <MISSING>")
    new_value: Any = Field(default = None, description = "新值；删除时为 <MISSING>")
    values: dict[str, Any] = Field(default_factory = dict, description = "条件涉及变量的当前值快照")


TracePayload = Annotated[
    ServerText
    | ServerGMCP
    | ServerMSDP
    | ServerMSSP
    | ClientInput
    | InfoMessage
    | TelnetCommand
    | WatcherFired
    | ConnectionOpened
    | ConnectionClosed,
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
        # 兜底转字符串：调用方（如命令解析失败的告警）可能直接传异常对象，
        # 而 InfoMessage.message 是 str 字段——不转就会抛 ValidationError，
        # 把「一条提示」升级成「整条命令链路崩掉」。
        payload = InfoMessage(caption = str(caption), message = str(message), level = level)
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    def appendServerText(self, raw: str, display: str | None = None, segments: list[Segment] | None = None,
                         triggered: list[TriggeredInfo] | None = None):
        # segments 为权威：存在时 display 由其拼回（D12），保证两者一致。
        if segments:
            coerced = []
            for seg in segments:
                if isinstance(seg, Segment):
                    coerced.append(seg)
                elif isinstance(seg, dict):
                    coerced.append(Segment.model_validate(seg))
                else:
                    coerced.append(Segment.model_validate(seg, from_attributes=True))
            segments = coerced
            display = "".join(seg.text for seg in segments)
        payload = ServerText(raw = raw, display = display, segments = segments, triggered = triggered or [])
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    def appendServerGMCP(self, name: str, data: str):
        payload = ServerGMCP(name = name, data = data)
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    def appendServerMSDP(self, data: Mapping[str, Any]):
        """追加一条 MSDP 记录：整条子协商的组合对象（一条命令 = 一条 Trace）。

        值经 :func:`jsonable` 处理：可序列化时原样记录，否则降级为 ``repr``。
        """
        payload = ServerMSDP(data = {name: jsonable(value) for name, value in (data or {}).items()})
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    def appendServerMSSP(self, data: Mapping[str, Any]):
        """追加一条 MSSP 记录：整条子协商的服务器状态组合对象。"""
        payload = ServerMSSP(data = {name: jsonable(value) for name, value in (data or {}).items()})
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    def appendClientInput(self, text):
        payload = ClientInput(text = text, submitted = True)
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    def appendWatcherFired(
        self,
        *,
        watcher_id: str,
        group: str,
        condition: str,
        policy: str,
        key: str,
        change: str,
        direction: str = "none",
        delta: Any = None,
        old_value: Any = None,
        new_value: Any = None,
        values: dict[str, Any] | None = None,
    ):
        """追加一条条件命中记录（占 seq、进 ring buffer、可被补发重放）。

        值字段经 :func:`jsonable` 处理：可序列化时原样记录，否则降级为 ``repr``。
        """
        payload = WatcherFired(
            watcher_id = watcher_id,
            group = group,
            condition = condition,
            policy = policy,
            key = key,
            change = change,
            direction = direction,
            delta = jsonable(delta),
            old_value = jsonable(old_value),
            new_value = jsonable(new_value),
            values = {name: jsonable(value) for name, value in (values or {}).items()},
        )
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    def appendConnectionOpened(
        self,
        *,
        local_addr: str | None = None,
        proxy: str | None = None,
    ) -> None:
        """记录一次连接建立（回放时显示为连接行，实时终端不显示）。"""
        payload = ConnectionOpened(local_addr = local_addr, proxy = proxy)
        trace = self._makeTrace(payload)
        self._publish(trace)
        self._appendTrace(trace)

    def appendConnectionClosed(
        self,
        *,
        reason: str | None = None,
        clean: bool = False,
    ) -> None:
        """记录一次连接断开（回放时显示为断开行，实时终端不显示）。"""
        payload = ConnectionClosed(reason = reason, clean = clean)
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
