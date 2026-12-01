"""默认 WebSocket 鉴权钩子工厂。

从 pymud 的 ``_ws_auth_hook`` 提取的通用能力：query 取 token → 签名/有效期
校验 → type/sub 校验 → 用户存在性校验（可关、可注入查询实现）。

业务侧一行接入::

    from app_framework.websocket.auth import make_ws_auth_hook

    authenticate = make_ws_auth_hook(secret=settings.jwt_secret)
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable

from fastapi import WebSocket

from app_framework.auth.jwt import InvalidToken, decode_token
from app_framework.websocket.handler import AuthHook

#: 用户查询函数：按用户名返回用户对象或 None
UserResolver = Callable[[str], Awaitable[Any]]


async def _default_get_user(username: str) -> Any:
    """默认用户查询：框架 UserRepository（session_scope 自取会话）。

    懒加载 persistence，避免 websocket 包对持久化层形成硬依赖——
    verify_user=False 或注入 get_user 时根本不会触发建表/引擎。
    """
    from app_framework.persistence.engine import session_scope
    from app_framework.persistence.repositories import UserRepository

    async with session_scope() as session:
        return await UserRepository.get_user_by_username(session, username)


def make_ws_auth_hook(
    *,
    secret: str,
    token_type: str = "access",
    token_param: str = "token",
    verify_user: bool = True,
    get_user: UserResolver | None = None,
) -> AuthHook:
    """构造 WebSocket 鉴权钩子（accept 前执行，返回是否放行）。

    参数:
        secret:       JWT 签名密钥（业务侧从 settings 读）。
        token_type:   允许的令牌类型，默认 ``"access"``（refresh 不能作 WS 凭据）。
        token_param:  query 参数名，默认 ``"token"``。
        verify_user:  是否校验用户存在性，默认 True；False 时纯本地校验、不查库。
        get_user:     自定义用户查询实现；None 时走框架 UserRepository。
    返回:
        满足 ``AuthHook`` 的异步钩子：任一环节不通过即返回 False。
    """
    resolver = get_user if get_user is not None else _default_get_user

    async def hook(websocket: WebSocket) -> bool:
        token = websocket.query_params.get(token_param, "")
        if not token:
            return False
        try:
            payload = decode_token(token, secret)
        except InvalidToken:
            return False
        if payload.get("type") != token_type or not payload.get("sub"):
            return False
        if not verify_user:
            return True
        user = await resolver(str(payload["sub"]))
        return user is not None

    return hook
