"""统一响应封装模块。

所有接口返回的数据都统一包装成 {code, message, data} 结构：
  - code:   业务码。0 表示成功，>0 表示业务错误（与 HTTP 状态码解耦）。
  - message: 人类可读的提示信息。
  - data:   业务负载，成功时为真实数据，失败时可省略或为 None。
"""
from __future__ import annotations

import sys

if sys.version_info >= (3, 13):
    from typing import TypeVar
else:
    from typing_extensions import TypeVar

from typing import Generic, Any
from pydantic import BaseModel, Field

from app_framework.response.codes import (
    MAX_ERROR_CODE,
    MIN_ERROR_CODE,
    RESERVED_ERROR_CODE,
    SUCCESS_CODE,
    validate_error_code,
)
from app_framework.response.errors import BusinessError

# 成功响应的默认提示文案
DEFAULT_SUCCESS_MESSAGE = "success"

T = TypeVar('T', default = Any)

class ApiResponse(BaseModel, Generic[T]):
    """统一响应模型：所有接口对外返回的结构体。

    code 为业务码，message 为提示文案，data 为业务负载。
    """

    # 业务码：0=成功，1..65534=业务错误，65535 保留
    code: int = Field(
        default=SUCCESS_CODE,
        ge=0,
        le=RESERVED_ERROR_CODE,
        description="业务码，0 表示成功；1..65534 为业务错误；65535 保留",
    )
    # 提示信息
    message: str = Field(default=DEFAULT_SUCCESS_MESSAGE, description="提示信息")
    # 业务负载，可空
    data: T | None = Field(default=None, description="业务负载")


def ok(data: object | None = None, message: str = DEFAULT_SUCCESS_MESSAGE) -> ApiResponse:
    """构建成功响应（code=0）。

    参数:
        data:    业务负载，可为任意可序列化对象。
        message: 成功提示文案，缺省为 'success'。
    返回:
        ApiResponse: code=0 的统一响应。
    """
    return ApiResponse(code=SUCCESS_CODE, message=message, data=data)


def fail(code: int, message: str, data: object | None = None) -> ApiResponse:
    """构建失败响应（code>0）。

    参数:
        code:    业务错误码，必须大于 0。
        message: 错误描述。
        data:    可选的附加错误上下文。
    返回:
        ApiResponse: 携带业务错误码的统一响应。
    """
    validate_error_code(code)
    return ApiResponse(code=code, message=message, data=data)


def from_error(error: BusinessError) -> ApiResponse:
    """由业务异常构造失败响应。

    参数:
        error: 业务异常实例，携带 code 与 message。
    返回:
        ApiResponse: 用异常中的业务码与信息包装的响应。
    """
    return ApiResponse(code=error.code, message=error.message, data=None)
