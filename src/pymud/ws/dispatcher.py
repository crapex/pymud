"""按帧类型分发客户端消息的路由器。

阶段 4 迁移：继承框架 ``FrameDispatcher``——解析（``MUD_FRAME_REGISTRY``）
与 handler 表登记全部复用；本类只保留 pymud 特有的两件事：
``app`` 引用与 8 个上行处理器的装配（``partial`` 把 app 绑进各处理器的
``handle(app, frame, connection)`` 签名，upstream 模块因此零改动）。
"""
from __future__ import annotations

from functools import partial

from app_framework.websocket.dispatcher import FrameDispatcher

from pymud.ws.ports import WsApp
from pymud.ws.protocol import (
    BUFFER_CLEAR,
    CMD_INTERRUPT,
    CLIPBOARD_COPY,
    CMD_SEND,
    EVENT_SUBSCRIBE,
    EVENT_UNSUBSCRIBE,
    IGNORE_SET,
    LINK_CLICK,
    MUD_FRAME_REGISTRY,
    SETTING_CLIENT_SET,
    SESSION_CLOSE_CONFIRM,
)
from pymud.ws.upstream import (
    BufferClearHandler,
    ClipboardCopyHandler,
    ClientSettingSetHandler,
    CommandInterruptHandler,
    CommandSendHandler,
    EventSubscribeHandler,
    EventUnsubscribeHandler,
    IgnoreSetHandler,
    LinkClickHandler,
    SessionCloseConfirmHandler,
)

#: 上行帧类型 → 处理器类（§2.5 的 10 种上行，无遗漏）
_UPSTREAM_HANDLERS = {
    CMD_SEND: CommandSendHandler,
    LINK_CLICK: LinkClickHandler,
    CMD_INTERRUPT: CommandInterruptHandler,
    IGNORE_SET: IgnoreSetHandler,
    SETTING_CLIENT_SET: ClientSettingSetHandler,
    BUFFER_CLEAR: BufferClearHandler,
    EVENT_SUBSCRIBE: EventSubscribeHandler,
    EVENT_UNSUBSCRIBE: EventUnsubscribeHandler,
    SESSION_CLOSE_CONFIRM: SessionCloseConfirmHandler,
    CLIPBOARD_COPY: ClipboardCopyHandler,
}


class MudFrameDispatcher(FrameDispatcher):
    """解析帧并把它交给对应的处理器对象。"""

    def __init__(self, app: WsApp) -> None:
        super().__init__(MUD_FRAME_REGISTRY)
        self.app = app
        for frame_type, handler_cls in _UPSTREAM_HANDLERS.items():
            handler = handler_cls()
            # partial 把 app 预绑定到 handle(app, frame, connection) 的首位参数，
            # 框架 dispatch 只需调 handler(frame, connection)
            self.register(frame_type, partial(handler.handle, self.app))
