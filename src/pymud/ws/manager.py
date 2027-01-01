"""WebSocket 连接、订阅和协议发布的运行时管理器。

阶段 4 迁移：继承框架 ``ConnectionManager``——连接登记、订阅（room 即
topic）、容错广播（单连接失败只隔离、不中断其余接收者）全部复用；
本类只保留 pymud 特有的事件、会话状态与关闭确认请求发布。

APP_MESSAGE 广播缓存：
- 无活跃连接时产生 → 进入 pending（不按时间过期，可配条数上限）；
- 有活跃连接时产生 → 实时广播并进入 recent（首次发送后保留 TTL）；
- 新连接建立 → 定向补发 pending + recent 中未过期消息（只发给该连接）。
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from app_framework.auth.jwt import InvalidToken, decode_token
from app_framework.websocket.manager import ConnectionManager

from pymud.client_info import resolve_client_address
from pymud.event import EventType, MudEvent, MudEventLike
from pymud.models.broadcast import BroadcastHistoryRecord
from pymud.models.connections import ConnectionInfo
from pymud.models.sessions import SessionStateList
from pymud.ws.downstream import MudFramePublisher
from pymud.ws.protocol import MudFrame, ResourceUsageFrame

logger = logging.getLogger(__name__)

#: 兼容旧常量：默认未发送区上限曾为 200；现在 0 = 不限制（由配置控制）
APP_MESSAGE_BUFFER_LIMIT = 200


@dataclass(slots=True)
class _BroadcastEntry:
    """缓存中的一条广播消息。"""

    record: BroadcastHistoryRecord
    event: MudEvent
    #: 首次发送时间（monotonic）；None 表示仍在 pending
    sent_at: float | None = None

    @property
    def text(self) -> str:
        return self.record.text


@dataclass(slots=True)
class _ConnectionMeta:
    """一个 WebSocket 连接的展示元数据（只读端点与审计用）。"""

    id: str
    ip: str
    scope: str
    is_local: bool
    user: str | None
    connected_at: datetime
    connected_monotonic: float
    user_agent: str
    origin: str


@dataclass(slots=True)
class _OutboundJob:
    """一条等待发送的出站任务（事件或已构造好的下行帧）。"""

    session_id: str
    event: MudEventLike | None = None
    #: True = 只发给该会话的订阅连接；False = 广播给全部活跃连接
    topic: bool = False
    #: 直接发送的预构造下行帧（如 ``mud.app.message.show``）；非空时忽略 event/topic
    frame: MudFrame | None = None
    #: 定向补发帧列表（仅发给 target_ws）
    frames: tuple[MudFrame, ...] | None = None
    target_ws: Any = None


class MudWSManager(ConnectionManager):
    """统一管理 WebSocket 连接、会话订阅和下行帧发布。

    发布入口（``publish_event`` / ``publish_app_message``）是同步入队：
    调用方不再为每条事件创建一个 asyncio Task，而是交给本类唯一的
    ``_drain_outbox`` 后台任务按 FIFO 逐条物化并发送。
    """

    def __init__(
        self,
        *,
        cache_ttl_seconds: int = 900,
        pending_max_messages: int = 0,
        recent_max_messages: int = 0,
        history_recorder: Callable[[BroadcastHistoryRecord], Any] | None = None,
        clock: Callable[[], float] | None = None,
        trusted_proxies: list[str] | None = None,
        jwt_secret: str | None = None,
    ) -> None:
        super().__init__()
        self._trusted_proxies = list(trusted_proxies or [])
        self._jwt_secret = jwt_secret
        self._connection_meta: dict[Any, _ConnectionMeta] = {}
        self._ttl_seconds = max(0, int(cache_ttl_seconds))
        self._pending_max = max(0, int(pending_max_messages))
        self._recent_max = max(0, int(recent_max_messages))
        self._history_recorder = history_recorder
        self._clock = clock or time.monotonic
        #: 未发送区：无活跃连接时产生、尚未发给任何客户端
        self._pending: deque[_BroadcastEntry] = deque()
        #: 时间缓存：已首次发送、TTL 内可补发给新连接
        self._recent: deque[_BroadcastEntry] = deque()
        self.dropped_pending = 0
        self.dropped_recent = 0
        #: 补发/资源帧任务强引用
        self._flush_tasks: set[asyncio.Task] = set()
        #: 出站队列 + 唯一发送任务（懒创建；第一条出站事件到位时才启动）
        self._outbox: asyncio.Queue[_OutboundJob] | None = None
        self._dispatcher_task: asyncio.Task | None = None
        #: 最近一次进程资源采样帧：新连接建立后立即补发，不等下一轮 5s 采样
        self._last_resource_usage: ResourceUsageFrame | None = None

    @property
    def pending(self) -> list[_BroadcastEntry]:
        """未发送区只读快照。"""
        return list(self._pending)

    @property
    def recent(self) -> list[_BroadcastEntry]:
        """时间缓存只读快照。"""
        return list(self._recent)

    def _capture_connection_meta(self, ws: Any) -> _ConnectionMeta:
        """从连接对象提取来源 IP / 用户 / User-Agent 等展示信息。"""
        websocket = getattr(ws, "websocket", None)
        peer = ""
        headers: dict[str, str] = {}
        query_params: dict[str, Any] = {}
        if websocket is not None:
            client = getattr(websocket, "client", None)
            if client is not None:
                if isinstance(client, (tuple, list)) and client:
                    peer = str(client[0])
                else:
                    peer = str(getattr(client, "host", "") or "")
            raw_headers = getattr(websocket, "headers", None)
            if raw_headers is not None:
                try:
                    headers = {
                        str(key).lower(): str(value)
                        for key, value in raw_headers.items()
                    }
                except Exception:  # noqa: BLE001 - 非映射头对象时退化为空
                    headers = {}
            raw_qp = getattr(websocket, "query_params", None)
            if raw_qp is not None:
                try:
                    query_params = dict(raw_qp)
                except Exception:  # noqa: BLE001
                    query_params = {}
        resolved = resolve_client_address(peer, headers, self._trusted_proxies)
        user: str | None = None
        token = str(query_params.get("token") or "") if query_params else ""
        if token and self._jwt_secret:
            try:
                payload = decode_token(token, self._jwt_secret)
                if payload.get("type") == "access" and payload.get("sub"):
                    user = str(payload["sub"])
            except InvalidToken:
                user = None
        return _ConnectionMeta(
            id=f"conn_{uuid.uuid4().hex[:8]}",
            ip=resolved.ip,
            scope=resolved.scope,
            is_local=resolved.is_local,
            user=user,
            connected_at=datetime.now(timezone.utc),
            connected_monotonic=time.monotonic(),
            user_agent=headers.get("user-agent", "")[:512],
            origin=headers.get("origin", "")[:512],
        )

    def connect(self, ws: Any) -> None:
        """登记连接；向该连接定向补发 pending + TTL 内历史消息。

        已有在线客户端不会收到重复补发；补发与实时消息共用出站队列保证顺序。
        """
        if ws not in self._connection_meta:
            self._connection_meta[ws] = self._capture_connection_meta(ws)
        super().connect(ws)
        self._prune_recent()

        snapshot = list(self._recent) + list(self._pending)
        if self._pending:
            now = self._clock()
            if self._ttl_seconds > 0:
                for entry in self._pending:
                    entry.sent_at = now
                    self._recent.append(entry)
            self._pending.clear()
            self._enforce_recent_limit()

        if snapshot:
            frames = tuple(
                MudFramePublisher.build_event(entry.record.session_name, entry.event)
                for entry in snapshot
            )
            self._enqueue(
                _OutboundJob(
                    session_id="",
                    frames=frames,
                    target_ws=ws,
                )
            )

        if self._last_resource_usage is not None:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return
            task = asyncio.create_task(self._send_cached_resource_usage(ws))
            self._flush_tasks.add(task)
            task.add_done_callback(self._flush_tasks.discard)

    def disconnect(self, ws: Any) -> None:
        """注销连接并移除其展示元数据（订阅清理由基类负责）。"""
        self._connection_meta.pop(ws, None)
        super().disconnect(ws)

    def list_connections(self) -> list[ConnectionInfo]:
        """当前活跃连接快照（按连接建立顺序；只读端点用）。"""
        now = time.monotonic()
        items: list[ConnectionInfo] = []
        for ws, meta in list(self._connection_meta.items()):
            if ws not in self.active_connections:
                continue
            sessions = sorted(
                topic
                for topic, members in self.rooms.items()
                if ws in members
            )
            items.append(
                ConnectionInfo(
                    id=meta.id,
                    ip=meta.ip,
                    scope=meta.scope,
                    is_local=meta.is_local,
                    user=meta.user,
                    connected_at=meta.connected_at.isoformat().replace(
                        "+00:00", "Z"
                    ),
                    connected_seconds=max(0, int(now - meta.connected_monotonic)),
                    subscribed_sessions=sessions,
                    user_agent=meta.user_agent,
                    origin=meta.origin,
                )
            )
        return items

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

    def _prune_recent(self) -> None:
        """移除超过 TTL 的时间缓存。"""
        if self._ttl_seconds <= 0:
            self._recent.clear()
            return
        cutoff = self._clock() - self._ttl_seconds
        while (
            self._recent
            and self._recent[0].sent_at is not None
            and self._recent[0].sent_at <= cutoff
        ):
            self._recent.popleft()

    def _enforce_pending_limit(self) -> None:
        if self._pending_max <= 0:
            return
        while len(self._pending) > self._pending_max:
            self._pending.popleft()
            self.dropped_pending += 1

    def _enforce_recent_limit(self) -> None:
        if self._recent_max <= 0:
            return
        while len(self._recent) > self._recent_max:
            self._recent.popleft()
            self.dropped_recent += 1

    def _prepare_app_message(
        self, session_id: str, event: MudEventLike
    ) -> _BroadcastEntry:
        """解析/标准化 APP_MESSAGE 载荷，生成唯一 message_id 与历史记录。"""
        try:
            parsed = json.loads(event.raw_data)
        except Exception:  # noqa: BLE001 - 非 JSON 也尽量标准化
            parsed = {}
        payload = dict(parsed) if isinstance(parsed, dict) else {}
        payload.setdefault("session", session_id)
        if not isinstance(payload.get("panel"), str):
            payload["panel"] = "" if payload.get("panel") is None else str(payload.get("panel"))
        if not isinstance(payload.get("text"), str):
            payload["text"] = "" if payload.get("text") is None else str(payload.get("text"))
        payload.setdefault("img", "")
        timestamp = payload.get("timestamp")
        if not isinstance(timestamp, str) or not timestamp:
            timestamp = event.timestamp.isoformat()
            payload["timestamp"] = timestamp
        message_id = payload.get("message_id")
        if not isinstance(message_id, str) or not message_id:
            message_id = uuid.uuid4().hex
            payload["message_id"] = message_id

        payload_json = json.dumps(payload, ensure_ascii=False, default=str)
        normalized = MudEvent(
            EventType.APP_MESSAGE,
            payload_json,
            timestamp=event.timestamp,
            seq=event.seq,
        )
        record = BroadcastHistoryRecord(
            message_id=message_id,
            created_at_ns=time.time_ns(),
            timestamp=timestamp,
            session_name=session_id,
            panel=payload["panel"],
            text=payload["text"],
            img_json=json.dumps(payload.get("img", ""), ensure_ascii=False, default=str),
            payload_json=payload_json,
        )
        return _BroadcastEntry(record=record, event=normalized)

    def publish_app_message(self, session_id: str, event: MudEventLike) -> bool:
        """广播 APP_MESSAGE：无连接进 pending，有连接实时广播并进入时间缓存。

        - 所有消息都交给历史记录器写入 app.db（若已注入）；
        - 返回是否实时入队（False = 进了未发送区）。
        """
        entry = self._prepare_app_message(session_id, event)

        if self._history_recorder is not None:
            try:
                self._history_recorder(entry.record)
            except Exception:  # noqa: BLE001 - 历史写失败不影响广播
                logger.exception("记录广播历史失败（session=%s）", session_id)

        if not self.active_connections:
            self._pending.append(entry)
            self._enforce_pending_limit()
            return False

        entry.sent_at = self._clock()
        if self._ttl_seconds > 0:
            self._recent.append(entry)
            self._prune_recent()
            self._enforce_recent_limit()
        self._enqueue(
            _OutboundJob(session_id=session_id, event=entry.event, topic=False)
        )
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
        """唯一出站发送任务：按 FIFO 逐条物化并投递。"""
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
        if job.frames is not None:
            if job.target_ws is not None:
                target = job.target_ws
                if target not in self.active_connections:
                    return
                for frame in job.frames:
                    if target not in self.active_connections:
                        return
                    try:
                        await target.send_frame(frame)
                    except Exception:  # noqa: BLE001 - 单连接失败只注销该连接
                        logger.warning(
                            "WebSocket 定向补发广播消息失败，注销连接", exc_info=True
                        )
                        self.disconnect(target)
                        return
                return
            for frame in job.frames:
                await self.broadcast_frame(frame)
            return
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
        """广播进程资源采样（全局所有连接；无连接时仅缓存最新帧）。

        ``ws_client_count`` 取广播时刻的活跃连接数（每 5 秒采样周期更新一次）。
        """
        frame = MudFramePublisher.build_resource_usage(
            rss_bytes=rss_bytes,
            cpu_percent=cpu_percent,
            cpu_count=cpu_count,
            ws_client_count=len(self.active_connections),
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
