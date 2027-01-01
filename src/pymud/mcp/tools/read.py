"""MCP 只读工具（P0）：会话状态、增量输出、事件检索、对象清单、配置。"""
from __future__ import annotations

import asyncio
import sqlite3
from typing import Any

from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.i18n import t
from pymud.mcp.errors import (
    CODE_INVALID_COMBINATION,
    CODE_INVALID_PARAMS,
    ToolBusinessError,
    ok_result,
)
from pymud.mcp.runtime import McpRuntime, parse_iso_ns
from pymud.persistence.paths import find_session_db, sessions_root
from pymud.persistence.store import query_events

_ALLOWED_KINDS = {
    "server_text",
    "server_gmcp",
    "server_msdp",
    "server_mssp",
    "client_input",
    "info",
    "telnet_command",
    "watcher_fired",
    "connection_opened",
    "connection_closed",
}
_OBJECT_KINDS = ("trigger", "alias", "command", "timer", "watcher", "gmcp")


def _call_or_value(obj: Any, attr: str) -> Any:
    value = getattr(obj, attr, None)
    return value() if callable(value) else value


def _patterns_of(obj: Any) -> Any:
    patterns = getattr(obj, "patterns", "")
    if isinstance(patterns, (list, tuple)):
        return [str(item) for item in patterns]
    return str(patterns) if patterns is not None else ""


def _serialize_object(kind: str, obj: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(getattr(obj, "id", "")),
        "group": str(getattr(obj, "group", "") or ""),
        "enabled": bool(getattr(obj, "enabled", False)),
        "priority": getattr(obj, "priority", None),
        "timeout": getattr(obj, "timeout", None),
        "one_shot": bool(getattr(obj, "oneShot", False)),
    }
    if kind in {"trigger", "alias", "command", "gmcp"}:
        data["patterns"] = _patterns_of(obj)
    if kind == "watcher":
        data["policy"] = getattr(obj, "policy", None)
        data["condition"] = str(getattr(obj, "condition", ""))
    return data


def build_read_tools(runtime: McpRuntime) -> dict[str, Any]:
    """构造只读工具表（name → async callable）。"""

    async def list_sessions() -> Any:
        """列出全部会话及其连接状态。"""
        items = []
        for name, session in runtime.app.pymud.sessions.items():
            items.append(
                {
                    "name": name,
                    "connected": bool(getattr(session, "connected", False)),
                    "ignore": bool(getattr(session, "ignore", False)),
                    "duration": _call_or_value(session, "duration"),
                    "idletime": _call_or_value(session, "idletime"),
                }
            )
        return ok_result({"sessions": items})

    async def get_session_status(name: str) -> Any:
        """读取指定会话的连接状态、状态面板与概览快照。"""
        session = runtime.session(name)
        status = None
        overview = None
        status_fn = getattr(session, "status_payload", None)
        if callable(status_fn):
            status = status_fn()
        overview_fn = getattr(session, "overview_payload", None)
        if callable(overview_fn):
            overview = overview_fn()
        return ok_result(
            {
                "session": name,
                "connected": bool(getattr(session, "connected", False)),
                "ignore": bool(getattr(session, "ignore", False)),
                "duration": _call_or_value(session, "duration"),
                "idletime": _call_or_value(session, "idletime"),
                "status": status,
                "overview": overview,
            }
        )

    async def read_session_output(
        name: str,
        since_seq: int | None = None,
        lines: int | None = None,
        max_chars: int | None = None,
    ) -> Any:
        """读取会话最近输出（纯文本，已去 ANSI）；可用 since_seq 增量或 lines 取最后若干行。"""
        if since_seq is not None and lines is not None:
            raise ToolBusinessError(
                CODE_INVALID_COMBINATION,
                t(
                    "pymud.mcp.error.invalid_combination",
                    reason="since_seq 与 lines 不能同时指定",
                ),
                reason="since_seq_and_lines",
            )
        session = runtime.session(name)
        if since_seq is None and lines is None:
            lines = 100
        data = runtime.read_output(
            session, since_seq=since_seq, lines=lines, max_chars=max_chars
        )
        payload = {
            "session": name,
            "lines": data["lines"],
            "from_seq": data["from_seq"],
            "to_seq": data["to_seq"],
            "truncated": data["truncated"],
            "missing_before": data["missing_before"],
        }
        return ok_result(payload, text="\n".join(data["lines"]))

    async def search_session_events(
        name: str,
        q: str | None = None,
        kinds: list[str] | None = None,
        since: str | None = None,
        until: str | None = None,
        q_mode: str = "raw",
        limit: int = 100,
        offset: int = 0,
        order: str = "asc",
    ) -> Any:
        """在会话持久化库中检索历史事件（支持全文 / kind / 时间窗 / 序号分页）。"""
        cfg = runtime.all_settings.persistence
        db_path = None
        if cfg.enabled:
            root = sessions_root(
                runtime.all_settings.fastapi.files_root_dir, cfg.dir
            )
            db_path = find_session_db(root, name)
        session_known = name in runtime.app.pymud.sessions
        if db_path is None:
            if not session_known:
                raise ToolBusinessError(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                    reason="session_not_found",
                )
            return ok_result(
                {
                    "session": name,
                    "persistence": False,
                    "items": [],
                    "total": 0,
                    "limit": limit,
                    "offset": offset,
                    "has_more": False,
                }
            )

        try:
            if limit < 1 or offset < 0:
                raise ValueError("limit / offset 非法")
            if order not in ("asc", "desc"):
                raise ValueError("order 非法")
            if q_mode not in ("raw", "text"):
                raise ValueError("q_mode 非法")
            if kinds:
                invalid = [item for item in kinds if item not in _ALLOWED_KINDS]
                if invalid:
                    raise ValueError("kind 不在允许范围内")
            since_ns = parse_iso_ns(since, "since")
            until_ns = parse_iso_ns(until, "until")
        except ValueError as exc:
            raise ToolBusinessError(
                ErrorCode.ERR_PERSISTENCE_QUERY_INVALID,
                t(ErrorMessage.ERR_PERSISTENCE_QUERY_INVALID),
                reason="invalid_query",
                data={"detail": str(exc)},
            ) from exc

        effective_limit = min(limit, 5000)
        try:
            items, total = await asyncio.to_thread(
                query_events,
                db_path,
                since_ns=since_ns,
                until_ns=until_ns,
                kinds=list(kinds) if kinds else None,
                query=q or None,
                query_mode=q_mode,
                limit=effective_limit,
                offset=offset,
                order=order,
            )
        except sqlite3.Error as exc:
            raise ToolBusinessError(
                ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
                reason="db_unreadable",
            ) from exc
        except Exception as exc:  # noqa: BLE001 - 不泄露内部异常
            raise ToolBusinessError(
                ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                reason="unknown",
            ) from exc
        return ok_result(
            {
                "session": name,
                "persistence": True,
                "items": items,
                "total": total,
                "limit": effective_limit,
                "offset": offset,
                "has_more": offset + len(items) < total,
            }
        )

    async def list_session_objects(
        name: str, kind: str | None = None
    ) -> Any:
        """列出会话的触发器 / 别名 / 命令 / 定时器 / 条件订阅（watcher）。"""
        session = runtime.session(name)
        if kind is not None and kind not in _OBJECT_KINDS:
            raise ToolBusinessError(
                CODE_INVALID_PARAMS,
                t(
                    "pymud.mcp.error.invalid_params",
                    reason=f"kind 必须是 {', '.join(_OBJECT_KINDS)} 之一",
                ),
                reason="invalid_kind",
            )
        sources = {
            "trigger": getattr(session, "tris", {}),
            "alias": getattr(session, "alis", {}),
            "command": getattr(session, "cmds", {}),
            "timer": getattr(session, "timers", {}),
            "watcher": getattr(session, "wris", {}),
            "gmcp": getattr(session, "gmcp", {}),
        }
        selected = [kind] if kind is not None else list(_OBJECT_KINDS)
        objects: dict[str, list[dict[str, Any]]] = {}
        for key in selected:
            container = sources.get(key) or {}
            try:
                items = list(container.values())
            except Exception:  # noqa: BLE001 - 非映射时退回空表
                items = []
            objects[key] = [_serialize_object(key, item) for item in items]
        return ok_result({"session": name, "objects": objects})

    async def list_scripts(name: str) -> Any:
        """列出指定会话已加载的脚本模块清单。"""
        session = runtime.session(name)
        modules = getattr(session, "modules", {}) or {}
        return ok_result({"session": name, "scripts": list(modules.keys())})

    async def get_config() -> Any:
        """读取当前生效配置（密钥与密码已脱敏为 null）。"""
        return ok_result({"config": runtime.mask_config()})

    return {
        "list_sessions": list_sessions,
        "get_session_status": get_session_status,
        "read_session_output": read_session_output,
        "search_session_events": search_session_events,
        "list_session_objects": list_session_objects,
        "list_scripts": list_scripts,
        "get_config": get_config,
    }
