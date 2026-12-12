"""核心层出站端口：core 声明「需要谁做什么」，实现由 app 层注入。

依赖倒置（ports & adapters）
----------------------------
重构前 core（``Session`` / ``PyMudApp``）通过 ``self.fastapi.ws.xxx`` 两级
属性穿透调用 WS 实现，而 WS 层又反向引用 core 的 ``Session``——双向依赖，
core 无法脱离 WS 单独测试。

本模块把「下行投递」抽成 Protocol：

- 抽象定义在**使用方**（core），不在实现方（ws）——
  实现方新增能力不必回头改 core；
- 接口按使用者收窄：``Session`` 只拿会话级两个方法，
  ``PyMudApp`` 才拿应用级全套（见 ``AppEventPublisher``）；
- Protocol 是结构化子类型：实现方**无需继承**，
  ``MudWSManager`` 天然满足，测试替身也只是普通类。

依赖方向由此固定为「app 装配 → {core, ws}」，core 与 ws 之间不再互相引用。

风格先例：单方法窄回调用类型别名（``models/trace.py`` 的 ``TracePublisher =
Callable[[Trace], None]``）；多方法能力用 Protocol（本模块）。
两者意图相同——**契约定义在使用方，不让下游概念渗进来**。
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from pymud.event import MudEvent
from pymud.models.sessions import SessionStateList


@runtime_checkable
class SessionEventPublisher(Protocol):
    """会话事件下行投递端口（``Session`` 需要的全部能力）。"""

    async def publish_event(self, session_id: str, event: MudEvent) -> None:
        """把事件广播给订阅了该会话的连接。"""
        ...

    async def publish_app_message(self, session_id: str, event: MudEvent) -> bool:
        """把应用级消息广播给所有连接；返回是否实时发出（False = 进离线缓冲）。"""
        ...


@runtime_checkable
class AppEventPublisher(SessionEventPublisher, Protocol):
    """应用级事件端口（``PyMudApp`` 需要的全部能力）。"""

    async def publish_sessions(self, state: SessionStateList) -> None:
        """广播会话状态快照。"""
        ...

    async def publish_close_request(
        self, request_id: str, action: str, sessions: list[str]
    ) -> None:
        """广播关闭确认请求。"""
        ...

    def subscriber_count(self, topic: str) -> int:
        """返回指定主题的订阅连接数。"""
        ...
