"""OpenAPI 文档定制。

集中设置交互式文档（/docs）的标题/描述/版本，并声明 JWT Bearer 安全方案，
使 Swagger UI 出现“锁形”鉴权入口，便于联调。
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from pydantic import EmailStr

from app_framework.config.settings import Settings
from app_framework.persistence.schemas import (
    DefaultAccountReset,
    PasswordChange,
    UserCreate,
)

# 安全方案名称（全局统一，路由可引用）
SECURITY_SCHEME_NAME = "BearerAuth"


def _custom_openapi(app: FastAPI, settings: Settings):
    """生成自定义 OpenAPI 文档的工厂函数。

    参数:
        app:      被封装的 FastAPI 实例。
        settings: 框架配置（提供 app_name / 描述等）。
    返回:
        dict: 定制后的 OpenAPI schema。
    """

    def _generator() -> dict:
        # 基于 FastAPI 默认生成，再叠加自定义项
        # version 直接读 app.version：由 FrameworkApp.__init__ 的 1+2+3 优先级链
        # （kwargs 显式 > settings.api_version > 框架硬编码 "0.0.0"）保证必有值，
        # 无需在 openapi 层再加 `or "0.1.0"` 兜底。
        schema = get_openapi(
            title=settings.app_name,
            version=app.version,
            description=(
                "基于 app-framework 构建的异步服务。"
                "默认所有接口需要 Bearer JWT 鉴权（/healthz 除外，由业务自行豁免）。"
            ),
            routes=app.routes,
        )
        # 声明 BearerAuth 安全方案：HTTP bearer + JWT 格式。
        # 注意这里是**合并**而非整体替换——FastAPI 会为路由上的
        # APIKeyHeader 依赖（如 auth.service_token 的 ServiceTokenAuth）
        # 自动生成 securitySchemes 条目，整体替换会把它们抹掉，
        # 导致 operation 的 security 指向不存在的方案（文档与实际校验不符）。
        components = schema.setdefault("components", {})
        schemes = components.setdefault("securitySchemes", {})
        schemes[SECURITY_SCHEME_NAME] = {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        }
        # 全局默认要求 BearerAuth（路由可用 security=[] 豁免）
        schema["security"] = [{SECURITY_SCHEME_NAME: []}]

        # 显式注册框架核心 Pydantic 模型到 components/schemas。
        # 框架内多个端点用 ``await request.json()`` 手动解析 + model_validate，
        # 不会被 FastAPI 自动扫描到；这里把 ``UserCreate / PasswordChange /
        # DefaultAccountReset`` 显式注册，让 ``openapi_extra`` 里的 ``$ref``
        # 能解析，且 Swagger UI 上出现完整字段描述。
        components.setdefault("schemas", {}).update({
            "UserCreate": UserCreate.model_json_schema(ref_template="#/components/schemas/{model}"),
            "PasswordChange": PasswordChange.model_json_schema(ref_template="#/components/schemas/{model}"),
            "DefaultAccountReset": DefaultAccountReset.model_json_schema(
                ref_template="#/components/schemas/{model}"
            ),
            "RefreshTokenRequest": {
                "type": "object",
                "properties": {
                    "refresh_token": {"type": "string", "title": "Refresh Token"},
                },
                "required": ["refresh_token"],
            },
            # OAuth2 password flow 表单字段（/login 使用）。
            # 字段定义遵循 OAuth2PasswordRequestForm（fastapi.security）。
            "OAuth2PasswordRequestForm": {
                "type": "object",
                "properties": {
                    "username": {"type": "string", "title": "Username"},
                    "password": {"type": "string", "format": "password", "title": "Password"},
                    "scope": {"type": "string", "default": "", "title": "Scope"},
                    "client_id": {"type": "string", "title": "Client Id"},
                    "client_secret": {"type": "string", "title": "Client Secret"},
                },
                "required": ["username", "password"],
            },
        })

        return schema

    return _generator


def setup_openapi(app: FastAPI, settings: Settings) -> None:
    """为 FastAPI 应用挂载自定义 OpenAPI 生成函数。

    参数:
        app:      被封装的 FastAPI 实例。
        settings: 框架配置。
    """
    app.openapi = _custom_openapi(app, settings)
