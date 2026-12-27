"""ws 层依赖的应用侧能力契约。

ws 层是「入站适配器」：它接收客户端帧、调用 core 的公开方法、把 core 的
事件翻成下行帧。本模块用 Protocol 描述 ws 层真正需要的那几个能力，
让 ws 层不必 import ``pymud.app`` / ``pymud.core`` 的具体类——
依赖方向因此固定为「app / core 提供实现，ws 只认能力」。

与 ``core/ports.py`` 是一对镜像端口：

- ``core/ports.py``：core 声明「下行投递要谁做什么」（出站）；
- 本模块：ws 声明「入站处理要 app 提供什么」（入站）。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from app_framework.websocket.manager import ConnectionManager

from pymud.event import MudEvent
from pymud.ws.protocol import MudFrame


class SessionHandle(Protocol):
    """ws 层对单个会话的全部要求（core 的 ``Session`` 天然满足）。"""

    def record_command(self, command: str) -> None:
        """把命令记入会话命令历史。"""
        ...

    def setVariable(self, name: str, value: Any) -> None:  # noqa: N802 - 对齐 Session API
        """设置会话变量（系统变量 ``%copy`` 等由处理器写入）。"""
        ...

    def set_ignore(self, enabled: bool) -> None:
        """设置本会话的全局忽略触发器开关。"""
        ...

    def backfill_events(self, since_seq: int) -> tuple[list[MudEvent], int, int]:
        """按 since_seq 计算补发范围。"""
        ...

    def status_backfill(self) -> Any:
        """返回状态窗口当前内容；无内容返回 None。"""
        ...

    def overview_backfill(self) -> Any:
        """返回概览内容；无内容返回 None。"""
        ...


class MudCore(Protocol):
    """ws 层需要的 MUD 核心能力（由 core 的 ``PyMudApp`` 提供）。"""

    @property
    def sessions(self) -> Mapping[str, SessionHandle]:
        """已注册会话表。"""
        ...

    def execute_command(
        self,
        text: str,
        session: str | None = None,
        *,
        source: str | None = None,
    ) -> Any:
        """把命令交给指定会话执行；``source=command_line`` 才会受 verbatim 影响。"""
        ...

    def resolve_close_confirmation(self, request_id: str, confirmed: bool) -> bool:
        """登记关闭确认答复；返回该答复是否被接受。"""
        ...

    def set_client_runtime_setting(self, key: str, value: Any) -> bool:
        """修改 L2 运行时全局客户端开关；成功返回 True。"""
        ...


class FrameConnection(Protocol):
    """ws 层对连接对象的全部要求（框架的 ``MudWSHandler`` 天然满足）。"""

    async def send_frame(self, frame: MudFrame) -> None:
        """把一帧发给客户端。"""
        ...


class WsApp(Protocol):
    """ws 层需要的应用门面（由 app 的 ``PymudFastAPIApp`` 提供）。"""

    @property
    def pymud(self) -> MudCore:
        """MUD 侧核心对象。"""
        ...

    @property
    def ws(self) -> ConnectionManager:
        """WS 连接管理器（房间订阅与广播）。"""
        ...
