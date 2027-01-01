"""MCP 鉴权：独立 ASGI 中间件（被 mount 的子应用拿不到 FastAPI Depends）。

支持双通道：`Authorization: Bearer <access token>`（JWT）与
`X-Service-Token`（服务令牌）。通过后把调用者写入 contextvar，供工具审计使用。
"""
from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from app_framework.auth.jwt import AccessTokenExpired, InvalidToken, decode_token
from app_framework.persistence.engine import session_scope
from app_framework.persistence.repositories import UserRepository

from pymud.i18n import t
from pymud.mcp.errors import (
    CODE_SERVICE_TOKEN_ERROR,
    CODE_TOKEN_EXPIRED,
    CODE_TOKEN_INVALID,
    CODE_TOKEN_MISSING,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Principal:
    """已鉴权的 MCP 调用者。"""

    kind: str  # "jwt" | "service_token"
    subject: str


_current_principal: ContextVar[Principal | None] = ContextVar(
    "pymud_mcp_principal", default=None
)


def current_principal() -> Principal | None:
    """当前请求的 MCP 调用者（审计用）。"""
    return _current_principal.get()


def _unauthorized(code: int, message: str) -> tuple[int, str, str]:
    return 401, json.dumps(
        {"code": code, "message": message}, ensure_ascii=False
    ), message


async def _authenticate(app: Any, headers: dict[str, str]) -> tuple[Principal | None, tuple[int, str, str] | None]:
    """按配置的通道顺序校验凭据；成功返回 Principal，失败返回错误三元组。"""
    all_settings = app.all_settings
    channels = list(all_settings.mcp.auth)
    framework_settings = app.settings

    auth_header = headers.get("authorization")
    service_header = headers.get("x-service-token")

    if auth_header is not None:
        if "jwt" not in channels:
            return None, _unauthorized(
                CODE_SERVICE_TOKEN_ERROR, t("pymud.mcp.auth.token_invalid")
            )
        if not auth_header.startswith("Bearer "):
            return None, _unauthorized(
                CODE_TOKEN_INVALID, t("pymud.mcp.auth.token_invalid")
            )
        token = auth_header[len("Bearer ") :].strip()
        if not token:
            return None, _unauthorized(
                CODE_TOKEN_MISSING, t("pymud.mcp.auth.token_missing")
            )
        try:
            payload = decode_token(token, framework_settings.jwt_secret)
        except AccessTokenExpired:
            return None, _unauthorized(
                CODE_TOKEN_EXPIRED, t("pymud.mcp.auth.token_expired")
            )
        except InvalidToken:
            return None, _unauthorized(
                CODE_TOKEN_INVALID, t("pymud.mcp.auth.token_invalid")
            )
        username = payload.get("sub")
        if payload.get("type") != "access" or not username:
            return None, _unauthorized(
                CODE_TOKEN_INVALID, t("pymud.mcp.auth.token_invalid")
            )
        try:
            async with session_scope(app.engine) as db:
                user = await UserRepository.get_user_by_username(db, str(username))
        except Exception:  # noqa: BLE001 - 校验期异常按无效令牌处理
            logger.exception("MCP JWT 用户校验失败")
            user = None
        if user is None:
            return None, _unauthorized(
                CODE_TOKEN_INVALID,
                t("pymud.mcp.auth.user_not_found", username=username),
            )
        return Principal(kind="jwt", subject=str(user.username)), None

    if service_header is not None:
        if "service_token" not in channels:
            return None, _unauthorized(
                CODE_SERVICE_TOKEN_ERROR,
                t("pymud.mcp.auth.service_token_invalid"),
            )
        tokens = list(getattr(framework_settings, "service_tokens", []) or [])
        if not tokens:
            return None, _unauthorized(
                CODE_SERVICE_TOKEN_ERROR,
                t("pymud.mcp.auth.service_token_not_configured"),
            )
        import hmac

        matched = False
        for candidate in tokens:
            if hmac.compare_digest(
                service_header.encode("utf-8"), candidate.encode("utf-8")
            ):
                matched = True
        if not matched:
            return None, _unauthorized(
                CODE_SERVICE_TOKEN_ERROR,
                t("pymud.mcp.auth.service_token_invalid"),
            )
        return Principal(kind="service_token", subject="service_token"), None

    if "jwt" in channels:
        return None, _unauthorized(
            CODE_TOKEN_MISSING, t("pymud.mcp.auth.token_missing")
        )
    return None, _unauthorized(
        CODE_SERVICE_TOKEN_ERROR, t("pymud.mcp.auth.service_token_missing")
    )


class McpAuthMiddleware:
    """纯 ASGI 鉴权中间件：401 直接返回 JSON，通过则注入调用者上下文。"""

    def __init__(self, app: Any, *, fastapi_app: Any) -> None:
        self.app = app
        self.fastapi_app = fastapi_app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", [])
        }
        principal, failure = await _authenticate(self.fastapi_app, headers)
        if failure is not None:
            status, body, _message = failure
            body_bytes = body.encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [
                        (b"content-type", b"application/json; charset=utf-8"),
                        (b"content-length", str(len(body_bytes)).encode("ascii")),
                        (b"www-authenticate", b"Bearer"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body_bytes})
            return

        token = _current_principal.set(principal)
        try:
            await self.app(scope, receive, send)
        finally:
            _current_principal.reset(token)
