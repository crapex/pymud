"""MCP 审计日志：记录谁在何时调用了什么工具。

默认写入 `pymud.mcp.audit` logger；记录失败由调用方决定策略
（写类 fail-closed、读类 fail-open）。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any


class AuditLogger:
    """最小的可替换审计器：测试可替换 `record` 模拟写入失败。"""

    def __init__(self, logger_name: str = "pymud.mcp.audit") -> None:
        self._logger = logging.getLogger(logger_name)

    def record(
        self,
        *,
        principal_kind: str,
        principal: str,
        tool: str,
        arguments: dict[str, Any],
    ) -> None:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "principal_kind": principal_kind,
            "principal": principal,
            "tool": tool,
            "arguments": arguments,
        }
        self._logger.info(
            "mcp_audit %s", json.dumps(payload, ensure_ascii=False, default=str)
        )
