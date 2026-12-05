"""客户端到服务端的 WebSocket 帧处理器。"""
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Protocol

from pymud.event import EventType, MudEvent
from pymud.ws.downstream import MudFramePublisher
from pymud.ws.protocol import (
    BufferClearFrame,
    ClientSettingSetFrame,
    CommandInterruptFrame,
    CommandSendFrame,
    EventSubscribeFrame,
    EventUnsubscribeFrame,
    LinkClickFrame,
    SessionActionFrame,
    SessionCloseConfirmFrame,
)

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp
    from pymud.ws.handler import MudWSHandler

logger = logging.getLogger(__name__)

class UpstreamHandler(Protocol):
    """单一帧处理器的最小协议。"""

    async def handle(
        self,
        app: "PymudFastAPIApp",
        frame: object,
        connection: "MudWSHandler",
    ) -> None:
        """处理已校验的单一帧。"""


class SessionCloseConfirmHandler(UpstreamHandler):
    """处理关闭确认答复帧。"""

    async def handle(
        self,
        app: "PymudFastAPIApp",
        frame: SessionCloseConfirmFrame,
        connection: "MudWSHandler",
    ) -> None:
        del connection
        app.pymud.resolve_close_confirmation(frame.request_id, frame.confirmed)


class CommandSendHandler(UpstreamHandler):
    """处理命令发送帧。"""

    async def handle(
        self,
        app: "PymudFastAPIApp",
        frame: CommandSendFrame,
        connection: "MudWSHandler",
    ) -> None:
        """把命令同步交给 PyMudApp；WebSocket 只负责协议转发。"""
        del connection
        # 只有前端命令行走这条 WS 帧；脚本直接调 execute_command 不会经过这里。
        # 先记录再执行：#close/#exit 执行后目标会话可能已销毁。
        session = app.pymud.sessions.get(frame.session_id)
        if session is not None:
            session.record_command(frame.payload)
        app.pymud.execute_command(frame.payload, frame.session_id)


class LinkClickHandler(UpstreamHandler):
    """处理命令型链接点击帧（D7）：行为与 CommandSendHandler 完全一致。"""

    async def handle(
        self,
        app: "PymudFastAPIApp",
        frame: LinkClickFrame,
        connection: "MudWSHandler",
    ) -> None:
        """把链接命令按普通输入执行；先记录后执行，顺序与 CommandSendHandler 一致。"""
        del connection
        session = app.pymud.sessions.get(frame.session_id)
        if session is not None:
            session.record_command(frame.command)
        app.pymud.execute_command(frame.command, frame.session_id)


class CommandInterruptHandler(UpstreamHandler):
    """处理命令中断帧。"""

    async def handle(
        self,
        app: "PymudFastAPIApp",
        frame: CommandInterruptFrame,
        connection: "MudWSHandler",
    ) -> None:
        """等待中断序列协议落地。"""
        del app, frame, connection


class ClientSettingSetHandler(UpstreamHandler):
    """处理客户端设置帧。"""

    async def handle(
        self,
        app: "PymudFastAPIApp",
        frame: ClientSettingSetFrame,
        connection: "MudWSHandler",
    ) -> None:
        """等待客户端设置校验与持久化协议落地。"""
        del app, frame, connection


class BufferClearHandler(UpstreamHandler):
    """处理缓冲区清空帧。"""

    async def handle(
        self,
        app: "PymudFastAPIApp",
        frame: BufferClearFrame,
        connection: "MudWSHandler",
    ) -> None:
        """等待缓冲区清空范围协议落地。"""
        del app, frame, connection


class EventSubscribeHandler(UpstreamHandler):
    """处理事件订阅帧。"""

    async def handle(
        self,
        app: "PymudFastAPIApp",
        frame: EventSubscribeFrame,
        connection: "MudWSHandler",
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
        app: "PymudFastAPIApp", frame: EventSubscribeFrame, connection: "MudWSHandler"
    ) -> None:
        """按 since_seq 向**该连接**单独补发一次历史 Trace（不广播）。

        会话不存在或计算出错时也必须发这一帧（空 events）——前端靠它解除 pending，
        否则终端会一直冻结在「等待补发」状态。
        """
        session_id = frame.session_id
        session = app.pymud.sessions.get(session_id)
        try:
            if session is None:
                events, missing, to_seq = [], 0, frame.since_seq
            else:
                events, missing, to_seq = session.backfill_events(frame.since_seq)
        except Exception:
            logger.exception("计算会话 %s 的补发范围失败", session_id)
            events, missing, to_seq = [], 0, frame.since_seq
        try:
            await connection.send_frame(
                MudFramePublisher.build_batch(session_id, events, to_seq, missing)
            )
        except Exception:
            logger.exception("补发会话 %s 的历史 Trace 失败", session_id)

    @staticmethod
    async def _backfill_status(
        app: "PymudFastAPIApp", session_id: str, connection: "MudWSHandler"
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
        app: "PymudFastAPIApp", session_id: str, connection: "MudWSHandler"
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
        app: "PymudFastAPIApp",
        frame: EventUnsubscribeFrame,
        connection: "MudWSHandler",
    ) -> None:
        """从指定会话的订阅列表移除连接。"""
        try:
            app.ws.unsubscribe(connection, frame.session_id)
        except Exception:
            logger.exception("取消订阅会话 %s 失败", frame.session_id)


class SessionActionHandler(UpstreamHandler):
    """处理会话动作帧（当前只有状态窗口回调点击）。"""

    async def handle(
        self,
        app: "PymudFastAPIApp",
        frame: SessionActionFrame,
        connection: "MudWSHandler",
    ) -> None:
        """按 callback_id 查表执行回调；未命中（过期 / 伪造）则忽略并记日志。"""
        del connection
        session = app.pymud.sessions.get(frame.session_id)
        if session is None:
            logger.warning("会话 %s 不存在，忽略动作：%s", frame.session_id, frame.action)
            return
        callback_id = frame.action.get("callback_id")
        if not isinstance(callback_id, str) or not callback_id:
            logger.warning(
                "会话 %s 的动作缺少 callback_id，忽略：%s", frame.session_id, frame.action
            )
            return
        if not session.run_status_callback(callback_id):
            logger.warning("回调 %s 未命中（已过期或不是本会话的回调），忽略", callback_id)
