"""pymud 标准 MCP 接口（Streamable HTTP）。

对外暴露 `src/pymud/mcp/`：协议适配与权限收敛层，业务复用 `core` /
`persistence` 既有入口，不反向依赖 `core` / `ws`。
"""
from __future__ import annotations

from pymud.mcp.server import McpService

__all__ = ["McpService"]
