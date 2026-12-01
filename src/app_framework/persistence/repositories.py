"""用户仓储：封装用户相关的数据库操作（异步）。

业务/认证模块通过本模块与 ORM 交互，避免散落 SQL。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app_framework.persistence.models import RefreshToken, User
from app_framework.persistence.schemas import UserCreate
from app_framework.persistence.security import hash_password


class UserRepository:
    """用户数据访问层（静态方法集合）。"""

    @staticmethod
    async def create_user(
        session: AsyncSession,
        username: str,
        password: str,
        email: str | None = None,
    ) -> User:
        """创建用户（密码在落库前哈希）。

        参数:
            session:  异步会话。
            username: 用户名。
            password: 明文密码（将被哈希）。
            email:    可选邮箱。
        返回:
            User: 已持久化的用户对象。
        """
        user = User(
            username=username,
            password_hash=hash_password(password),
            email=email,
        )
        session.add(user)
        await session.flush()  # 触发主键生成
        return user

    @staticmethod
    async def get_user_by_username(
        session: AsyncSession, username: str
    ) -> User | None:
        """按用户名查询用户。

        参数:
            session:  异步会话。
            username: 用户名。
        返回:
            User | None: 命中返回用户，否则 None。
        """
        stmt = select(User).where(User.username == username)
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_user_by_id(session: AsyncSession, user_id: int) -> User | None:
        """按主键查询用户。"""
        return await session.get(User, user_id)

    @staticmethod
    async def update_password_hash(
        session: AsyncSession, user_id: int, new_password_hash: str
    ) -> bool:
        """更新用户密码哈希（不落库，由调用方决定何时 commit）。

        参数:
            session:            异步会话。
            user_id:            用户 ID。
            new_password_hash:  新的 bcrypt 哈希（明文哈希由调用方完成）。
        返回:
            bool: 找到并已更新返回 True，用户不存在返回 False。
        """
        user = await session.get(User, user_id)
        if user is None:
            return False
        user.password_hash = new_password_hash
        return True

    @staticmethod
    async def create_refresh_token(
        session: AsyncSession, user_id: int, token: str, expires_at
    ) -> RefreshToken:
        """写入一条刷新令牌记录。

        参数:
            session:    异步会话。
            user_id:   所属用户 ID。
            token:     令牌字符串。
            expires_at: 过期时间（datetime）。
        返回:
            RefreshToken: 已持久化记录。
        """
        rt = RefreshToken(user_id=user_id, token=token, expires_at=expires_at)
        session.add(rt)
        await session.flush()
        return rt

    @staticmethod
    async def get_refresh_token(
        session: AsyncSession, token: str
    ) -> RefreshToken | None:
        """按令牌字符串查询刷新令牌记录。"""
        stmt = select(RefreshToken).where(RefreshToken.token == token)
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    @staticmethod
    async def revoke_refresh_token(session: AsyncSession, token: str) -> bool:
        """吊销指定刷新令牌（置 revoked=True）。

        参数:
            session: 异步会话。
            token:   令牌字符串。
        返回:
            bool: 是否找到并吊销。
        """
        rt = await UserRepository.get_refresh_token(session, token)
        if rt is None:
            return False
        rt.revoked = True
        return True
