"""用户仓储：封装用户相关的数据库操作（异步）。

业务/认证模块通过本模块与 ORM 交互，避免散落 SQL。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app_framework.persistence.models import DefaultAccount, RefreshToken, User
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
    async def update_username(
        session: AsyncSession, user_id: int, new_username: str
    ) -> bool:
        """更新用户名（不落库，由调用方决定何时 commit）。

        注意：JWT 的 ``sub`` 是用户名，改名后该用户的既有 access / refresh
        令牌都会失效（库里查不到旧用户名的记录）。

        参数:
            session:      异步会话。
            user_id:      用户 ID。
            new_username: 新用户名（唯一性由数据库约束保证）。
        返回:
            bool: 找到并已更新返回 True，用户不存在返回 False。
        """
        user = await session.get(User, user_id)
        if user is None:
            return False
        user.username = new_username
        return True

    @staticmethod
    async def revoke_user_refresh_tokens(
        session: AsyncSession, user_id: int
    ) -> int:
        """吊销指定用户的全部未失效 refresh 令牌。

        用途：改密 / 改名后让旧会话立即失效（配合换发新令牌）。

        参数:
            session: 异步会话。
            user_id: 用户 ID。
        返回:
            int: 本次吊销的令牌条数。
        """
        stmt = select(RefreshToken).where(
            RefreshToken.user_id == user_id, RefreshToken.revoked.is_(False)
        )
        result = await session.execute(stmt)
        tokens = result.scalars().all()
        for rt in tokens:
            rt.revoked = True
        return len(tokens)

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


class DefaultAccountRepository:
    """默认账号标记的数据访问层（静态方法集合）。

    标记表只存一行：``user_id`` 指向框架注入的运维账号所在的用户行。
    通过它，框架在默认账号被改名后仍能认出「谁才是默认账号」。
    """

    @staticmethod
    async def get_default_account(session: AsyncSession) -> DefaultAccount | None:
        """读取默认账号标记行（不存在返回 None）。"""
        stmt = select(DefaultAccount).limit(1)
        result = await session.execute(stmt)
        return result.scalars().first()

    @staticmethod
    async def get_default_user(session: AsyncSession) -> User | None:
        """读取默认账号标记指向的用户。

        返回:
            User | None: 标记存在且用户仍在库中时返回该用户；
            标记缺失（从未注入）或用户已被删除时返回 None。
        """
        stmt = select(User).join(DefaultAccount, DefaultAccount.user_id == User.id)
        result = await session.execute(stmt)
        return result.scalars().first()

    @staticmethod
    async def set_default_account(
        session: AsyncSession, user_id: int
    ) -> DefaultAccount:
        """把默认账号标记指向指定用户（已有标记则复用该行）。

        不落库，由调用方决定何时 commit。

        参数:
            session: 异步会话。
            user_id: 用户 ID。
        返回:
            DefaultAccount: 标记行。
        """
        existing = await DefaultAccountRepository.get_default_account(session)
        if existing is not None:
            existing.user_id = user_id
            await session.flush()
            return existing
        marker = DefaultAccount(user_id=user_id)
        session.add(marker)
        await session.flush()
        return marker
