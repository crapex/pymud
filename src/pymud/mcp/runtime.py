"""MCP 工具共享运行时：会话查找、输出读取与截断、配置脱敏、黑名单校验。"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from pymud.constants import PLAIN_TEXT_REGX
from pymud.core.config_store import _mask_secrets
from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.i18n import t
from pymud.mcp.errors import (
    CODE_INVALID_PARAMS,
    CODE_PERMISSION_DENIED,
    ToolBusinessError,
)


def parse_iso_ns(text: str | None, field: str) -> int | None:
    """把 ISO8601 时间串解析成纳秒时间戳；空值返回 None，非法抛 ValueError。"""
    if text is None or not str(text).strip():
        return None
    raw = str(text).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"{field} 必须是 ISO8601 时间串") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1_000_000_000)


def payload_text(payload: dict[str, Any]) -> str:
    """把一次 Trace 载荷转成可读纯文本（server_text 已去 ANSI）。"""
    kind = payload.get("kind")
    if kind == "server_text":
        plain = payload.get("plain")
        if plain is not None:
            return str(plain)
        display = payload.get("display")
        if display is not None:
            return str(display)
        return PLAIN_TEXT_REGX.sub("", str(payload.get("raw", "")))
    if kind == "info":
        caption = str(payload.get("caption") or "")
        message = str(payload.get("message") or "")
        return f"{caption} {message}".strip() if caption else message
    if kind == "client_input":
        return str(payload.get("text", ""))
    if kind == "connection_opened":
        return "connected"
    if kind == "connection_closed":
        return f"disconnected ({payload.get('reason') or 'closed'})"
    if kind == "server_gmcp":
        return f"{payload.get('name', '')}: {payload.get('data', '')}"
    return json.dumps(payload, ensure_ascii=False, default=str)


def events_to_entries(events: list[Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for event in events:
        try:
            payload = json.loads(event.raw_data)
        except Exception:  # noqa: BLE001 - 载荷异常时退回原始文本
            payload = {"kind": "", "raw": getattr(event, "raw_data", "")}
        entries.append(
            {
                "seq": int(getattr(event, "seq", -1)),
                "kind": str(payload.get("kind", "")),
                "text": payload_text(payload if isinstance(payload, dict) else {}),
            }
        )
    return entries


def truncate_texts(
    lines: list[str], *, max_chars: int
) -> tuple[list[str], bool]:
    """从最旧端丢弃直到总长度不超过上限；单行过长时保留最新尾部。"""
    joined = "\n".join(lines)
    if len(joined) <= max_chars:
        return lines, False
    kept: list[str] = []
    total = 0
    for line in reversed(lines):
        extra = len(line) + (1 if kept else 0)
        if total + extra <= max_chars:
            kept.insert(0, line)
            total += extra
        else:
            if not kept and max_chars > 0:
                kept = [line[-max_chars:]]
            break
    return kept, True


class McpRuntime:
    """一次 MCP 服务实例共享的运行时（绑定 PymudFastAPIApp）。"""

    def __init__(self, fastapi_app: Any, settings: Any) -> None:
        self.app = fastapi_app
        self.settings = settings
        self.all_settings = fastapi_app.all_settings

    def session(self, name: str) -> Any:
        session = self.app.pymud.sessions.get(name)
        if session is None:
            raise ToolBusinessError(
                ErrorCode.ERR_SESSION_NOT_FOUND,
                t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                reason="session_not_found",
            )
        return session

    def mask_config(self) -> dict[str, Any]:
        raw = self.all_settings.model_dump(mode="json")
        masked = _mask_secrets(raw)
        return masked if isinstance(masked, dict) else {}

    def check_command(self, text: str) -> None:
        for pattern in self.settings.denied_patterns:
            if re.search(pattern, text):
                raise ToolBusinessError(
                    CODE_PERMISSION_DENIED,
                    t("pymud.mcp.error.denied_pattern", pattern=pattern),
                    reason="denied_pattern",
                )

    def max_chars_for(self, requested: int | None) -> int:
        configured = int(self.settings.max_output_chars)
        if requested is None:
            return configured
        if requested < 1:
            raise ToolBusinessError(
                CODE_INVALID_PARAMS,
                t("pymud.mcp.error.invalid_params", reason="max_chars 必须为正整数"),
                reason="invalid_max_chars",
            )
        return min(int(requested), configured)

    def read_output(
        self,
        session: Any,
        *,
        since_seq: int | None = None,
        lines: int | None = None,
        max_chars: int | None = None,
    ) -> dict[str, Any]:
        if lines is not None and lines < 1:
            raise ToolBusinessError(
                CODE_INVALID_PARAMS,
                t("pymud.mcp.error.invalid_params", reason="lines 必须为正整数"),
                reason="invalid_lines",
            )
        events, missing, to_seq = session.backfill_events(
            -1 if since_seq is None else since_seq
        )
        entries = events_to_entries(events)
        if lines is not None and since_seq is None and len(entries) > lines:
            entries = entries[-lines:]
        texts = [entry["text"] for entry in entries]
        texts, truncated = truncate_texts(
            texts, max_chars=self.max_chars_for(max_chars)
        )
        if entries:
            from_seq = entries[0]["seq"]
            final_to = entries[-1]["seq"]
        else:
            from_seq = since_seq if since_seq is not None else 0
            final_to = max(to_seq, from_seq)
        return {
            "entries": entries,
            "lines": texts,
            "from_seq": from_seq,
            "to_seq": final_to,
            "truncated": truncated,
            "missing_before": missing,
        }
