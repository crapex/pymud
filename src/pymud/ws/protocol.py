"""pymud WS 帧协议：16 种帧类型常量 + pydantic 模型（§2.5 硬约束）。

帧 `type` 字段统一用 ``xxx.xxx.xxx`` 点号分段、``mud.`` 前缀（§2.5 v0.1 硬约束）；
9 种上行（客户端 → 服务端）+ 7 种下行（服务端 → 客户端）。

阶段 4 迁移：模型继承框架 ``WebsocketFrame`` / ``ErrorReportFrame`` /
``HeartbeatFrame`` 模板并注册进框架 ``FrameRegistry``——框架层不声明任何
``mud.`` 字面量（§2.5 的前缀收窄由本模块的 ``Literal[...]`` 承担）。
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Literal, cast

from pydantic import field_validator

from app_framework.websocket.protocol import (
    ErrorReportFrame as FrameworkErrorReportFrame,
    FrameRegistry,
    HeartbeatFrame as FrameworkHeartbeatFrame,
    WebsocketFrame,
)

from pymud.event import MudEvent
from pymud.models.sessions import SessionStateList

# --- 上行帧类型常量（客户端 → 服务端，§2.5）---
CMD_SEND = "mud.session.command.send"
LINK_CLICK = "mud.session.link.click"
CMD_INTERRUPT = "mud.session.command.interrupt"
SETTING_CLIENT_SET = "mud.app.setting.client.set"
BUFFER_CLEAR = "mud.session.buffer.clear"
EVENT_SUBSCRIBE = "mud.session.event.subscribe"
EVENT_UNSUBSCRIBE = "mud.session.event.unsubscribe"
SESSION_CLOSE_CONFIRM = "mud.session.close.confirm"
CLIPBOARD_COPY = "mud.session.clipboard.copy"

#: 前端复制内容上报 JSON 帧的 UTF-8 字节上限（64 KiB）；超限帧按非法帧拒绝。
COPY_TEXT_MAX_BYTES = 64 * 1024

# --- 下行帧类型常量（服务端 → 客户端，§2.5）---
EVENT_PUBLISH = "mud.session.event.publish"
EVENT_BATCH = "mud.session.event.batch"
SESSIONS_CHANGED = "mud.sessions.changed"
HEARTBEAT = "mud.transport.heartbeat"
ERROR_REPORT = "mud.error.report"
SESSION_CLOSE_REQUEST = "mud.session.close.request"
CONFIG_RELOAD = "mud.app.config.reload"


class MudFrame(WebsocketFrame):
    """WS 帧基类：16 种帧的共同父类。

    继承框架 ``WebsocketFrame``（``extra="forbid"``——帧来自浏览器，信任边界，
    未知字段一律拒绝而非静默丢弃）。
    """


# --------------------------------------------------------------------------- #
# 上行帧（客户端 → 服务端）
# --------------------------------------------------------------------------- #


class CommandSendFrame(MudFrame):
    """``mud.session.command.send``：发送 MUD 命令到指定会话。"""

    # TODO v0.2 议题 #1：payload 是裸文本还是结构化 {cmd, mode} 待定
    type: Literal[CMD_SEND] = CMD_SEND # pyright: ignore[reportInvalidTypeForm]
    session_id: str
    payload: str


class CommandInterruptFrame(MudFrame):
    """``mud.session.command.interrupt``：中断当前命令。"""

    type: Literal[CMD_INTERRUPT] = CMD_INTERRUPT # pyright: ignore[reportInvalidTypeForm]
    session_id: str


class ClientSettingSetFrame(MudFrame):
    """``mud.app.setting.client.set``：修改 L2 运行时全局开关（§2.5 唯一远程写路径）。"""

    # TODO v0.2 议题 #12：key 白名单与 value 类型校验（当前依赖 pydantic + 白名单待定）
    type: Literal[SETTING_CLIENT_SET] = SETTING_CLIENT_SET # pyright: ignore[reportInvalidTypeForm]
    key: str
    value: Any


class BufferClearFrame(MudFrame):
    """``mud.session.buffer.clear``：清空 ring buffer（§4.4）。"""

    type: Literal[BUFFER_CLEAR] = BUFFER_CLEAR # pyright: ignore[reportInvalidTypeForm]
    session_id: str


class EventSubscribeFrame(MudFrame):
    """``mud.session.event.subscribe``：订阅会话事件流。"""

    type: Literal[EVENT_SUBSCRIBE] = EVENT_SUBSCRIBE # pyright: ignore[reportInvalidTypeForm]
    session_id: str
    since_seq: int | None = None


class EventUnsubscribeFrame(MudFrame):
    """``mud.session.event.unsubscribe``：取消订阅。"""

    type: Literal[EVENT_UNSUBSCRIBE] = EVENT_UNSUBSCRIBE # pyright: ignore[reportInvalidTypeForm]
    session_id: str


class SessionCloseConfirmFrame(MudFrame):
    """``mud.session.close.confirm``：用户答复「是否确认关闭会话」。"""

    type: Literal[SESSION_CLOSE_CONFIRM] = SESSION_CLOSE_CONFIRM # pyright: ignore[reportInvalidTypeForm]
    request_id: str
    confirmed: bool


class LinkClickFrame(MudFrame):
    """``mud.session.link.click``：点击命令型链接（D7）。

    当前行为与 ``mud.session.command.send`` 完全一致；独立成帧为后续扩展预留。
    """

    type: Literal[LINK_CLICK] = LINK_CLICK # pyright: ignore[reportInvalidTypeForm]
    session_id: str
    command: str
    link_id: str | None = None


class ClipboardCopyFrame(MudFrame):
    """``mud.session.clipboard.copy``：前端复制成功后上报剪贴板内容。

    `kind` 保留复制口径（纯文本 / 源 raw ANSI / VT 序列）；`text` 必须与写入
    剪贴板的字符串逐字符一致，后端原样写入会话系统变量 ``%copy``。
    """

    type: Literal[CLIPBOARD_COPY] = CLIPBOARD_COPY # pyright: ignore[reportInvalidTypeForm]
    session_id: str
    text: str
    kind: Literal["text", "ansi", "vt"] = "text"

    @field_validator("text")
    @classmethod
    def _check_text_size(cls, value: str) -> str:
        """按 UTF-8 字节数限制单帧复制内容（不截断，超限直接拒绝）。"""
        if len(value.encode("utf-8")) > COPY_TEXT_MAX_BYTES:
            raise ValueError(f"复制内容超过传输上限（{COPY_TEXT_MAX_BYTES} 字节）")
        return value


# --------------------------------------------------------------------------- #
# 下行帧（服务端 → 客户端）
# --------------------------------------------------------------------------- #


class SessionCloseRequestFrame(MudFrame):
    """``mud.session.close.request``：请求前端弹对话框确认是否关闭会话。"""

    type: Literal[SESSION_CLOSE_REQUEST] = SESSION_CLOSE_REQUEST # pyright: ignore[reportInvalidTypeForm]
    request_id: str
    action: str
    sessions: list[str]


class EventPublishFrame(MudFrame):
    """``mud.session.event.publish``：单个 MudEvent 推送。"""

    type: Literal[EVENT_PUBLISH] = EVENT_PUBLISH # pyright: ignore[reportInvalidTypeForm]
    session_id: str
    event: MudEvent


class EventBatchFrame(MudFrame):
    """``mud.session.event.batch``：批量 MudEvent 推送。

    实时批量推送只填 ``session_id`` / ``events``。
    订阅补发（``since_seq`` 增量同步）额外填 ``to_seq`` / ``missing_before``；
    ``to_seq is not None`` 即「本帧是补发」的判别依据。
    """

    # TODO v0.2 议题 #1：批量阈值（条数 / 时间窗）待定
    type: Literal[EVENT_BATCH] = EVENT_BATCH # pyright: ignore[reportInvalidTypeForm]
    session_id: str
    events: list[MudEvent]
    # 订阅补发元数据（v0.2 议题 #10 since_seq 落地）；实时批量推送不填
    to_seq: int | None = None  # 补发终点 = 前端补发后的水位
    missing_before: int | None = None  # 补发前被环形缓冲丢弃的条数（0 = 无缺口）


class SessionsChangedFrame(MudFrame):
    """``mud.sessions.changed``：管理的会话或连接状态变化。"""

    type: Literal[SESSIONS_CHANGED] = SESSIONS_CHANGED # pyright: ignore[reportInvalidTypeForm]
    state: SessionStateList


class HeartbeatFrame(MudFrame, FrameworkHeartbeatFrame):
    """``mud.transport.heartbeat``：WS 心跳（保活）。

    字段 ``ts`` 继承框架模板（default_factory，每帧取当前 UTC 时刻），
    本类只收窄 ``type``。间隔策略见框架 Settings ``ws_heartbeat_interval``。
    """

    type: Literal[HEARTBEAT] = HEARTBEAT # pyright: ignore[reportInvalidTypeForm]


class ErrorReportFrame(MudFrame, FrameworkErrorReportFrame):
    """``mud.error.report``：错误码 + message 推送。

    字段 ``code`` / ``message`` / ``details`` 继承框架模板，本类只收窄 ``type``。
    """

    # TODO v0.2 议题 #1：details 结构 + 错误码段映射待定
    # （pymud 功能段 23001-23999，细分见 docs/error-code-spec.md）
    type: Literal[ERROR_REPORT] = ERROR_REPORT # pyright: ignore[reportInvalidTypeForm]


class ConfigReloadFrame(MudFrame):
    """``mud.app.config.reload``：配置已重载，前端据此重新拉取配置。

    首页终端、编辑器页都读 ``terminal.*`` / ``client.*``——配置变更后若不通知，
    会出现「两个页面配置不一致」。前端收到本帧后重新拉 ``GET /config/schema``。

    ``generation`` 是重载代数（每次重载 +1），前端可据此判断自己拿到的
    schema 是不是最新的。
    """

    type: Literal[CONFIG_RELOAD] = CONFIG_RELOAD # pyright: ignore[reportInvalidTypeForm]
    changed: list[str] = []
    requires_restart: bool = False
    generation: int = 0


#: 帧类型 → 帧模型：dispatcher 据此解析与路由（§2.5 的 16 种帧，无遗漏）
FRAME_MODELS: dict[str, type[MudFrame]] = {
    CMD_SEND: CommandSendFrame,
    LINK_CLICK: LinkClickFrame,
    CMD_INTERRUPT: CommandInterruptFrame,
    SETTING_CLIENT_SET: ClientSettingSetFrame,
    BUFFER_CLEAR: BufferClearFrame,
    EVENT_SUBSCRIBE: EventSubscribeFrame,
    EVENT_UNSUBSCRIBE: EventUnsubscribeFrame,
    SESSION_CLOSE_CONFIRM: SessionCloseConfirmFrame,
    CLIPBOARD_COPY: ClipboardCopyFrame,
    SESSION_CLOSE_REQUEST: SessionCloseRequestFrame,
    EVENT_PUBLISH: EventPublishFrame,
    EVENT_BATCH: EventBatchFrame,
    SESSIONS_CHANGED: SessionsChangedFrame,
    HEARTBEAT: HeartbeatFrame,
    ERROR_REPORT: ErrorReportFrame,
    CONFIG_RELOAD: ConfigReloadFrame,
}

#: 阶段 4：框架 FrameRegistry 单一事实源，MudFrameDispatcher 据此解析
MUD_FRAME_REGISTRY = FrameRegistry()
for _frame_type, _model in FRAME_MODELS.items():
    MUD_FRAME_REGISTRY.register(_frame_type, _model)

#: 把一帧写给某条 WS 连接的发送器（结构化类型，由 ``MudWSHandler.send_frame`` 满足）
MudFrameSender = Callable[[MudFrame], Awaitable[None]]


def parse_frame(payload: dict[str, Any]) -> MudFrame:
    """按 ``payload["type"]`` 解析成对应帧模型。

    未知帧类型抛 ``KeyError``；字段非法抛 pydantic ``ValidationError``——
    两者都是信任边界上的客户端输入错误，由 ``MudWSHandler`` 统一转 ``mud.error.report``。
    """
    # 注册表里只登记 MudFrame 子类；框架签名更宽（WebsocketFrame），
    # 此处收窄回 MudFrame 不改变运行时行为。
    return cast(MudFrame, MUD_FRAME_REGISTRY.parse(payload))
