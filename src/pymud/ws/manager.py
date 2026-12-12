"""WebSocket 连接、订阅和协议发布的运行时管理器。

阶段 4 迁移：继承框架 ``ConnectionManager``——连接登记、订阅（room 即
topic）、容错广播（单连接失败只隔离、不中断其余接收者）全部复用；
本类只保留 pymud 特有的事件、会话状态与关闭确认请求发布。
"""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from typing import Any

from app_framework.websocket.manager import ConnectionManager

from pymud.models.sessions import SessionStateList
from pymud.ws.downstream import MudFramePublisher
from pymud.ws.protocol import MudEvent


logger = logging.getLogger(__name__)

#: 离线缓冲上限：超限丢最旧（内存态，服务重启即空）
APP_MESSAGE_BUFFER_LIMIT = 200


class MudWSManager(ConnectionManager):
    """统一管理 WebSocket 连接、会话订阅和下行帧发布。"""

    def __init__(self) -> None:
        super().__init__()
        #: 无任何连接时积压的 APP_MESSAGE：FIFO（session_id, event），上限 200
        self._app_buffer: deque[tuple[str, MudEvent]] = deque(
            maxlen=APP_MESSAGE_BUFFER_LIMIT
        )
        #: 补发任务强引用：不持引用的任务可能在等待发送时被 GC 掉（与 Session._tasks 同理）
        self._flush_tasks: set[asyncio.Task] = set()

    def connect(self, ws: Any) -> None:
        """登记连接；若离线缓冲非空，异步逐条补发（与实时消息同一种 shape）。

        只有最先上线的那条连接会碰到非空缓冲——补发过程中缓冲被逐条取走，
        之后的新连接看到的都是空缓冲（D7：不做多客户端重复补发）。
        """
        super().connect(ws)
        if self._app_buffer:
            task = asyncio.create_task(self._flush_app_buffer())
            self._flush_tasks.add(task)
            task.add_done_callback(self._flush_tasks.discard)

    async def _flush_app_buffer(self) -> None:
        """把离线缓冲逐条广播出去，发一条取一条，发完即空。"""
        while self._app_buffer:
            session_id, event = self._app_buffer.popleft()
            await self.broadcast_frame(MudFramePublisher.build_event(session_id, event))

    async def publish_app_message(self, session_id: str, event: MudEvent) -> bool:
        """广播 APP_MESSAGE：有连接 → 发给全部连接；无连接 → 入离线缓冲。

        返回是否已实时发出（False = 进了缓冲）。
        """
        if not self.active_connections:
            self._app_buffer.append((session_id, event))
            return False
        await self.broadcast_frame(MudFramePublisher.build_event(session_id, event))
        return True

    async def publish_close_request(
        self, request_id: str, action: str, sessions: list[str]
    ) -> None:
        """向所有已注册连接广播关闭确认请求。"""
        frame = MudFramePublisher.build_close_request(request_id, action, sessions)
        await self.broadcast_frame(frame)

    async def publish_event(self, session_id: str, event: MudEvent) -> None:
        """向指定会话的所有订阅连接广播单个事件。"""
        frame = MudFramePublisher.build_event(session_id, event)
        await self.broadcast_topic(session_id, frame)

    async def publish_sessions(self, state: SessionStateList) -> None:
        """广播会话状态快照。

        入参是**状态快照**而不是 core 的 ``Session`` 映射——
        ws 层不认识 core 的领域对象，换算由 core 侧的 ``_session_state`` 负责。
        """
        frame = MudFramePublisher.build_sessions(state)
        await self.broadcast_frame(frame)

    async def publish_config_reload(
        self, changed: list[str], requires_restart: bool = False, generation: int = 0
    ) -> None:
        """广播配置重载帧——各页面据此重新拉取配置，避免页面之间配置不一致。"""
        frame = MudFramePublisher.build_config_reload(
            changed=changed, requires_restart=requires_restart, generation=generation
        )
        await self.broadcast_frame(frame)
