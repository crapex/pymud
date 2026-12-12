"""持久化：ORM 模型定义（SQLAlchemy 2.0 async 风格）。

包含：
  - Base: 所有模型的声明基类。
  - User: 用户（用户名 / 密码哈希 / 邮箱）。
  - RefreshToken: 刷新令牌（落库以支持吊销/轮转）。
  - DefaultAccount: 默认账号标记（单行，指向框架注入的运维账号）。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Boolean
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    """返回当前 UTC 时间（带时区），用于时间字段默认值。"""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


class User(Base):
    """用户表。"""

    __tablename__ = "users"

    # 主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 用户名（唯一）
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # 密码哈希（bcrypt 结果，不存明文）
    password_hash: Mapped[str] = mapped_column(String(255))
    # 邮箱
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 创建时间
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    # 关联的刷新令牌
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class RefreshToken(Base):
    """刷新令牌表（落库以支持吊销/轮转）。"""

    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 所属用户
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # 令牌本身（JWT 字符串或随机串）
    token: Mapped[str] = mapped_column(String(512), unique=True, index=True)
    # 是否已被吊销
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    # 过期时间
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # 创建时间
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    user: Mapped["User"] = relationship(back_populates="refresh_tokens")


class DefaultAccount(Base):
    """默认账号标记表（固定单行）。

    框架首启注入运维账号（默认管理员）时写入一行，指向 ``users`` 表中的那条记录。
    该标记让「默认账号」在**改名后仍可被稳定识别**——否则框架无法区分
    「被改过名的 admin」与「后来注册的用户」。

    为什么单独建表而不给 ``users`` 加一列：本项目没有迁移工具，只有
    ``Base.metadata.create_all``——**新表**对存量库自动生效（create_all 会补建），
    而给已有表**加列**对存量库无效（create_all 不做 ALTER）。
    """

    __tablename__ = "default_account"

    # 主键（单行语义，固定 id=1）
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 指向默认账号所在的用户行
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    # 创建时间
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
