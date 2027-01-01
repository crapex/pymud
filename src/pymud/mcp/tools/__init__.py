"""MCP 工具注册入口（只读 / 写类 / 管理类）。"""
from __future__ import annotations

from pymud.mcp.tools.admin import build_admin_tools
from pymud.mcp.tools.read import build_read_tools
from pymud.mcp.tools.write import build_write_tools

__all__ = ["build_read_tools", "build_write_tools", "build_admin_tools"]
