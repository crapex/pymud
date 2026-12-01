"""持久化：异步 SQLAlchemy 引擎与会话。

封装异步引擎的创建、会话依赖与建表逻辑，供业务层与认证模块复用。
"""
from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app_framework.config.settings import Settings
from app_framework.persistence.models import Base


def create_engine(settings: Settings) -> AsyncEngine:
    """根据配置创建异步数据库引擎。

    参数:
        settings: 框架配置（提供 db_url）。
    返回:
        AsyncEngine: 异步 SQLAlchemy 引擎。
    """
    return create_async_engine(settings.db_url, echo=False, future=True)


def _make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """构建异步会话工厂。"""
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖版会话供给：从模块级默认引擎取会话。

    用于路由 Depends，避免把 engine 参数暴露给 FastAPI 参数解析。
    """
    if _default_engine is None:
        raise RuntimeError("引擎未初始化，无法提供会话")
    factory = _make_session_factory(_default_engine)
    async with factory() as session:
        yield session


class session_scope:
    """异步会话上下文管理器（供非 Depends 场景使用，如脚本/测试）。"""

    def __init__(self, engine: AsyncEngine | None = None) -> None:
        self.engine = engine or _default_engine
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> AsyncSession:
        factory = _make_session_factory(self.engine)
        self._session = factory()
        return self._session

    async def __aexit__(self, *exc) -> None:
        if self._session is not None:
            await self._session.close()


# 模块级默认引擎（由 init 时设置）
_default_engine: AsyncEngine | None = None


async def init_db(engine: AsyncEngine | None = None) -> None:
    """创建所有已注册模型的表（等同于 create_all）。

    参数:
        engine: 可选引擎；为 None 时复用模块级默认引擎。
    """
    target = engine or _default_engine
    if target is None:
        raise RuntimeError("引擎未初始化，无法建表")
    async with target.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


def set_default_engine(engine: AsyncEngine) -> None:
    """设置模块级默认引擎（供 get_db_session/init_db 在无参调用时使用）。

    参数:
        engine: 已创建的异步引擎。
    """
    global _default_engine
    _default_engine = engine
