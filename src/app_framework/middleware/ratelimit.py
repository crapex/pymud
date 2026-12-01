"""基础限流中间件（预留）。

本期为占位实现：通过配置开关控制是否启用。
  - 禁用（默认）：透传，不做任何限制。
  - 启用：仍透传（具体算法如令牌桶/漏桶在后续阶段落地）。

这样业务可提前在配置中声明限流开关，避免后续接入时改动调用点。
"""
from __future__ import annotations

from fastapi import FastAPI, Request, Response

from app_framework.config.settings import Settings


async def _ratelimit_middleware(request: Request, call_next) -> Response:
    """限流中间件占位：当前仅透传，保留接入点。

    参数:
        request:   当前请求。
        call_next: 后续处理链。
    返回:
        Response: 直接透传下游响应（未实施限流算法）。
    """
    # TODO(阶段后续): 在此实现令牌桶/漏桶算法与超限 429 响应
    return await call_next(request)


def setup_ratelimit(app: FastAPI, settings: Settings) -> None:
    """为 FastAPI 应用注册限流中间件（受配置开关控制）。

    参数:
        app:      被封装的 FastAPI 实例。
        settings: 框架配置（提供 ratelimit_enabled）。
    """
    if getattr(settings, "ratelimit_enabled", False):
        app.middleware("http")(_ratelimit_middleware)
