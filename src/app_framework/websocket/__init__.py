"""WebSocket 支持包：连接管理器、处理器基类、帧协议与鉴权钩子。

与 ``app_framework.response`` 同轨的包级 re-export——业务侧可从包根
一站式 import 全部公共 API，各子模块路径用法继续兼容。
"""
from app_framework.websocket.auth import make_ws_auth_hook
from app_framework.websocket.dispatcher import FrameDispatcher, FrameHandler
from app_framework.websocket.handler import (
    AuthHook,
    ErrorFrameFactory,
    FrameWebSocketHandler,
    WebSocketHandler,
)
from app_framework.websocket.heartbeat import HeartbeatSender
from app_framework.websocket.manager import ConnectionManager
from app_framework.websocket.protocol import (
    ErrorReportFrame,
    FrameRegistry,
    FrameSender,
    HeartbeatFrame,
    WebsocketFrame,
)

__all__ = [
    "AuthHook",
    "ConnectionManager",
    "ErrorFrameFactory",
    "ErrorReportFrame",
    "FrameDispatcher",
    "FrameHandler",
    "FrameRegistry",
    "FrameSender",
    "FrameWebSocketHandler",
    "HeartbeatFrame",
    "HeartbeatSender",
    "WebSocketHandler",
    "WebsocketFrame",
    "make_ws_auth_hook",
]
