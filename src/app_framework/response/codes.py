"""错误码边界与校验（16 位契约）。

统一响应中的 ``code`` 约定：

- ``0``：成功。
- ``1..65534``：业务错误码。
- ``65535``：保留哨兵，不作为业务码使用。

错误码采用 5 位十进制 ``L A M S S`` 结构，但整体必须落在 16 位无符号
范围内，保证未来接入 ``uint16`` / ``SMALLINT`` 等存储或二进制协议时
不会溢出。完整分段见 ``docs/error-code-spec.md``。
"""
from __future__ import annotations

# 成功码
SUCCESS_CODE = 0
# 业务错误码下界
MIN_ERROR_CODE = 1
# 业务错误码上界（65535 保留给哨兵）
MAX_ERROR_CODE = 65534
# 保留哨兵：不作为业务码使用
RESERVED_ERROR_CODE = 65535


def validate_error_code(code: int) -> int:
    """校验业务错误码是否在 16 位契约允许的范围内。

    参数:
        code: 待校验的业务错误码。

    返回:
        原样返回 ``code``，便于链式使用。

    异常:
        ValueError: 不是整数、是 ``bool``，或不在 ``1..65534`` 范围内。
    """
    if isinstance(code, bool) or not isinstance(code, int):
        raise ValueError(f"业务错误码必须是整数，收到 {code!r}")
    if not (MIN_ERROR_CODE <= code <= MAX_ERROR_CODE):
        raise ValueError(
            f"业务错误码必须在 {MIN_ERROR_CODE}..{MAX_ERROR_CODE} 之间，收到 {code}"
        )
    return code
