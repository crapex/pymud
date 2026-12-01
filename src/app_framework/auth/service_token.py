"""服务令牌（机器凭据）鉴权。

与用户会话（access / refresh token）**完全解耦**的通用机器凭据：
供机器对机器的调用（跨机数据同步、定时任务等）使用，不依赖用户账号。

设计要点：
  1. 头名 ``X-Service-Token``；OpenAPI 安全方案名 ``ServiceTokenAuth``。
     用 ``APIKeyHeader(auto_error=False)`` 声明方案——``auto_error=False``
     才能自己给出本地化的 401 文案（框架统一走 i18n ``t()``）。
  2. 依赖内部用 ``Security(scheme)`` 取值——FastAPI 会为受该依赖保护的
     operation 生成**自己的** security（覆盖全局的 BearerAuth），
     Swagger UI 上该路由显示另一种锁形入口。
  3. 比较用 ``hmac.compare_digest``（常量时间），且对配置列表**逐个**比较
     不短路返回，避免通过响应耗时泄露"命中了列表第几项"。
  4. 令牌列表来自 ``settings.service_tokens``——多值并存即可轮换，
     删掉某个值即撤销（无需重启，无需额外的凭据表）。

业务无关性：本模块不含任何具体业务名词，是框架通用能力。
"""
from __future__ import annotations

import hmac

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

from app_framework.i18n import t

# HTTP 头名（业务侧调用时使用）
SERVICE_TOKEN_HEADER = "X-Service-Token"
# OpenAPI 安全方案名（与 middleware/openapi.py 声明的 BearerAuth 同轨）
SERVICE_TOKEN_SCHEME_NAME = "ServiceTokenAuth"

# OpenAPI 安全方案声明：apiKey + header。
# auto_error=False——缺头时由本模块自己抛 401（带本地化文案），而非 FastAPI 的 403。
service_token_scheme = APIKeyHeader(
    name=SERVICE_TOKEN_HEADER,
    scheme_name=SERVICE_TOKEN_SCHEME_NAME,
    auto_error=False,
)


def _configured_tokens(request: Request) -> list[str]:
    """从 app.state.settings 读取已配置的服务令牌列表。"""
    settings = getattr(request.app.state, "settings", None)
    tokens = getattr(settings, "service_tokens", None)
    if not tokens:
        return []
    return list(tokens)


async def require_service_token(
    request: Request,
    token: str | None = Security(service_token_scheme),
) -> str:
    """校验服务令牌，通过则返回该令牌。

    参数:
        request: FastAPI 请求对象（用于读取配置与头）。
        token:   由 ``Security(service_token_scheme)`` 取出的头值（可能为 None）。
    返回:
        str: 通过校验的令牌原文。
    异常:
        HTTPException 401: 未配置令牌 / 缺少请求头 / 令牌不匹配。
    """
    tokens = _configured_tokens(request)
    if not tokens:
        raise HTTPException(status_code=401, detail=t("auth.service_token_not_configured"))

    if not token:
        raise HTTPException(status_code=401, detail=t("auth.service_token_missing"))

    # 逐个常量时间比较，**不短路返回**——避免耗时差异泄露命中位置
    matched = False
    for candidate in tokens:
        # compare_digest 要求同类型且非 ASCII 时会抛 TypeError，统一按 bytes 比较
        if hmac.compare_digest(token.encode("utf-8"), candidate.encode("utf-8")):
            matched = True
    if not matched:
        raise HTTPException(status_code=401, detail=t("auth.service_token_invalid"))
    return token
