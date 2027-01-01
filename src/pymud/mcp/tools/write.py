"""MCP 写类工具（P1）：发命令、等待输出、连接与会话生命周期、脚本重载。"""
from __future__ import annotations

import asyncio
from typing import Any

from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.i18n import t
from pymud.mcp.errors import (
    CODE_INVALID_PARAMS,
    ToolBusinessError,
    ok_result,
)
from pymud.mcp.runtime import (
    McpRuntime,
    events_to_entries,
    truncate_texts,
)


def build_write_tools(runtime: McpRuntime) -> dict[str, Any]:
    """构造写类工具表（name → async callable）。"""

    def _require_text(text: str) -> str:
        if not isinstance(text, str) or text == "":
            raise ToolBusinessError(
                CODE_INVALID_PARAMS,
                t("pymud.mcp.error.invalid_params", reason="命令文本不能为空"),
                reason="empty_command",
            )
        return text

    def _execute(session: Any, name: str, text: str) -> None:
        runtime.check_command(text)
        session.record_command(text)
        try:
            runtime.app.pymud.execute_command(text, name, source="mcp")
        except Exception as exc:  # noqa: BLE001 - 命令执行失败映射为 23703
            raise ToolBusinessError(
                ErrorCode.ERR_MUD_COMMAND_FAILED,
                t("pymud.mud.error.command.failed", reason=str(exc)),
                reason="command_failed",
            ) from exc

    async def send_command(name: str, text: str) -> Any:
        """向指定会话发送一条 MUD 命令（先记录命令历史，再执行）。"""
        session = runtime.session(name)
        _require_text(text)
        _execute(session, name, text)
        return ok_result({"session": name, "sent": text})

    async def send_and_wait(
        name: str,
        text: str,
        quiet_ms: int | None = None,
        timeout_seconds: float | None = None,
        max_chars: int | None = None,
    ) -> Any:
        """发送命令并等待会话输出静默后返回新增文本；超时返回 23702。"""
        session = runtime.session(name)
        _require_text(text)
        quiet = (
            runtime.settings.wait_quiet_ms if quiet_ms is None else int(quiet_ms)
        )
        timeout = (
            runtime.settings.wait_timeout_seconds
            if timeout_seconds is None
            else float(timeout_seconds)
        )
        if quiet < 0:
            raise ToolBusinessError(
                CODE_INVALID_PARAMS,
                t("pymud.mcp.error.invalid_params", reason="quiet_ms 不能为负"),
                reason="invalid_quiet_ms",
            )
        if timeout <= 0:
            raise ToolBusinessError(
                CODE_INVALID_PARAMS,
                t("pymud.mcp.error.invalid_params", reason="timeout_seconds 必须为正数"),
                reason="invalid_timeout",
            )

        traces = getattr(session, "_traces", None)
        rng = traces.seq_range if traces is not None else None
        before_seq = rng[1] if rng else 0

        _execute(session, name, text)

        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        quiet_seconds = quiet / 1000.0
        quiet_deadline: float | None = None
        seen = -1
        entries: list[dict[str, Any]] = []
        while True:
            events, _, _ = session.backfill_events(before_seq)
            # 排除本次命令自身的 client_input 回显，只把服务端新输出当作“响应”
            entries = [
                entry
                for entry in events_to_entries(events)
                if entry["kind"] != "client_input"
            ]
            now = loop.time()
            if len(entries) != seen:
                seen = len(entries)
                if seen > 0:
                    quiet_deadline = now + quiet_seconds
            if seen > 0 and quiet_deadline is not None and now >= quiet_deadline:
                break
            if now >= deadline:
                raise ToolBusinessError(
                    ErrorCode.ERR_MUD_TIMEOUT,
                    t("pymud.mud.error.timeout", seconds=timeout),
                    reason="timeout",
                )
            await asyncio.sleep(min(0.02, max(0.0, deadline - now)))

        lines = [entry["text"] for entry in entries]
        lines, truncated = truncate_texts(
            lines, max_chars=runtime.max_chars_for(max_chars)
        )
        return ok_result(
            {
                "session": name,
                "sent": text,
                "lines": lines,
                "from_seq": entries[0]["seq"] if entries else before_seq,
                "to_seq": entries[-1]["seq"] if entries else before_seq,
                "truncated": truncated,
            },
            text="\n".join(lines),
        )

    async def connect_session(
        name: str,
        local_addr: str | None = None,
        proxy: str | None = None,
    ) -> Any:
        """启动指定会话的 MUD 连接（异步调度，不阻塞等待网络握手）。"""
        session = runtime.session(name)
        if local_addr and proxy:
            raise ToolBusinessError(
                CODE_INVALID_PARAMS,
                t(
                    "pymud.mcp.error.invalid_params",
                    reason="local_addr 与 proxy 不能同时指定",
                ),
                reason="address_proxy_conflict",
            )
        session.open(local_addr, proxy)
        return ok_result({"session": name, "started": True})

    async def disconnect_session(name: str) -> Any:
        """断开指定会话的 MUD 连接（未连接时幂等成功）。"""
        session = runtime.session(name)
        was_connected = bool(getattr(session, "connected", False))
        session.disconnect()
        return ok_result({"session": name, "was_connected": was_connected})

    async def create_session(
        name: str,
        host: str,
        port: int,
        encoding: str = "utf-8",
        encoding_errors: str = "ignore",
        address_index: int = -1,
        local_addr: str | None = None,
        proxy: str | None = None,
    ) -> Any:
        """创建一个新的 MUD 会话（不重复创建同名会话）。"""
        if name in runtime.app.pymud.sessions:
            raise ToolBusinessError(
                ErrorCode.ERR_SESSION_NAME_DUPLICATED,
                t(ErrorMessage.ERR_SESSION_NAME_DUPLICATED, name=name),
                reason="duplicate_name",
            )
        if not (1 <= int(port) <= 65535):
            raise ToolBusinessError(
                ErrorCode.ERR_SESSION_PARAM_INVALID,
                t(
                    ErrorMessage.ERR_SESSION_PARAM_INVALID,
                    reason="port 必须在 1..65535 之间",
                ),
                reason="invalid_port",
            )
        if local_addr and proxy:
            raise ToolBusinessError(
                ErrorCode.ERR_SESSION_PARAM_INVALID,
                t(
                    ErrorMessage.ERR_SESSION_PARAM_INVALID,
                    reason="local_addr 与 proxy 不能同时指定",
                ),
                reason="address_proxy_conflict",
            )
        try:
            session = runtime.app.pymud.create_session_from_param(
                name,
                host,
                port,
                encoding,
                encoding_errors,
                address_index,
                local_addr,
                proxy,
            )
        except Exception as exc:  # noqa: BLE001 - 统一映射 23104
            raise ToolBusinessError(
                ErrorCode.ERR_SESSION_CREATE_FAILED,
                t(
                    ErrorMessage.ERR_SESSION_CREATE_FAILED,
                    name=name,
                    reason=str(exc),
                ),
                reason="create_failed",
            ) from exc
        if session is None:
            raise ToolBusinessError(
                ErrorCode.ERR_SESSION_CREATE_FAILED,
                t(ErrorMessage.ERR_SESSION_CREATE_FAILED, name=name),
                reason="create_failed",
            )
        return ok_result({"session": name})

    async def close_session(name: str) -> Any:
        """关闭并移除指定会话（与 REST DELETE 相同的收尾流程）。"""
        runtime.session(name)
        closed = await runtime.app.pymud.close_session_now(name)
        if not closed:
            raise ToolBusinessError(
                ErrorCode.ERR_SESSION_NOT_FOUND,
                t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                reason="session_not_found",
            )
        return ok_result({"session": name, "closed": True})

    async def reload_script(name: str, script_name: str) -> Any:
        """重新加载指定会话的脚本模块（相当于 #reload）。"""
        session = runtime.session(name)
        modules = getattr(session, "modules", {}) or {}
        if script_name not in modules:
            raise ToolBusinessError(
                ErrorCode.ERR_MUD_SCRIPT_FAILED,
                t(
                    "pymud.mud.error.script.failed",
                    reason=f"模块 {script_name} 未加载",
                ),
                reason="script_not_loaded",
            )
        try:
            session.reload_module(script_name)
        except Exception as exc:  # noqa: BLE001
            raise ToolBusinessError(
                ErrorCode.ERR_MUD_SCRIPT_FAILED,
                t("pymud.mud.error.script.failed", reason=str(exc)),
                reason="reload_failed",
            ) from exc
        return ok_result({"session": name, "script": script_name})

    async def unload_script(name: str, script_name: str) -> Any:
        """卸载指定会话的脚本模块（相当于 #unload）。"""
        session = runtime.session(name)
        modules = getattr(session, "modules", {}) or {}
        if script_name not in modules:
            raise ToolBusinessError(
                ErrorCode.ERR_MUD_SCRIPT_FAILED,
                t(
                    "pymud.mud.error.script.failed",
                    reason=f"模块 {script_name} 未加载",
                ),
                reason="script_not_loaded",
            )
        try:
            session.unload_module(script_name)
        except Exception as exc:  # noqa: BLE001
            raise ToolBusinessError(
                ErrorCode.ERR_MUD_SCRIPT_FAILED,
                t("pymud.mud.error.script.failed", reason=str(exc)),
                reason="unload_failed",
            ) from exc
        return ok_result({"session": name, "script": script_name})

    return {
        "send_command": send_command,
        "send_and_wait": send_and_wait,
        "connect_session": connect_session,
        "disconnect_session": disconnect_session,
        "create_session": create_session,
        "close_session": close_session,
        "reload_script": reload_script,
        "unload_script": unload_script,
    }
