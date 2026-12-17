"""WebSocket 处理器基类。

封装 FastAPI WebSocket，提供：
  - authenticate 钩子：连接握手时调用，默认放行；可注入
    ``make_ws_auth_hook`` 工厂产物做 JWT 校验（签名/有效期/用户存在性）。
  - 统一信封收发：发送/接收都基于 {code, message, data} 的 JSON 结构（与 REST 一致）。
  - handle()：由业务子类实现具体消息处理逻辑（消息循环等）。

另有 ``FrameWebSocketHandler``：在本骨架上补帧层——recv 循环 → FrameDispatcher
路由、非法帧转错误上报帧回送、manager 生命周期（登记/注销+订阅清理）。
"""
from __future__ import annotations

import inspect
import json
import logging
from typing import Any, Callable, Awaitable

from fastapi import WebSocket
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from app_framework.response import ApiResponse
from app_framework.websocket.dispatcher import FrameDispatcher
from app_framework.websocket.manager import ConnectionManager
from app_framework.websocket.protocol import WebsocketFrame

logger = logging.getLogger("app_framework.websocket.handler")

# 鉴权钩子签名：接收 WebSocket，返回是否允许连接；支持同步与异步钩子。
AuthHook = Callable[[WebSocket], bool | Awaitable[bool]]

# 错误帧构造器：接收 (错误码, 错误消息)，返回一帧错误上报（type 由业务声明）
ErrorFrameFactory = Callable[[int, str], WebsocketFrame]


class WebSocketHandler:
    """WebSocket 处理器基类。"""

    def __init__(
        self,
        websocket: WebSocket,
        authenticate: AuthHook | None = None,
    ) -> None:
        """初始化处理器。

        参数:
            websocket:   FastAPI 的 WebSocket 连接对象。
            authenticate: 可选鉴权钩子；为 None 时默认放行。
        """
        self.websocket = websocket
        self._auth_hook = authenticate

    async def authenticate(self) -> bool:
        """执行鉴权钩子，返回是否允许连接。

        未提供钩子时默认放行。鉴权钩子可为同步或异步函数，
        以便在连接阶段复用数据库校验。
        """
        if self._auth_hook is None:
            return True
        result = self._auth_hook(self.websocket)
        return bool(await result if inspect.isawaitable(result) else result)

    async def accept(self) -> None:
        """接受 WebSocket 握手。"""
        await self.websocket.accept()

    async def send(self, response: ApiResponse) -> None:
        """以统一信封发送消息。

        参数:
            response: 统一响应对象，会被序列化为 {code, message, data}。
        """
        await self.websocket.send_text(response.model_dump_json())

    async def recv(self) -> dict[str, Any]:
        """接收并解析一条消息为 dict（统一信封结构）。

        返回:
            dict: 解析后的 JSON 对象。
        """
        raw = await self.websocket.receive_text()
        return json.loads(raw)

    async def close(self, code: int = 1000) -> None:
        """关闭连接（best-effort），code 兼容标准 WebSocket 关闭状态。

        底层传输已死时 uvicorn/websockets 可能泄漏异常（典型：客户端在
        opening handshake 完成前断开，legacy close() 裸 await
        transfer_data_task 抛 AttributeError）。关闭失败不能外抛——
        否则会覆盖 handle() 的原始异常、并被 uvicorn 记为 ASGI 错误。
        """
        try:
            await self.websocket.close(code=code)
        except Exception:
            logger.warning("关闭 WebSocket 失败（连接可能已在握手完成前断开），code=%s", code)

    async def handle(self) -> None:
        """业务消息处理逻辑，由子类重写。

        默认实现为空（直接结束）。
        """

    async def run(self) -> None:
        """运行处理器：接受 -> 鉴权 -> 调用业务 handle()。

        鉴权不通过时拒绝握手并关闭。
        """
        await self.accept()
        if not await self.authenticate():
            await self.close(code=1008)
            return
        try:
            await self.handle()
        finally:
            await self.close()


class FrameWebSocketHandler(WebSocketHandler):
    """帧循环处理器：recv 循环 → FrameDispatcher 路由，非法帧转错误上报回送。

    与信封版 ``WebSocketHandler`` 并列的第二种收发风格：帧是顶层 JSON 对象
    （不套统一信封），适合以「帧协议」为中心的业务（订阅/命令/事件推送）。

    生命周期：进入 ``handle()`` 时登记到 manager（若有），退出（含客户端
    断开）时自动注销并清理其全部订阅——单连接异常不影响其他连接。

    非法帧（未知类型 ``KeyError`` / 字段非法 ``ValidationError``）经
    ``error_frame_factory`` 构造错误上报帧回送，连接保持存活；
    未注入 factory 时仅记日志。
    """

    def __init__(
        self,
        websocket: WebSocket,
        *,
        dispatcher: FrameDispatcher,
        manager: ConnectionManager | None = None,
        error_frame_factory: ErrorFrameFactory | None = None,
        invalid_frame_code: int = 10501,
        authenticate: AuthHook | None = None,
    ) -> None:
        """初始化帧处理器。

        参数:
            websocket:          FastAPI 的 WebSocket 连接对象。
            dispatcher:         帧分发器（type → 处理器）。
            manager:            可选连接管理器；提供登记/注销生命周期。
            error_frame_factory: 可选错误帧构造器；为 None 时非法帧只记日志。
            invalid_frame_code: 非法帧回送的错误码（默认 10501 框架 WS 段）。
            authenticate:       可选鉴权钩子；为 None 时默认放行。
        """
        super().__init__(websocket, authenticate)
        self.dispatcher = dispatcher
        self.manager = manager
        self.error_frame_factory = error_frame_factory
        self.invalid_frame_code = invalid_frame_code

    async def send_frame(self, frame: WebsocketFrame) -> None:
        """把一帧序列化成 JSON 文本发给客户端（顶层对象，不套统一信封）。"""
        await self.websocket.send_text(frame.model_dump_json())

    async def handle(self) -> None:
        """接收循环：每收到一帧交给 dispatcher 路由；非法帧回送错误上报。"""
        if self.manager is not None:
            self.manager.connect(self)
        try:
            while True:
                payload = await self.recv()
                try:
                    await self.dispatcher.dispatch(payload, connection=self)
                except (KeyError, ValidationError) as exc:
                    # 信任边界上的客户端输入错误：转错误上报帧回送而非静默丢弃，
                    # 循环继续——单条非法帧不得弄死连接
                    await self._report_invalid_frame(exc)
        except WebSocketDisconnect:
            # 客户端断开连接，正常退出循环
            return
        finally:
            if self.manager is not None:
                self.manager.disconnect(self)

    async def _report_invalid_frame(self, exc: Exception) -> None:
        """构造并回送错误上报帧；未配置 factory 时仅记日志。"""
        if self.error_frame_factory is None:
            logger.warning("非法帧已忽略：%s", exc)
            return
        frame = self.error_frame_factory(self.invalid_frame_code, str(exc))
        await self.send_frame(frame)
