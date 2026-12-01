"""按帧类型分发上行消息的通用分发器。

从 pymud 的 ``MudFrameDispatcher`` 提取的通用层：``dispatch`` 先经
``FrameRegistry`` 解析，再路由到 ``register`` 登记的处理器。

信任边界异常（未知类型 ``KeyError``、字段非法 ``ValidationError``）原样上抛，
由 handler 层（``FrameWebSocketHandler``）统一转错误上报帧回送——
分发器自己不决定错误怎么回送，保持协议与传输解耦。
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable

from app_framework.websocket.protocol import FrameRegistry, WebsocketFrame

#: 帧处理器：接收解析后的帧与连接对象（连接类型由业务侧决定）
FrameHandler = Callable[[WebsocketFrame, Any], Awaitable[None]]


class FrameDispatcher:
    """解析帧并把它交给对应的处理器。"""

    def __init__(self, registry: FrameRegistry) -> None:
        self.registry = registry
        self._handlers: dict[str, FrameHandler] = {}

    def register(self, frame_type: str, handler: FrameHandler) -> None:
        """登记处理器。同一 type 重复登记抛 ValueError（掩盖拼写错误）。"""
        if frame_type in self._handlers:
            raise ValueError(f"帧类型 {frame_type!r} 已有处理器")
        self._handlers[frame_type] = handler

    async def dispatch(self, payload: dict[str, Any], connection: Any) -> None:
        """解析一帧并调用对应处理器。

        未知帧类型 / 未注册处理器抛 ``KeyError``；字段非法抛 ``ValidationError``。
        """
        frame = self.registry.parse(payload)
        await self._handlers[frame.type](frame, connection)
