"""持久化：Pydantic Schema 定义。

用于请求/响应校验，与 ORM 模型解耦；通过 from_attributes 从 ORM 转换。
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class UserCreate(BaseModel):
    """创建用户请求体（含明文密码，落库前由仓储哈希）。"""

    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    email: EmailStr | None = None


class PasswordChange(BaseModel):
    """修改当前用户密码的请求体（字段与 UserCreate 的密码约束风格一致）。"""

    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class DefaultAccountReset(BaseModel):
    """重设默认账号（用户名 / 密码）的请求体。

    两组字段的语义：
      - ``current_username`` / ``current_password``：**当前**默认账号的凭据，
        两者必须成对出现（与 Bearer 令牌二选一即可作为授权凭据）。
      - ``new_username`` / ``new_password``：重设后的用户名 / 密码，
        两者至少提供一个（可只改其一，也可一并重设）。
    """

    current_username: str | None = Field(default=None, min_length=1, max_length=64)
    current_password: str | None = Field(default=None, min_length=1, max_length=128)
    new_username: str | None = Field(default=None, min_length=2, max_length=64)
    new_password: str | None = Field(default=None, min_length=6, max_length=128)

    @model_validator(mode="after")
    def _check_payload(self) -> "DefaultAccountReset":
        """校验字段组合：新值至少一个；当前凭据成对出现。"""
        if self.new_username is None and self.new_password is None:
            raise ValueError("new_username 与 new_password 至少提供一个")
        if (self.current_username is None) != (self.current_password is None):
            raise ValueError("current_username 与 current_password 必须成对提供")
        return self


class UserPublic(BaseModel):
    """对外用户视图（不含密码哈希）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: EmailStr | None = None
    created_at: datetime


class RefreshTokenPublic(BaseModel):
    """对外刷新令牌视图（不含令牌原文）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    revoked: bool
    expires_at: datetime
