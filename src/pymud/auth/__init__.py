"""pymud 鉴权薄封装（v5 决策 2026-09-26）。

A 风格 + override verify_user 钩子：
- 继承 framework AuthProvider，挂到 /api/v1/auth/*
- 业务侧手动实现 verify_user 替换 framework 默认的 bcrypt 路径
- parse_credentials 沿用 framework 默认（OAuth2 表单 + JSON 双解析）
- 通过 use_providers(PymudAuthProvider(self.settings)) 装配
- 额外端点：POST /api/v1/auth/local-login（本机 loopback 免密登录；默认关闭）
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app_framework.auth.jwt import create_access_token, create_refresh_token
from app_framework.auth.routers import AuthProvider as FrameworkAuthProvider
from app_framework.config.settings import Settings
from app_framework.persistence.engine import get_db_session
from app_framework.persistence.models import User
from app_framework.persistence.repositories import (
    DefaultAccountRepository,
    UserRepository,
)
from app_framework.response import fail, ok

from pymud.client_info import (
    is_loopback_host,
    is_loopback_origin,
    resolve_client_address,
)
from pymud.i18n import t

logger = logging.getLogger(__name__)


def _local_login_fail(code: int, key: str, status: int) -> JSONResponse:
    """本地免密登录失败响应（统一信封 + 语义化 HTTP 状态码）。"""
    return JSONResponse(
        status_code=status,
        content=fail(code=code, message=t(key)).model_dump(),
    )


class PyMudAuthProvider(FrameworkAuthProvider):
    """pymud 鉴权 Provider：复用父类全部端点，override 校验钩子。

    父类 AuthProvider 提供：
      POST /api/v1/auth/register  公开注册
      POST /api/v1/auth/login     登录（继承 parse_credentials，override verify_user）
      POST /api/v1/auth/refresh   refresh 换 access
      POST /api/v1/auth/logout    吊销 refresh
      PUT  /api/v1/auth/password  修改密码（继承 verify_user）

    本子类 override verify_user：替换 framework 默认的 bcrypt 路径（v5 决策）。
    parse_credentials 沿用 framework 默认（OAuth2 表单 + JSON 双解析）。
    另追加 POST /api/v1/auth/local-login：本机 loopback 访问且 Host/Origin
    均为本机时，为默认账号签发令牌（需 fastapi.local_login_enabled=true）。
    """

    def __init__(self, settings: Settings | None = None) -> None:
        # 保留 v4 已有的签名（settings | None = None，向后兼容）
        # 父类 AuthProvider.__init__ 已经处理 self.settings，无需显式赋值
        super().__init__(settings)

    def verify_user(self, user: User, password: str) -> bool:
        """验证用户密码（pymud 业务侧手动实现）。

        v6决策（2026-10-02）：退回到使用框架默认的方式
        """
        return super().verify_user(user, password)

    def register_endpoints(self) -> None:
        """注册父类认证端点，并追加本机免密登录端点。"""
        super().register_endpoints()
        router = self.router

        @router.post("/local-login")
        async def local_login(
            request: Request,
            session: AsyncSession = Depends(get_db_session),
        ) -> JSONResponse:
            """本机 loopback 免密登录：为默认账号签发 access / refresh 令牌。

            仅在以下条件全部满足时生效（默认关闭）：
              1. `fastapi.local_login_enabled` 为 true；
              2. 解析后的客户端 IP 为 loopback（127.0.0.1 / ::1），且不存在
                 不可信的转发头（可信代理必须配置在 `fastapi.trusted_proxies`）；
              3. Host 头为 localhost / loopback IP；
              4. 存在 Origin / Referer 时必须为 loopback 来源（拒绝跨站请求）；
              5. 默认账号存在。
            """
            settings = getattr(request.app.state, "settings", None)
            if not getattr(settings, "local_login_enabled", False):
                return _local_login_fail(
                    10205, "pymud.auth.local_login_disabled", 403
                )

            peer_ip = request.client.host if request.client else ""
            resolved = resolve_client_address(
                peer_ip,
                request.headers,
                list(getattr(settings, "trusted_proxies", []) or []),
            )
            # 有转发头但来源不是可信代理（或可信代理解析出的真实客户端不是 loopback）
            if resolved.proxy_headers_present and not resolved.via_proxy:
                return _local_login_fail(
                    10205, "pymud.auth.local_login_not_local", 403
                )
            if not resolved.is_local:
                return _local_login_fail(
                    10205, "pymud.auth.local_login_not_local", 403
                )
            if not is_loopback_host(request.headers.get("host")):
                return _local_login_fail(
                    10205, "pymud.auth.local_login_not_local", 403
                )

            origin = request.headers.get("origin")
            if origin is not None:
                if not is_loopback_origin(origin):
                    return _local_login_fail(
                        10205, "pymud.auth.local_login_origin_rejected", 403
                    )
            else:
                referer = request.headers.get("referer")
                if referer and not is_loopback_origin(referer):
                    return _local_login_fail(
                        10205, "pymud.auth.local_login_origin_rejected", 403
                    )
            if (request.headers.get("sec-fetch-site") or "").lower() == "cross-site":
                return _local_login_fail(
                    10205, "pymud.auth.local_login_origin_rejected", 403
                )

            target = await DefaultAccountRepository.get_default_user(session)
            if target is None:
                return _local_login_fail(
                    10223,
                    "pymud.auth.local_login_default_account_missing",
                    404,
                )

            access = create_access_token(settings, subject=target.username)
            refresh = create_refresh_token(settings, subject=target.username)
            expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(
                days=settings.jwt_refresh_expire_days
            )
            await UserRepository.create_refresh_token(
                session,
                target.id,
                token=refresh,
                expires_at=expires_at,
            )
            await session.commit()
            logger.info(
                "本机免密登录成功：user=%s ip=%s", target.username, resolved.ip
            )
            payload = ok(
                data={
                    "access_token": access,
                    "refresh_token": refresh,
                    "username": target.username,
                }
            )
            return JSONResponse(status_code=200, content=payload.model_dump())


__all__ = ["PyMudAuthProvider"]
