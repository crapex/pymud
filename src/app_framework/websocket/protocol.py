"""WS 帧协议机制：帧基类、注册表与通用帧字段模板。

从 pymud 的 ``MudFrame`` / ``FRAME_MODELS`` / ``parse_frame`` 提取的通用层：
业务项目继承 ``WebsocketFrame`` 声明自己的帧模型，注册进 ``FrameRegistry``，
由 ``FrameDispatcher`` 按 ``type`` 解析并路由。

框架不绑死任何帧 type 前缀——``ErrorReportFrame`` / ``HeartbeatFrame`` 只是
字段结构模板，``type`` 的 ``Literal[...]`` 由业务子类覆写声明。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Mapping

from pydantic import BaseModel, ConfigDict, Field


class WebsocketFrame(BaseModel):
    """WS 帧基类。

    ``extra="forbid"``——帧来自浏览器（信任边界），未知字段一律拒绝而非静默丢弃。
    子类必须以 ``Literal[...]`` 收窄 ``type`` 并给出默认值，例如::

        class PingFrame(WebsocketFrame):
            type: Literal["demo.ping"] = "demo.ping"
            seq: int
    """

    model_config = ConfigDict(extra="forbid")

    type: str


class ErrorReportFrame(WebsocketFrame):
    """错误上报帧字段模板（``code`` + ``message`` + 可选 ``details``）。

    子类必须以 ``Literal[...]`` 收窄 ``type``，例如::

        class MyErrorReport(ErrorReportFrame):
            type: Literal["my.error.report"] = "my.error.report"
    """

    code: int
    message: str
    details: dict[str, Any] | None = None


class HeartbeatFrame(WebsocketFrame):
    """心跳帧字段模板（``ts`` 默认取当前 UTC 时间）。

    同样要求子类以 ``Literal[...]`` 收窄 ``type``。
    """

    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


#: 把一帧写给某条 WS 连接的发送器（由 ``WebSocketHandler.send_frame`` 一类方法满足）
FrameSender = Callable[[WebsocketFrame], Awaitable[None]]


class FrameRegistry:
    """帧 ``type`` → 帧模型 的注册表与解析入口。

    ``parse`` 的信任边界契约（与 pymud 既有 ``parse_frame`` 一致）：
    未知帧类型抛 ``KeyError``；字段非法抛 pydantic ``ValidationError``。
    两者由 handler 层统一转错误上报帧回送。
    """

    def __init__(self) -> None:
        self._models: dict[str, type[WebsocketFrame]] = {}

    def register(self, frame_type: str, model: type[WebsocketFrame]) -> None:
        """注册帧模型。同 type 换绑不同模型抛 ValueError（掩盖拼写错误）；
        重复注册同一模型幂等。"""
        existing = self._models.get(frame_type)
        if existing is not None and existing is not model:
            raise ValueError(f"帧类型 {frame_type!r} 已注册为 {existing.__name__}")
        self._models[frame_type] = model

    def parse(self, payload: Mapping[str, Any]) -> WebsocketFrame:
        """按 ``payload["type"]`` 解析成对应帧模型。"""
        return self._models[payload["type"]].model_validate(payload)

    def __contains__(self, frame_type: object) -> bool:
        return frame_type in self._models
