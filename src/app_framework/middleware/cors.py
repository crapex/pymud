"""CORS 中间件：默认放开(*)，可由配置白名单覆盖。

使用 Starlette 内置的 CORSMiddleware：
  - 若白名单含 "*" 则允许任意源；
  - 否则仅回显命中白名单的 Origin。
"""
from __future__ import annotations

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from app_framework.config.settings import Settings

# 允许携带的 HTTP 方法
_ALLOW_METHODS = ["*"]
# 允许携带的请求头
_ALLOW_HEADERS = ["*"]
# 是否允许携带凭据（cookies / Authorization 等）
_ALLOW_CREDENTIALS = True


def setup_cors(app: FastAPI, settings: Settings) -> None:
    """为 FastAPI 应用注册 CORS 中间件。

    参数:
        app:      被封装的 FastAPI 实例。
        settings: 框架配置（提供 cors_allow_origins）。
    """
    # 白名单含 "*" 时视为完全放开，此时关闭凭据以支持通配符返回
    allow_origins = list(settings.cors_allow_origins)
    allow_credentials = _ALLOW_CREDENTIALS
    if allow_origins == ["*"]:
        allow_credentials = False
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials=allow_credentials,
        allow_methods=_ALLOW_METHODS,
        allow_headers=_ALLOW_HEADERS,
    )
