"""MCP 管理类工具（P2）：触发器 / 别名增删、广播、变量与配置写入。"""
from __future__ import annotations

from typing import Any

from pymud.core.config_store import ConfigError
from pymud.core.objects import SimpleAlias, SimpleTrigger
from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.i18n import t
from pymud.mcp.errors import CODE_INVALID_PARAMS, ToolBusinessError, ok_result
from pymud.mcp.runtime import McpRuntime


def build_admin_tools(runtime: McpRuntime) -> dict[str, Any]:
    """构造管理类工具表（name → async callable）。"""

    async def add_trigger(
        name: str,
        patterns: str | list[str],
        code: str,
        id: str | None = None,
        group: str = "",
        enabled: bool = True,
        priority: int = 100,
    ) -> Any:
        """向指定会话添加一个简单触发器（模式 + 执行代码）。"""
        session = runtime.session(name)
        kwargs: dict[str, Any] = {
            "group": group,
            "enabled": bool(enabled),
            "priority": int(priority),
        }
        if id:
            kwargs["id"] = id
        try:
            trigger = SimpleTrigger(session, patterns, code, **kwargs)
            session.addTrigger(trigger)
        except Exception as exc:  # noqa: BLE001
            raise ToolBusinessError(
                CODE_INVALID_PARAMS,
                t("pymud.mcp.error.invalid_params", reason=str(exc)),
                reason="add_trigger_failed",
            ) from exc
        return ok_result({"session": name, "id": str(trigger.id)})

    async def remove_trigger(name: str, id: str) -> Any:
        """移除指定会话中指定 id 的触发器。"""
        session = runtime.session(name)
        triggers = getattr(session, "tris", {}) or {}
        if id not in triggers:
            raise ToolBusinessError(
                ErrorCode.ERR_TRIGGER_NOT_FOUND,
                t(ErrorMessage.ERR_TRIGGER_NOT_FOUND, trigger=id),
                reason="trigger_not_found",
            )
        session.delTrigger(id)
        return ok_result({"session": name, "id": id, "removed": True})

    async def add_alias(
        name: str,
        patterns: str | list[str],
        code: str,
        id: str | None = None,
        group: str = "",
        enabled: bool = True,
        priority: int = 100,
    ) -> Any:
        """向指定会话添加一个简单别名（模式 + 执行代码）。"""
        session = runtime.session(name)
        kwargs: dict[str, Any] = {
            "group": group,
            "enabled": bool(enabled),
            "priority": int(priority),
        }
        if id:
            kwargs["id"] = id
        try:
            alias = SimpleAlias(session, patterns, code, **kwargs)
            session.addAlias(alias)
        except Exception as exc:  # noqa: BLE001
            raise ToolBusinessError(
                CODE_INVALID_PARAMS,
                t("pymud.mcp.error.invalid_params", reason=str(exc)),
                reason="add_alias_failed",
            ) from exc
        return ok_result({"session": name, "id": str(alias.id)})

    async def remove_alias(name: str, id: str) -> Any:
        """移除指定会话中指定 id 的别名。"""
        session = runtime.session(name)
        aliases = getattr(session, "alis", {}) or {}
        if id not in aliases:
            raise ToolBusinessError(
                23302,
                t("pymud.alias.not.exists", alias=id),
                reason="alias_not_found",
            )
        session.delAlias(id)
        return ok_result({"session": name, "id": id, "removed": True})

    async def broadcast(name: str, panel: str, text: str) -> Any:
        """以指定会话的名义向右侧面板广播一条消息。"""
        session = runtime.session(name)
        try:
            session.broadcast(panel, text)
        except Exception as exc:  # noqa: BLE001
            raise ToolBusinessError(
                ErrorCode.ERR_BROADCAST_OPERATION_FAILED,
                t("pymud.broadcast.error.operation.failed"),
                reason="broadcast_failed",
                data={"detail": str(exc)},
            ) from exc
        return ok_result({"session": name, "panel": panel, "sent": True})

    async def set_variable(name: str, key: str, value: Any) -> Any:
        """设置指定会话的一个变量（与 session.setVariable 等价）。"""
        session = runtime.session(name)
        if not isinstance(key, str) or not key:
            raise ToolBusinessError(
                CODE_INVALID_PARAMS,
                t("pymud.mcp.error.invalid_params", reason="变量名不能为空"),
                reason="invalid_variable_key",
            )
        try:
            session.setVariable(key, value)
        except Exception as exc:  # noqa: BLE001
            raise ToolBusinessError(
                CODE_INVALID_PARAMS,
                t("pymud.mcp.error.invalid_params", reason=str(exc)),
                reason="set_variable_failed",
            ) from exc
        return ok_result({"session": name, "key": key})

    async def set_config(path: str, value: Any = None) -> Any:
        """写入一个配置项（点号路径），遵循配置页的校验、落盘与热生效规则。"""
        if not isinstance(path, str) or not path:
            raise ToolBusinessError(ErrorCode.ERR_CONFIG_PATH_INVALID,
                                    t(ErrorMessage.ERR_CONFIG_ITEM_NOT_FOUND, path=path),
                                    reason="invalid_config_path")
        try:
            result = runtime.app.config_store.write_values({path: value})
        except ConfigError as exc:
            raise ToolBusinessError(
                exc.code,
                exc.message,
                reason="config_write_failed",
            ) from exc
        except Exception as exc:  # noqa: BLE001 - 兜底不泄露内部异常
            raise ToolBusinessError(
                ErrorCode.ERR_CONFIG_VALUE_INVALID,
                t("pymud.mcp.error.invalid_params", reason=str(exc)),
                reason="config_write_failed",
            ) from exc
        return ok_result({"path": path, **result})

    return {
        "add_trigger": add_trigger,
        "remove_trigger": remove_trigger,
        "add_alias": add_alias,
        "remove_alias": remove_alias,
        "broadcast": broadcast,
        "set_variable": set_variable,
        "set_config": set_config,
    }
