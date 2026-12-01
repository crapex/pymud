"""文件管理 WebSocket 事件中心与订阅端点。

事件中心（FilesEventHub）由 REST 路由在 lock/unlock/save/upload 时调用
publish() 广播事件；/ws/files-events 端点把事件以统一信封推送给订阅者。
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket

from app_framework.response import ApiResponse


class FilesEventHub:
    """进程内文件事件中心：REST 侧发布，WebSocket 侧订阅。"""

    def __init__(self) -> None:
        # 全部订阅者队列
        self._subscribers: list[asyncio.Queue] = []

    def publish(self, event: str, path: str, user: str) -> None:
        """发布一条文件操作事件（非阻塞投递到所有订阅者队列）。

        参数:
            event: 事件类型（lock/unlock/save/upload）。
            path:  文件相对路径。
            user:  操作者用户名。
        """
        payload = ApiResponse(
            code=0,
            message="file_event",
            data={
                "event": event,
                "path": path,
                "user": user,
                "time": datetime.now(timezone.utc).isoformat(),
            },
        )
        text = payload.model_dump_json()
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(text)
            except asyncio.QueueFull:
                # 订阅者队列满时丢弃该条事件，避免阻塞文件操作
                pass

    def subscribe(self) -> asyncio.Queue:
        """注册一个订阅者队列。"""
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        """移除订阅者队列。"""
        if queue in self._subscribers:
            self._subscribers.remove(queue)


def create_files_event_hub() -> FilesEventHub:
    """创建事件中心实例。"""
    return FilesEventHub()


def ws_events_router(hub: FilesEventHub) -> APIRouter:
    """构造事件订阅 WebSocket 端点（/ws/files-events）。"""
    router = APIRouter()

    @router.websocket("/ws/files-events")
    async def files_events(websocket: WebSocket) -> None:
        """接受连接后持续把事件中心的消息推送给客户端。"""
        await websocket.accept()
        queue = hub.subscribe()
        try:
            while True:
                text = await queue.get()
                await websocket.send_text(text)
        except Exception:
            # 连接关闭或异常时退出循环
            pass
        finally:
            hub.unsubscribe(queue)

    return router
