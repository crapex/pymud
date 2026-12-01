"""周期心跳发送器：按固定间隔向全部活跃连接广播心跳帧。

帧类型与间隔完全由业务注入（框架不绑死任何 type 前缀）；单连接发送
失败由 ``ConnectionManager`` 容错隔离，心跳循环不受影响。
"""
from __future__ import annotations

import asyncio
from typing import Callable

from app_framework.websocket.manager import ConnectionManager
from app_framework.websocket.protocol import WebsocketFrame


class HeartbeatSender:
    """按固定间隔向 manager 的全部活跃连接广播心跳帧。"""

    def __init__(
        self,
        manager: ConnectionManager,
        frame_factory: Callable[[], WebsocketFrame],
        *,
        interval: float,
    ) -> None:
        """初始化心跳发送器。

        参数:
            manager:       连接管理器（广播目标 = 其全部活跃连接）。
            frame_factory: 每次心跳调用一次，返回一帧心跳帧。
            interval:      广播间隔（秒），必须为正数。
        """
        if interval <= 0:
            raise ValueError("心跳间隔必须为正数（关闭心跳请在参数层用 0 表达）")
        self.manager = manager
        self.frame_factory = frame_factory
        self.interval = interval

    async def run(self) -> None:
        """循环：sleep interval → 广播一帧；任务被 cancel 即退出。"""
        while True:
            await asyncio.sleep(self.interval)
            await self.manager.broadcast_frame(self.frame_factory())
