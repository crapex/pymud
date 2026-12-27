"""客户端到服务端的 WebSocket 帧处理器。"""
from __future__ import annotations

import json
import logging
from typing import Any, Protocol

from pymud.errorcode import ErrorCode
from pymud.event import EventType, MudEvent
from pymud.i18n import t
from pymud.ws.downstream import MudFramePublisher
from pymud.ws.ports import FrameConnection, WsApp
from pymud.ws.protocol import (
    BufferClearFrame,
    ClipboardCopyFrame,
    ClientSettingSetFrame,
    CommandInterruptFrame,
    CommandSendFrame,
    EventSubscribeFrame,
    EventUnsubscribeFrame,
    IgnoreSetFrame,
    LinkClickFrame,
    SessionCloseConfirmFrame,
)

logger = logging.getLogger(__name__)

class UpstreamHandler(Protocol):
    """单一帧处理器的最小协议。

    ``frame`` 标注为 ``Any``：各 handler 只处理一种具体帧类型，收窄参数是
    刻意的（运行时由帧注册表保证分派正确），但 LSP 不允许子类收窄基类形参，
    故此处放宽为 ``Any`` 而非让每个子类都背一条 override 告警。
    """

    async def handle(
        self,
        app: WsApp,
        frame: Any,
        connection: FrameConnection,
    ) -> None:
        """处理已校验的单一帧。"""


class SessionCloseConfirmHandler(UpstreamHandler):
    """处理关闭确认答复帧。"""

    async def handle(
        self,
        app: WsApp,
        frame: SessionCloseConfirmFrame,
        connection: FrameConnection,
    ) -> None:
        del connection
        app.pymud.resolve_close_confirmation(frame.request_id, frame.confirmed)


class CommandSendHandler(UpstreamHandler):
    """处理命令发送帧。"""

    async def handle(
        self,
        app: WsApp,
        frame: CommandSendFrame,
        connection: FrameConnection,
    ) -> None:
        """把命令同步交给 PyMudApp；WebSocket 只负责协议转发。"""
        del connection
        # 只有前端命令行走这条 WS 帧；脚本直接调 execute_command 不会经过这里。
        # 先记录再执行：#close/#exit 执行后目标会话可能已销毁。
        session = app.pymud.sessions.get(frame.session_id)
        if session is not None:
            session.record_command(frame.payload)
        app.pymud.execute_command(
            frame.payload, frame.session_id, source=frame.source
        )


class LinkClickHandler(UpstreamHandler):
    """处理命令型链接点击帧（D7）：行为与 CommandSendHandler 完全一致。"""

    async def handle(
        self,
        app: WsApp,
        frame: LinkClickFrame,
        connection: FrameConnection,
    ) -> None:
        """把链接命令按普通输入执行；先记录后执行，顺序与 CommandSendHandler 一致。"""
        del connection
        session = app.pymud.sessions.get(frame.session_id)
        if session is not None:
            session.record_command(frame.command)
        app.pymud.execute_command(frame.command, frame.session_id)


class ClipboardCopyHandler(UpstreamHandler):
    """处理前端复制内容上报帧：原样写入目标会话的系统变量 ``%copy``。"""

    async def handle(
        self,
        app: WsApp,
        frame: ClipboardCopyFrame,
        connection: FrameConnection,
    ) -> None:
        """空内容忽略；未知会话静默忽略（标签页过期属正常竞态）。"""
        del connection
        if not frame.text:
            return
        session = app.pymud.sessions.get(frame.session_id)
        if session is not None:
            session.setVariable("%copy", frame.text)


class CommandInterruptHandler(UpstreamHandler):
    """处理命令中断帧。"""

    async def handle(
        self,
        app: WsApp,
        frame: CommandInterruptFrame,
        connection: FrameConnection,
    ) -> None:
        """等待中断序列协议落地。"""
        del app, frame, connection


class IgnoreSetHandler(UpstreamHandler):
    """处理会话全局忽略开关设置帧（状态栏点击；不写命令历史、无终端回显）。"""

    async def handle(
        self,
        app: WsApp,
        frame: IgnoreSetFrame,
        connection: FrameConnection,
    ) -> None:
        del connection
        session = app.pymud.sessions.get(frame.session_id)
        if session is not None:
            session.set_ignore(frame.value)


class ClientSettingSetHandler(UpstreamHandler):
    """处理客户端运行时设置帧：仅支持白名单键（如 verbatim），成功后广播配置重载。"""

    async def handle(
        self,
        app: WsApp,
        frame: ClientSettingSetFrame,
        connection: FrameConnection,
    ) -> None:
        if not app.pymud.set_client_runtime_setting(frame.key, frame.value):
            await connection.send_frame(
                MudFramePublisher.build_error(
                    ErrorCode.ERR_WS_BUSINESS_ERROR,
                    t("ws.setting.client.unsupported", setting=frame.key),
                )
            )
            return
        await app.ws.broadcast_frame(
            MudFramePublisher.build_config_reload(
                changed=[f"client.{frame.key}"],
                requires_restart=False,
                generation=0,
            )
        )


class BufferClearHandler(UpstreamHandler):
    """处理缓冲区清空帧。"""

    async def handle(
        self,
        app: WsApp,
        frame: BufferClearFrame,
        connection: FrameConnection,
    ) -> None:
        """等待缓冲区清空范围协议落地。"""
        del app, frame, connection


class EventSubscribeHandler(UpstreamHandler):
    """处理事件订阅帧。"""

    async def handle(
        self,
        app: WsApp,
        frame: EventSubscribeFrame,
        connection: FrameConnection,
    ) -> None:
        """把连接注册到指定会话的订阅列表，并补发一次该会话的当前状态。"""
        try:
            app.ws.subscribe(connection, frame.session_id)
        except Exception:
            logger.exception("订阅会话 %s 失败", frame.session_id)
            return
        # 先登记再补发：补发窗口内的实时事件才不会丢（前端靠 pending 队列归并）
        if frame.since_seq is not None:
            await self._backfill_traces(app, frame, connection)
        await self._backfill_status(app, frame.session_id, connection)
        await self._backfill_overview(app, frame.session_id, connection)

    @staticmethod
    async def _backfill_traces(
        app: WsApp, frame: EventSubscribeFrame, connection: FrameConnection
    ) -> None:
        """按 since_seq 向**该连接**单独补发一次历史 Trace（不广播）。

        会话不存在或计算出错时也必须发这一帧（空 events）——前端靠它解除 pending，
        否则终端会一直冻结在「等待补发」状态。
        """
        session_id = frame.session_id
        # 调用方（handle）已保证 since_seq 非空，此处归一以满足 int 契约
        since_seq = frame.since_seq if frame.since_seq is not None else 0
        session = app.pymud.sessions.get(session_id)
        try:
            if session is None:
                events, missing, to_seq = [], 0, since_seq
            else:
                events, missing, to_seq = session.backfill_events(since_seq)
        except Exception:
            logger.exception("计算会话 %s 的补发范围失败", session_id)
            events, missing, to_seq = [], 0, since_seq
        try:
            await connection.send_frame(
                MudFramePublisher.build_batch(session_id, events, to_seq, missing)
            )
        except Exception:
            logger.exception("补发会话 %s 的历史 Trace 失败", session_id)

    @staticmethod
    async def _backfill_status(
        app: WsApp, session_id: str, connection: FrameConnection
    ) -> None:
        """订阅成功后向**该连接**单独补发一次状态窗口当前内容（不广播）。"""
        session = app.pymud.sessions.get(session_id)
        if session is None:
            return
        payload = session.status_backfill()
        if payload is None:
            return
        event = MudEvent(
            EventType.SESSION_DATA, json.dumps({"session.status": payload})
        )
        try:
            await connection.send_frame(MudFramePublisher.build_event(session_id, event))
        except Exception:
            logger.exception("补发会话 %s 的状态窗口失败", session_id)

    @staticmethod
    async def _backfill_overview(
        app: WsApp, session_id: str, connection: FrameConnection
    ) -> None:
        """订阅成功后向**该连接**单独补发一次概览（整份 dict，不广播）。"""
        session = app.pymud.sessions.get(session_id)
        if session is None:
            return
        payload = session.overview_backfill()
        if payload is None:
            return
        event = MudEvent(
            EventType.SESSION_DATA, json.dumps({"session.overview": payload})
        )
        try:
            await connection.send_frame(MudFramePublisher.build_event(session_id, event))
        except Exception:
            logger.exception("补发会话 %s 的概览失败", session_id)


class EventUnsubscribeHandler(UpstreamHandler):
    """处理事件取消订阅帧。"""

    async def handle(
        self,
        app: WsApp,
        frame: EventUnsubscribeFrame,
        connection: FrameConnection,
    ) -> None:
        """从指定会话的订阅列表移除连接。"""
        try:
            app.ws.unsubscribe(connection, frame.session_id)
        except Exception:
            logger.exception("取消订阅会话 %s 失败", frame.session_id)
