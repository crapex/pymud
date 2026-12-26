"""pymud WS 协议层公开 API（§2.5）。

- ``protocol``：16 种帧类型常量 + pydantic 模型 + ``parse_frame``
- ``dispatcher``：``MudFrameDispatcher``（按 type 路由）
- ``handler``：``MudWSHandler``（继承框架 ``WebSocketHandler``）
- ``upstream`` / ``downstream``：9 上行 handler + 7 下行 emit
"""
from __future__ import annotations

from pymud.ws.dispatcher import MudFrameDispatcher
from pymud.ws.downstream import MudFramePublisher
from pymud.ws.handler import MudWSHandler
from pymud.ws.manager import MudWSManager
from pymud.ws.ports import MudCore, SessionHandle, WsApp
from pymud.ws.protocol import (
    BUFFER_CLEAR,
    CLIPBOARD_COPY,
    CMD_INTERRUPT,
    CMD_SEND,
    ERROR_REPORT,
    EVENT_BATCH,
    EVENT_PUBLISH,
    EVENT_SUBSCRIBE,
    EVENT_UNSUBSCRIBE,
    FRAME_MODELS,
    HEARTBEAT,
    SETTING_CLIENT_SET,
    SESSIONS_CHANGED,
    SESSION_CLOSE_CONFIRM,
    SESSION_CLOSE_REQUEST,
    BufferClearFrame,
    ClipboardCopyFrame,
    ClientSettingSetFrame,
    CommandInterruptFrame,
    CommandSendFrame,
    ErrorReportFrame,
    EventBatchFrame,
    EventPublishFrame,
    EventSubscribeFrame,
    EventUnsubscribeFrame,
    HeartbeatFrame,
    MudFrame,
    SessionsChangedFrame,
    SessionCloseConfirmFrame,
    SessionCloseRequestFrame,
    MudFrameSender,
    parse_frame,
)

__all__ = [
    "BUFFER_CLEAR",
    "CLIPBOARD_COPY",
    "CMD_INTERRUPT",
    "CMD_SEND",
    "ERROR_REPORT",
    "EVENT_BATCH",
    "EVENT_PUBLISH",
    "EVENT_SUBSCRIBE",
    "EVENT_UNSUBSCRIBE",
    "FRAME_MODELS",
    "HEARTBEAT",
    "SETTING_CLIENT_SET",
    "SESSIONS_CHANGED",
    "SESSION_CLOSE_CONFIRM",
    "SESSION_CLOSE_REQUEST",
    "SessionCloseConfirmFrame",
    "SessionCloseRequestFrame",
    "BufferClearFrame",
    "ClipboardCopyFrame",
    "ClientSettingSetFrame",
    "CommandInterruptFrame",
    "CommandSendFrame",
    "ErrorReportFrame",
    "EventBatchFrame",
    "EventPublishFrame",
    "EventSubscribeFrame",
    "EventUnsubscribeFrame",
    "HeartbeatFrame",
    "MudFrame",
    "MudFrameDispatcher",
    "MudFramePublisher",
    "MudFrameSender",
    "MudWSHandler",
    "MudWSManager",
    "MudCore",
    "SessionHandle",
    "WsApp",
    "SessionsChangedFrame",
    "parse_frame",
]
