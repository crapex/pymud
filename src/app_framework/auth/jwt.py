"""JWT 工具：access / refresh 双令牌的签发与校验。

令牌约定：
  - 负载(payload) 包含 sub(用户标识)、type(access/refresh)、iat、exp。
  - 使用 HS256 与配置中的 jwt_secret 签名。
"""
from __future__ import annotations

import datetime
import jwt
import uuid

from app_framework.config.settings import Settings


class InvalidToken(Exception):
    """令牌无效（签名错误、被篡改、无法解析等）。"""


class AccessTokenExpired(InvalidToken):
    """令牌已过期（InvalidToken 子类，便于精细捕获）。"""


def _now() -> datetime.datetime:
    """返回当前 UTC 时间（带时区）。"""
    return datetime.datetime.now(datetime.timezone.utc)


def _encode(payload: dict, secret: str) -> str:
    """用 HS256 编码负载为 JWT 字符串。"""
    return jwt.encode(payload, secret, algorithm="HS256")


def create_access_token(settings: Settings, subject: str) -> str:
    """签发 access 令牌（短时效，来自配置）。

    参数:
        settings: 框架配置（提供 jwt_secret 与 access 时效）。
        subject:  用户标识（如用户名或用户ID）。
    返回:
        str: 编码后的 JWT。
    """
    now = _now()
    expire = now + datetime.timedelta(minutes=settings.jwt_access_expire_minutes)
    payload = {
        "sub": subject,
        "type": "access",
        # jti 保证每次签发的 access 令牌唯一
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return _encode(payload, settings.jwt_secret)


def create_refresh_token(settings: Settings, subject: str) -> str:
    """签发 refresh 令牌（长时效，来自配置）。

    参数:
        settings: 框架配置（提供 jwt_secret 与 refresh 时效）。
        subject:  用户标识。
    返回:
        str: 编码后的 JWT。
    """
    now = _now()
    expire = now + datetime.timedelta(days=settings.jwt_refresh_expire_days)
    payload = {
        "sub": subject,
        "type": "refresh",
        # jti 保证每次签发的 refresh 令牌唯一（避免轮转时与原令牌冲突）
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return _encode(payload, settings.jwt_secret)


def decode_token(token: str, secret: str) -> dict:
    """校验并解析 JWT。

    参数:
        token:  JWT 字符串。
        secret: 签名密钥。
    返回:
        dict: 解码后的负载。
    异常:
        AccessTokenExpired: 令牌过期。
        InvalidToken:      其他校验失败（签名/格式）。
    """
    try:
        return jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise AccessTokenExpired("令牌已过期") from exc
    except jwt.PyJWTError as exc:
        raise InvalidToken("令牌无效") from exc
