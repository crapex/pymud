"""业务异常定义。

业务异常用于在计算过程中抛出带业务码的错误，
由全局异常处理器统一转换为 {code, message, data} 响应体。
"""
from __future__ import annotations

from app_framework.response.codes import validate_error_code


class BusinessError(Exception):
    """业务异常：携带业务码与提示信息。

    与框架约定的响应契约一致：code>0 表示业务错误。
    """

    def __init__(self, code: int, message: str) -> None:
        """初始化业务异常。

        参数:
            code:    业务错误码（>0）。
            message: 错误描述。
        """
        super().__init__(message)
        self.code = validate_error_code(code)
        self.message = message
