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

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from pymud.event import MudEventLike
from pymud.models.sessions import SessionStateList

if TYPE_CHECKING:
    from pymud.extras.observable import VarChangedEvent
    from pymud.models.trace import Trace


@runtime_checkable
class SessionEventPublisher(Protocol):
    """会话事件下行投递端口（``Session`` 需要的全部能力）。

    投递入口是**同步入队**：调用方（会话事件循环）不再为每条事件
    ``create_task``；真正的异步发送由 ws 适配器内部队列负责。
    """

    def subscriber_count(self, topic: str) -> int:
        """返回指定主题的订阅连接数（0 → 可短路，不构造/不发送事件）。"""
        ...

    def publish_event(self, session_id: str, event: MudEventLike) -> None:
        """把事件入队，由发送适配器广播给订阅了该会话的连接。"""
        ...

    def publish_app_message(self, session_id: str, event: MudEventLike) -> bool:
        """把应用级消息入队广播给所有连接；返回是否实时发出（False = 进离线缓冲）。"""
        ...

    def publish_message_show(
        self,
        *,
        dialog_id: str,
        session: str,
        title: str,
        text: str,
    ) -> bool:
        """全局广播 ``#message`` 模态提示帧；无在线连接时丢弃（不缓冲），返回是否已入队。"""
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

    async def publish_resource_usage(
        self,
        *,
        rss_bytes: int | None,
        cpu_percent: float | None,
        cpu_count: int,
        sampled_at: int,
    ) -> None:
        """广播进程资源采样（全局所有连接；无连接时不积压离线数据）。"""
        ...


@runtime_checkable
class SessionPersistencePort(Protocol):
    """会话数据持久化端口（``Session`` 需要的全部能力）。

    实现由 app 层注入（``pymud.persistence.SessionSink``），core 不认识 SQLite。
    ``record_*`` / ``snapshot_variables`` 都是同步、零阻塞的入队操作；
    开关门控（总开关 / trace / variables / changelog）由实现方内部决定。
    """

    @property
    def enabled(self) -> bool:
        """当前是否处于可写状态（总开关 ∧ 运行时开关）。"""
        ...

    def set_enabled(self, enabled: bool) -> None:
        """运行时开关（``#persist on/off``）。"""
        ...

    @property
    def db_name(self) -> str:
        """本会话数据库文件名（如 ``demo.db``，用于用户可见提示）。"""
        ...

    @property
    def trace_enabled(self) -> bool:
        """本会话运行时 trace 落库开关（默认取配置，可由默认 Logger 切换）。"""
        ...

    def set_trace_enabled(self, enabled: bool) -> None:
        """切换本会话运行时 trace 落库开关（不影响持久化配置）。"""
        ...

    def record_trace(self, trace: "Trace") -> None:
        """记录一条 Trace（已按配置裁剪 / 脱敏 / 排除）。"""
        ...

    def record_logger_log(
        self,
        logger: str,
        content: str,
        *,
        run: str = "",
        raw: bool = False,
        ts_ns: int | None = None,
    ) -> None:
        """记录一条命名 Logger 日志（同步入队，零阻塞）。"""
        ...

    def clear_logger_stream(self, logger: str, run: str = "") -> None:
        """清空指定 Logger 流（``mode="w"`` 启用时调用；按队列顺序执行）。"""
        ...

    def logger_log_index(self) -> list[dict[str, Any]]:
        """读取 logger_logs 概况（供 ``#log show`` 汇总展示）。"""
        ...

    def record_var_change(self, event: "VarChangedEvent") -> None:
        """记录一次变量变化（变更日志开关打开时才写）。"""
        ...

    def snapshot_variables(self, variables: Mapping[str, Any]) -> bool:
        """整表替换变量快照（是否实际入队由实现返回）。"""
        ...

    def max_seq(self) -> int:
        """已落库的最大 Trace 序号（重启续接用；空库返回 0）。"""
        ...

    def load_variables(self) -> dict[str, Any]:
        """读取变量快照（重启自动加载用；未启用 / 空库返回 {}）。"""
        ...

    async def close(self) -> None:
        """冲刷队列并关闭底层连接。"""
        ...
