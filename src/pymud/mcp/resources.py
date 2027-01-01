"""MCP Resources：`pymud://` URI 资源（只读）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver.exceptions import ResourceNotFoundError

from pymud.errorcode import ErrorMessage
from pymud.i18n import t
from pymud.mcp.runtime import McpRuntime


def help_root() -> Path:
    """帮助文档 Markdown 源码目录（源码树 `docs/help`；包安装时可能不存在）。"""
    return Path(__file__).resolve().parents[3] / "docs" / "help"


def read_help_text(topic: str) -> str:
    """读取一个帮助主题的 Markdown 文本；路径越界 / 不存在抛 ResourceNotFoundError。"""
    root = help_root().resolve()
    cleaned = str(topic).strip().lstrip("/")
    if not cleaned:
        raise ResourceNotFoundError(t("pymud.mcp.error.help_not_found", topic=topic))
    candidate = root / cleaned
    if not candidate.suffix:
        candidate = candidate.with_suffix(".md")
    try:
        resolved = candidate.resolve()
        resolved.relative_to(root)
    except (ValueError, OSError) as exc:
        raise ResourceNotFoundError(
            t("pymud.mcp.error.help_not_found", topic=topic)
        ) from exc
    if not resolved.is_file():
        raise ResourceNotFoundError(t("pymud.mcp.error.help_not_found", topic=topic))
    return resolved.read_text(encoding="utf-8")


def register_resources(server: Any, runtime: McpRuntime) -> None:
    """把只读资源注册到 MCPServer。"""

    @server.resource(
        "pymud://sessions",
        name="sessions",
        description="会话列表与连接状态",
        mime_type="application/json",
    )
    async def sessions_resource() -> str:
        items = []
        for name, session in runtime.app.pymud.sessions.items():
            items.append(
                {
                    "name": name,
                    "connected": bool(getattr(session, "connected", False)),
                    "ignore": bool(getattr(session, "ignore", False)),
                }
            )
        return json.dumps({"sessions": items}, ensure_ascii=False)

    @server.resource(
        "pymud://config",
        name="config",
        description="当前生效配置（密钥与密码已脱敏）",
        mime_type="application/json",
    )
    async def config_resource() -> str:
        return json.dumps(runtime.mask_config(), ensure_ascii=False)

    def _session(name: str) -> Any:
        session = runtime.app.pymud.sessions.get(name)
        if session is None:
            raise ResourceNotFoundError(
                t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name)
            )
        return session

    @server.resource(
        "pymud://session/{name}/output",
        name="session-output",
        description="会话最近输出（纯文本，已去 ANSI）",
        mime_type="text/plain",
    )
    async def session_output_resource(name: str) -> str:
        session = _session(name)
        data = runtime.read_output(session, lines=200)
        return "\n".join(data["lines"])

    @server.resource(
        "pymud://session/{name}/status",
        name="session-status",
        description="会话状态栏与概览快照",
        mime_type="application/json",
    )
    async def session_status_resource(name: str) -> str:
        session = _session(name)
        status_fn = getattr(session, "status_payload", None)
        overview_fn = getattr(session, "overview_payload", None)
        payload = {
            "session": name,
            "connected": bool(getattr(session, "connected", False)),
            "ignore": bool(getattr(session, "ignore", False)),
            "status": status_fn() if callable(status_fn) else None,
            "overview": overview_fn() if callable(overview_fn) else None,
        }
        return json.dumps(payload, ensure_ascii=False, default=str)

    @server.resource(
        "pymud://session/{name}/scripts",
        name="session-scripts",
        description="会话已加载脚本模块清单",
        mime_type="application/json",
    )
    async def session_scripts_resource(name: str) -> str:
        session = _session(name)
        modules = getattr(session, "modules", {}) or {}
        return json.dumps(
            {"session": name, "scripts": list(modules.keys())}, ensure_ascii=False
        )

    @server.resource(
        "pymud://help/{+topic}",
        name="help-topic-greedy",
        description="内置帮助文档片段（支持多级路径）",
        mime_type="text/markdown",
    )
    @server.resource(
        "pymud://help/{topic}",
        name="help-topic",
        description="内置帮助文档片段",
        mime_type="text/markdown",
    )
    async def help_topic_resource(topic: str) -> str:
        return read_help_text(topic)
