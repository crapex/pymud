"""MCP 工具层的错误模型与结果构造。

业务码复用框架基线 `10xxx` 与 pymud 现有 `23xxx`（方案 A：不新增模块）：
- 协议层 JSON-RPC 负码由 SDK 处理，不占业务码位；
- 工具层失败返回 `isError=true` 且 `structuredContent.code` 携带五位业务码；
- 成功返回 `code=0` 与结构化载荷，文本内容同时携带可读信息。
"""
from __future__ import annotations

import json
from typing import Any

from mcp.types import CallToolResult, TextContent

# ── 框架基线段（10xxx）：不写入 pymud.errorcode.ErrorCode，避免撞门禁/重复定义 ──
CODE_INVALID_PARAMS = 10001
CODE_INVALID_COMBINATION = 10008
CODE_TOKEN_MISSING = 10202
CODE_TOKEN_EXPIRED = 10203
CODE_TOKEN_INVALID = 10204
CODE_PERMISSION_DENIED = 10205
CODE_SERVICE_TOKEN_ERROR = 10206
CODE_AUDIT_FAILED = 10803
CODE_INTERNAL_ERROR = 10901


class ToolBusinessError(Exception):
    """可预期的工具业务失败（映射为 `isError=true` 的结构化结果）。"""

    def __init__(
        self,
        code: int,
        message: str,
        *,
        reason: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.reason = reason
        self.data = data or {}


def ok_result(payload: dict[str, Any], *, text: str | None = None) -> CallToolResult:
    """构造成功结果：`code=0` + 结构化载荷；文本默认是载荷 JSON。"""
    structured = {"code": 0, **payload}
    if text is None:
        text = json.dumps(structured, ensure_ascii=False, default=str)
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=structured,
    )


def error_result(
    code: int,
    message: str,
    *,
    reason: str | None = None,
    data: dict[str, Any] | None = None,
) -> CallToolResult:
    """构造工具失败结果：`isError=true`，文本同时带码值（兼容只读 content 的客户端）。"""
    structured: dict[str, Any] = {"code": code, "message": message}
    if reason is not None:
        structured["reason"] = reason
    if data:
        structured.update(data)
    return CallToolResult(
        content=[TextContent(type="text", text=f"[{code}] {message}")],
        structured_content=structured,
        is_error=True,
    )
