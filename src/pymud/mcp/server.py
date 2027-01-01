"""MCP 服务装配：MCPServer、权限闸、审计、鉴权中间件与 session manager 生命周期。"""
from __future__ import annotations

import functools
import logging
from contextlib import AsyncExitStack
from typing import Any

from mcp.server.mcpserver import MCPServer

from pymud.i18n import t
from pymud.mcp.audit import AuditLogger
from pymud.mcp.auth import McpAuthMiddleware, Principal, current_principal
from pymud.mcp.errors import (
    CODE_AUDIT_FAILED,
    CODE_INTERNAL_ERROR,
    CODE_PERMISSION_DENIED,
    ToolBusinessError,
    error_result,
)
from pymud.mcp.prompts import register_prompts
from pymud.mcp.resources import register_resources
from pymud.mcp.runtime import McpRuntime
from pymud.mcp.tools import build_admin_tools, build_read_tools, build_write_tools

logger = logging.getLogger(__name__)


class McpService:
    """一个 PymudFastAPIApp 对应一个 MCP 服务实例（挂载在 `mcp.path`）。"""

    def __init__(self, fastapi_app: Any, settings: Any, all_settings: Any) -> None:
        self.app = fastapi_app
        self.settings = settings
        self.all_settings = all_settings
        self.audit = AuditLogger()
        self.runtime = McpRuntime(fastapi_app, settings)
        self.server = MCPServer(
            name="pymud",
            instructions=(
                "PyMUD MCP 服务：读取会话状态与终端输出、检索历史事件、"
                "发送 MUD 命令并管理会话 / 脚本对象。"
            ),
            version=str(
                getattr(getattr(all_settings, "fastapi", None), "api_version", "")
            ),
        )
        self._register_tools()
        register_resources(self.server, self.runtime)
        register_prompts(self.server, self.runtime)
        # 直接注册为精确路径 Route（而非 mount("/mcp")）——Starlette 的 Mount
        # 只匹配带尾斜杠的 `/mcp/{path:path}`，`POST /mcp` 会落到 SPA StaticFiles
        # 得到 405。这里让子应用路由路径与挂载路径一致，由 app.py 直接挂 Route。
        # host="0.0.0.0" 关闭 SDK 默认仅 localhost 生效的 Host 校验。
        self.http_app = self.server.streamable_http_app(
            streamable_http_path=settings.path,
            host="0.0.0.0",
        )
        self.asgi_app = McpAuthMiddleware(self.http_app, fastapi_app=fastapi_app)
        self._lifespan_stack: AsyncExitStack | None = None

    # ------------------------------------------------------------------ 工具注册

    def _register_tools(self) -> None:
        read_tools = build_read_tools(self.runtime)
        write_tools = build_write_tools(self.runtime)
        admin_tools = build_admin_tools(self.runtime)

        for name, fn in read_tools.items():
            self._register_tool(name, fn, mutating=False)
        for name, fn in write_tools.items():
            self._register_tool(name, fn, mutating=True)
        for name, fn in admin_tools.items():
            self._register_tool(name, fn, mutating=True)

    def _gate(self, name: str, mutating: bool) -> Any | None:
        """返回错误结果（若被权限闸拦截），放行返回 None。"""
        if not mutating:
            return None
        if self.settings.read_only:
            return error_result(
                CODE_PERMISSION_DENIED,
                t("pymud.mcp.error.read_only"),
                reason="read_only",
            )
        allowed = list(self.settings.allow_write_tools or [])
        if "*" not in allowed and name not in allowed:
            return error_result(
                CODE_PERMISSION_DENIED,
                t("pymud.mcp.error.tool_not_allowed", tool=name),
                reason="tool_not_allowed",
            )
        return None

    def _audit(self, name: str, arguments: dict[str, Any]) -> None:
        if not self.settings.audit_log:
            return
        principal = current_principal() or Principal(kind="unknown", subject="unknown")
        self.audit.record(
            principal_kind=principal.kind,
            principal=principal.subject,
            tool=name,
            arguments=dict(arguments),
        )

    def _register_tool(self, name: str, fn: Any, *, mutating: bool) -> None:
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                argued = dict(kwargs)
                if args:
                    argued["_args"] = args
                gated = self._gate(name, mutating)
                if gated is not None:
                    return gated
                try:
                    self._audit(name, argued)
                except Exception:  # noqa: BLE001 - 审计策略：写类 fail-closed / 读类 fail-open
                    if mutating:
                        return error_result(
                            CODE_AUDIT_FAILED,
                            t("pymud.mcp.error.audit_failed"),
                            reason="audit_failed",
                        )
                    logger.exception("MCP 读类工具审计日志写入失败（%s）", name)
                return await fn(*args, **kwargs)
            except ToolBusinessError as exc:
                return error_result(
                    exc.code,
                    exc.message,
                    reason=exc.reason,
                    data=exc.data,
                )
            except Exception:  # noqa: BLE001 - 不向客户端泄露内部异常
                logger.exception("MCP 工具执行失败：%s", name)
                return error_result(
                    CODE_INTERNAL_ERROR,
                    t("pymud.mcp.error.internal"),
                    reason="internal",
                )

        self.server.tool(name=name, description=fn.__doc__)(wrapper)

    # ------------------------------------------------------------------ 生命周期

    async def start(self) -> None:
        """启动 MCP session manager（挂载子应用不会自动跑其 lifespan）。"""
        if self._lifespan_stack is not None:
            return
        stack = AsyncExitStack()
        await stack.enter_async_context(self.server.session_manager.run())
        self._lifespan_stack = stack

    async def close(self) -> None:
        """关闭 MCP session manager（幂等）。"""
        stack = self._lifespan_stack
        self._lifespan_stack = None
        if stack is not None:
            await stack.aclose()
