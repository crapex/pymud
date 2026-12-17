"""全局异常处理器：将异常统一转换为 {code, message, data} 响应体。

设计要点：
  - 业务异常 BusinessError -> HTTP 200，code 取异常中的业务码（错误由 code 表达）。
  - 其余未捕获异常 -> HTTP 500，code 使用系统级非 0 码（SYSTEM_ERROR_CODE）。
"""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError, WebSocketRequestValidationError
from fastapi.responses import JSONResponse

from app_framework.response import ApiResponse
from app_framework.response.errors import BusinessError
from app_framework.i18n import t

# 系统级错误码（框架系统兜底模块 109xx，见 docs/error-code-spec.md）
SYSTEM_ERROR_CODE = 10901

# 参数 / 输入校验错误码（框架通用模块 100xx）
VALIDATION_ERROR_CODE = 10001

logger = logging.getLogger(__name__)


async def _business_error_handler(
    request: Request, exc: BusinessError
) -> JSONResponse:
    """处理业务异常：返回 200 + 业务码响应。"""
    body = ApiResponse(code=exc.code, message=exc.message, data=None)
    return JSONResponse(status_code=200, content=body.model_dump())


async def _unhandled_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    """兜底处理未捕获异常：记录日志并返回 500 + 系统错误码。

    注意：此处从 request.state.locale 读取语言，而非依赖 ContextVar。
    原因：LocaleMiddleware 的 finally 块在 call_next 异常后已 reset ContextVar，
    异常处理器运行时 ContextVar 已失效，但 request.state.locale 仍然有效。
    """
    # 记录异常堆栈，便于排查（不直接透出内部细节给客户端）
    logger.exception("未处理的异常: %s", exc)
    # 从 request.state 读取语言（LocaleMiddleware 在调用链中已设置）
    locale = getattr(request.state, "locale", None)
    body = ApiResponse(
        code=SYSTEM_ERROR_CODE,
        message=t("system.error", locale=locale),
        data=None,
    )
    return JSONResponse(status_code=500, content=body.model_dump())


async def _validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """把 FastAPI 的自动参数校验失败转成统一信封。

    FastAPI 默认返回 ``422 + {"detail": [...]}``，与框架其余端点的
    ``{code, message, data}`` 约定不一致。此前 ``auth`` / ``files`` 的个别端点
    靠手工 ``model_validate`` 拦截来绕过（见 auth/routers.py 的说明），
    这里在根上统一一次，查询参数（query / path / body）自动受惠。

    注意：此 handler 只处理 ``RequestValidationError``，**不动 HTTPException**——
    未认证的 401 仍返回 FastAPI 默认的 ``{"detail": ...}`` 形状。

    语言同样从 ``request.state.locale`` 读取，原因见上方 handler 的说明。
    """
    locale = getattr(request.state, "locale", None)
    body = ApiResponse(
        code=VALIDATION_ERROR_CODE,
        message=t("validation.invalid", locale=locale),
        data=None,
    )
    return JSONResponse(status_code=422, content=body.model_dump())


def setup_exception_handlers(app: FastAPI) -> None:
    """为 FastAPI 应用注册全局异常处理器。

    参数:
        app: 被封装的 FastAPI 实例。
    """
    app.add_exception_handler(BusinessError, _business_error_handler)
    app.add_exception_handler(Exception, _unhandled_exception_handler)
    # RequestValidationError 的 MRO 比 Exception 更具体，会优先命中，
    # 不会被上面那个兜底 handler 抢走（也就不会被误判成 10901）
    app.add_exception_handler(
        RequestValidationError, _validation_error_handler
    )
    app.add_exception_handler(
        WebSocketRequestValidationError, _validation_error_handler
    )
