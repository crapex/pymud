"""WebSocket 连接管理器。

负责活动连接登记、按 topic（房间）分组、定向发送与广播：
  - **room 即 topic**：``join_room``/``subscribe`` 操作同一存储——同一套机制
    既服务 sample-api 的 demo 房间，也服务业务侧的按需订阅（如按主题推送）。
  - **广播容错**：单连接发送失败只隔离该连接（注销并清理其订阅），
    不中断其余接收者——单条慢/死连接不影响其他连接。
  - **帧/文本双通道**：``broadcast_topic``/``broadcast_frame`` 发结构化帧
    （连接需具备 ``send_frame``）；``broadcast_to_room``/``broadcast`` 发文本
    （连接需具备 ``send_text``）。

设计为可被子类或业务层复用的通用组件。
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any

from app_framework.websocket.protocol import WebsocketFrame

logger = logging.getLogger("app_framework.websocket.manager")

# 任意具备 send_text / send_frame 方法的对象都可视为一个连接（便于测试使用替身）
WebSocketLike = Any


class ConnectionManager:
    """管理 WebSocket 连接与 topic（房间）广播。"""

    def __init__(self) -> None:
        # 所有活跃连接（set 去重，防重复登记）
        self.active_connections: set[WebSocketLike] = set()
        # topic/房间名 -> 成员连接集合
        self.rooms: dict[str, set[WebSocketLike]] = defaultdict(set)

    def connect(self, ws: WebSocketLike) -> None:
        """登记一个活跃连接。"""
        self.active_connections.add(ws)

    def register(self, ws: WebSocketLike) -> None:
        """``connect`` 的别名（订阅式 API 侧的登记入口）。"""
        self.connect(ws)

    def disconnect(self, ws: WebSocketLike) -> None:
        """移除一个连接，并从所有 topic/房间中清理。"""
        self.active_connections.discard(ws)
        for members in self.rooms.values():
            members.discard(ws)

    def unregister(self, ws: WebSocketLike) -> None:
        """``disconnect`` 的别名：注销连带清理其全部订阅。"""
        self.disconnect(ws)

    def join_room(self, ws: WebSocketLike, room: str) -> None:
        """让连接加入指定房间（= 订阅 topic）。"""
        self.rooms[room].add(ws)

    def leave_room(self, ws: WebSocketLike, room: str) -> None:
        """让连接离开指定房间；最后一个成员离开时清理空 topic。"""
        members = self.rooms.get(room)
        if not members:
            return
        members.discard(ws)
        if not members:
            self.rooms.pop(room, None)

    # ------------------------------------------------------------------ #
    # topic 订阅 API（room 即 topic 的别名，供订阅式业务使用）
    # ------------------------------------------------------------------ #

    def subscribe(self, ws: WebSocketLike, topic: str) -> None:
        """为连接登记指定 topic 的订阅。"""
        self.join_room(ws, topic)

    def unsubscribe(self, ws: WebSocketLike, topic: str) -> None:
        """移除连接对指定 topic 的订阅。"""
        self.leave_room(ws, topic)

    def subscriber_count(self, topic: str) -> int:
        """返回指定 topic 的已注册订阅数。"""
        return len(self.rooms.get(topic, ()))

    # ------------------------------------------------------------------ #
    # 定向发送与广播
    # ------------------------------------------------------------------ #

    async def send_personal_message(self, message: str, ws: WebSocketLike) -> None:
        """向单个连接发送文本消息（通常为已序列化的 JSON 信封）。"""
        await ws.send_text(message)

    async def broadcast_to_room(self, room: str, message: str) -> None:
        """向房间内所有成员广播文本消息；失败连接被隔离。"""
        await self._fanout(self.rooms.get(room, ()), message, send_attr="send_text")

    async def broadcast(self, message: str) -> None:
        """向所有活跃连接广播文本消息；失败连接被隔离。"""
        await self._fanout(list(self.active_connections), message, send_attr="send_text")

    async def broadcast_topic(self, topic: str, frame: WebsocketFrame) -> None:
        """向指定 topic 的所有订阅连接广播一帧；失败连接被隔离。"""
        await self._fanout(self.rooms.get(topic, ()), frame, send_attr="send_frame")

    async def broadcast_frame(self, frame: WebsocketFrame) -> None:
        """向所有活跃连接广播一帧；失败连接被注销并清理订阅。"""
        await self._fanout(list(self.active_connections), frame, send_attr="send_frame")

    async def _fanout(
        self, recipients: Any, payload: Any, *, send_attr: str
    ) -> None:
        """向接收者集合逐个发送；单个失败记日志并注销，不中断其余接收者。"""
        for ws in list(recipients):
            try:
                await getattr(ws, send_attr)(payload)
            except Exception:
                logger.warning(
                    "WebSocket 发送失败，注销连接（不影响其余接收者）", exc_info=True
                )
                self.disconnect(ws)
