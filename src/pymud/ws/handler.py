"""pymud WebSocket 处理器 MudWSHandler（§2.5 WS 通道 / §6 框架边界）。

阶段 4 迁移：继承框架 ``FrameWebSocketHandler``——accept → authenticate →
recv 循环 → dispatcher 路由 → 非法帧转 ``mud.error.report`` 回送 →
manager 登记/注销（含订阅清理）的骨架全部复用，不重写。本类只保留
pymud 特有的装配：帧表（``MudFrameRegistry``）、连接管理器（``app.ws``）、
错误帧工厂（``MudFramePublisher.build_error``）与 ``app`` 引用。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import WebSocket

from app_framework.websocket.handler import AuthHook, FrameWebSocketHandler

from pymud.ws.dispatcher import MudFrameDispatcher
from pymud.ws.downstream import MudFramePublisher

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp

#: 帧解析失败回送的错误码——复用框架既有 10001（参数/输入校验段，§2.4 错误反馈路径）
FRAME_INVALID_CODE = 10001


class MudWSHandler(FrameWebSocketHandler):
    """pymud 的 WS 连接处理器：一连接 = 一个订阅者窗口，不持有会话状态（§3.1）。"""

    def __init__(
        self,
        websocket: WebSocket,
        app: "PymudFastAPIApp",
        authenticate: AuthHook | None = None,
    ) -> None:
        super().__init__(
            websocket,
            dispatcher=MudFrameDispatcher(app),
            manager=app.ws,
            error_frame_factory=MudFramePublisher.build_error,
            invalid_frame_code=FRAME_INVALID_CODE,
            authenticate=authenticate,
        )
        self.app = app
