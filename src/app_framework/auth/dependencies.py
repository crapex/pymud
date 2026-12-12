"""认证依赖：当前用户守卫（供受保护路由使用）。"""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app_framework.auth.jwt import InvalidToken, decode_token
from app_framework.persistence.engine import get_db_session
from app_framework.persistence.models import User
from app_framework.persistence.repositories import UserRepository
from app_framework.i18n import t

# HTTP Bearer 认证方案名（与 OpenAPI 安全方案 BearerAuth 对应）
AUTH_SCHEME = "Bearer"


async def get_current_user(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> User:
    """从 Authorization 头解析 access 令牌并返回当前用户。

    参数:
        request: FastAPI 请求对象（用于读取请求头）。
        session: 异步数据库会话。
    返回:
        User: 当前已认证用户。
    异常:
        HTTPException 401: 缺失/无效/过期令牌，或用户不存在。
    """
    auth = request.headers.get("Authorization", "")
    if not auth.startswith(f"{AUTH_SCHEME} "):
        raise HTTPException(status_code=401, detail=t("auth.token_missing"))

    token = auth[len(f"{AUTH_SCHEME} ") :].strip()
    try:
        payload = decode_token(token, _secret_from_state(request))
    except InvalidToken as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    username = payload.get("sub")
    if not username:
        raise HTTPException(status_code=401, detail=t("auth.token_no_subject"))

    user = await UserRepository.get_user_by_username(session, username)
    if user is None:
        # 参数化示例：把当前令牌里的用户名（数据库查不到）拼进本地化文案
        # → zh-CN: "用户 ghost 不存在"
        # → en-US: "User not found: ghost"
        raise HTTPException(
            status_code=401,
            detail=t("auth.user_not_found", username=username),
        )
    return user


def _secret_from_state(request: Request) -> str:
    """从 app.state.settings 读取 jwt_secret。"""
    settings = getattr(request.app.state, "settings", None)
    return getattr(settings, "jwt_secret", "") if settings else ""


async def get_current_user_optional(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> User | None:
    """可选鉴权：缺失 / 无效的 Authorization 头一律返回 ``None``（**不抛 401**）。

    与 :func:`get_current_user` 的区别：
      - ``get_current_user`` 是**强制**守卫——令牌缺失 / 无效 / 用户不存在一律 401。
      - 本依赖是**宽松**守卫——用于「凭据或令牌双通道」的端点：调用方可能
        带着一个已过期的旧令牌（改名后必然失效）却仍想用请求体里的当前凭据
        完成操作，此时不应被令牌挡在门外。

    参数:
        request: FastAPI 请求对象（用于读取请求头）。
        session: 异步数据库会话。
    返回:
        User | None: 令牌有效且用户存在时返回该用户，否则返回 None。
    """
    auth = request.headers.get("Authorization", "")
    if not auth.startswith(f"{AUTH_SCHEME} "):
        return None

    token = auth[len(f"{AUTH_SCHEME} ") :].strip()
    try:
        payload = decode_token(token, _secret_from_state(request))
    except InvalidToken:
        return None

    username = payload.get("sub")
    if not username:
        return None

    return await UserRepository.get_user_by_username(session, username)
