"""持久化：Pydantic Schema 定义。

用于请求/响应校验，与 ORM 模型解耦；通过 from_attributes 从 ORM 转换。
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserCreate(BaseModel):
    """创建用户请求体（含明文密码，落库前由仓储哈希）。"""

    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    email: EmailStr | None = None


class PasswordChange(BaseModel):
    """修改当前用户密码的请求体（字段与 UserCreate 的密码约束风格一致）。"""

    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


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
