"""WebSocket 连接、订阅和协议发布的运行时管理器。

阶段 4 迁移：继承框架 ``ConnectionManager``——连接登记、订阅（room 即
topic）、容错广播（单连接失败只隔离、不中断其余接收者）全部复用；
本类只保留 pymud 特有的事件、会话状态与关闭确认请求发布。
"""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass
from typing import Any

from app_framework.websocket.manager import ConnectionManager

from pymud.event import MudEventLike
from pymud.models.sessions import SessionStateList
from pymud.ws.downstream import MudFramePublisher
from pymud.ws.protocol import MudFrame, ResourceUsageFrame


logger = logging.getLogger(__name__)

#: 离线缓冲上限：超限丢最旧（内存态，服务重启即空）
APP_MESSAGE_BUFFER_LIMIT = 200


@dataclass(slots=True)
class _OutboundJob:
    """一条等待发送的出站任务（事件或已构造好的下行帧）。"""

    session_id: str
    event: MudEventLike | None = None
    #: True = 只发给该会话的订阅连接；False = 广播给全部活跃连接
    topic: bool = False
    #: 直接发送的预构造下行帧（如 ``mud.app.message.show``）；非空时忽略 event/topic
    frame: MudFrame | None = None


class MudWSManager(ConnectionManager):
    """统一管理 WebSocket 连接、会话订阅和下行帧发布。

    发布入口（``publish_event`` / ``publish_app_message``）是同步入队：
    调用方不再为每条事件创建一个 asyncio Task，而是交给本类唯一的
    ``_drain_outbox`` 后台任务按 FIFO 逐条物化并发送。
    """

    def __init__(self) -> None:
        super().__init__()
        #: 无任何连接时积压的 APP_MESSAGE：FIFO（session_id, event），上限 200
        self._app_buffer: deque[tuple[str, MudEventLike]] = deque(
            maxlen=APP_MESSAGE_BUFFER_LIMIT
        )
        #: 补发任务强引用：不持引用的任务可能在等待发送时被 GC 掉（与 Session._tasks 同理）
        self._flush_tasks: set[asyncio.Task] = set()
        #: 出站队列 + 唯一发送任务（懒创建；第一条出站事件到位时才启动）
        self._outbox: asyncio.Queue[_OutboundJob] | None = None
        self._dispatcher_task: asyncio.Task | None = None
        #: 最近一次进程资源采样帧：新连接建立后立即补发，不等下一轮 5s 采样
        self._last_resource_usage: ResourceUsageFrame | None = None

    def connect(self, ws: Any) -> None:
        """登记连接；若离线缓冲非空，异步逐条补发（与实时消息同一种 shape）。

        只有最先上线的那条连接会碰到非空缓冲——补发过程中缓冲被逐条取走，
        之后的新连接看到的都是空缓冲（D7：不做多客户端重复补发）。
        同时若已缓存最近一帧资源采样，向该连接立即补发一次。
        """
        super().connect(ws)
        if self._app_buffer:
            task = asyncio.create_task(self._flush_app_buffer())
            self._flush_tasks.add(task)
            task.add_done_callback(self._flush_tasks.discard)
        if self._last_resource_usage is not None:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return
            task = asyncio.create_task(self._send_cached_resource_usage(ws))
            self._flush_tasks.add(task)
            task.add_done_callback(self._flush_tasks.discard)

    async def _send_cached_resource_usage(self, ws: Any) -> None:
        """向单个新连接补发最近一次资源采样帧；失败则注销该连接。"""
        frame = self._last_resource_usage
        if frame is None or ws not in self.active_connections:
            return
        try:
            await ws.send_frame(frame)
        except Exception:  # noqa: BLE001 - 单连接发送失败只影响该连接
            logger.warning(
                "WebSocket 补发资源采样帧失败，注销连接", exc_info=True
            )
            self.disconnect(ws)

    async def _flush_app_buffer(self) -> None:
        """把离线缓冲逐条广播出去，发一条取一条，发完即空。"""
        while self._app_buffer:
            session_id, event = self._app_buffer.popleft()
            await self.broadcast_frame(MudFramePublisher.build_event(session_id, event))

    def publish_app_message(self, session_id: str, event: MudEventLike) -> bool:
        """广播 APP_MESSAGE：有连接 → 入队发给全部连接；无连接 → 入离线缓冲。

        返回是否已实时入队（False = 进了离线缓冲）。同步返回，发送由
        ``_drain_outbox`` 后台任务完成。
        """
        if not self.active_connections:
            self._app_buffer.append((session_id, event))
            return False
        self._enqueue(_OutboundJob(session_id=session_id, event=event, topic=False))
        return True

    async def publish_close_request(
        self, request_id: str, action: str, sessions: list[str]
    ) -> None:
        """向所有已注册连接广播关闭确认请求。"""
        frame = MudFramePublisher.build_close_request(request_id, action, sessions)
        await self.broadcast_frame(frame)

    def publish_event(self, session_id: str, event: MudEventLike) -> None:
        """向指定会话的所有订阅连接广播单个事件（同步入队，不创建每事件 Task）。"""
        if self.subscriber_count(session_id) == 0:
            return
        self._enqueue(_OutboundJob(session_id=session_id, event=event, topic=True))

    def publish_message_show(
        self,
        *,
        dialog_id: str,
        session: str,
        title: str,
        text: str,
    ) -> bool:
        """全局广播 ``#message`` 模态提示；无活跃连接时直接丢弃，不进离线缓冲。"""
        if not self.active_connections:
            return False
        frame = MudFramePublisher.build_message_show(
            dialog_id=dialog_id,
            session=session,
            title=title,
            text=text,
        )
        self._enqueue(_OutboundJob(session_id=session, frame=frame))
        return True

    def _enqueue(self, job: _OutboundJob) -> None:
        """把出站任务放进 FIFO 队列，并确保唯一的发送任务已启动。"""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            logger.warning("没有运行中的事件循环，丢弃 WebSocket 出站事件（会话 %s）", job.session_id)
            return
        if self._outbox is None:
            self._outbox = asyncio.Queue()
        self._outbox.put_nowait(job)
        if self._dispatcher_task is None or self._dispatcher_task.done():
            self._dispatcher_task = loop.create_task(
                self._drain_outbox(), name="pymud-ws-outbox"
            )

    async def _drain_outbox(self) -> None:
        """唯一出站发送任务：按 FIFO 逐条物化并广播。"""
        assert self._outbox is not None
        while True:
            job = await self._outbox.get()
            try:
                await self._deliver(job)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 单条发送失败只记日志，不终止发送循环
                logger.exception(
                    "WebSocket 出站事件发送失败（会话 %s）", job.session_id
                )

    async def _deliver(self, job: _OutboundJob) -> None:
        """物化并发送单个出站任务；无订阅者的 topic 事件跳过（不物化）。"""
        if job.frame is not None:
            await self.broadcast_frame(job.frame)
            return
        if job.event is None:
            return
        if job.topic:
            if self.subscriber_count(job.session_id) == 0:
                return
            frame = MudFramePublisher.build_event(job.session_id, job.event)
            await self.broadcast_topic(job.session_id, frame)
            return
        frame = MudFramePublisher.build_event(job.session_id, job.event)
        await self.broadcast_frame(frame)

    async def aclose(self) -> None:
        """停止出站发送任务（应用关停时调用）。"""
        task = self._dispatcher_task
        self._dispatcher_task = None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def publish_resource_usage(
        self,
        *,
        rss_bytes: int | None,
        cpu_percent: float | None,
        cpu_count: int,
        sampled_at: int,
    ) -> None:
        """广播进程资源采样（全局所有连接；无连接时仅缓存最新帧）。"""
        frame = MudFramePublisher.build_resource_usage(
            rss_bytes=rss_bytes,
            cpu_percent=cpu_percent,
            cpu_count=cpu_count,
            sampled_at=sampled_at,
        )
        self._last_resource_usage = frame
        if not self.active_connections:
            return
        await self.broadcast_frame(frame)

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
