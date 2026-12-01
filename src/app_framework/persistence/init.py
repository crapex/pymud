"""持久化初始化：建表 + 默认管理员注入。

在应用启动（lifespan）时调用，完成引擎绑定与初始数据准备。
"""
from __future__ import annotations

from app_framework.config.settings import Settings
from app_framework.persistence.engine import init_db, session_scope, set_default_engine
from app_framework.persistence.models import User
from app_framework.persistence.repositories import UserRepository
from app_framework.persistence.security import hash_password

# 默认管理员账号（仅用于开发便利；生产应通过配置关闭或自行管理）
DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "admin123"
DEFAULT_ADMIN_EMAIL = "admin@example.com"


async def setup_persistence(engine, settings: Settings) -> None:
    """启动期持久化初始化。

    步骤：
      1. 注册模块级默认引擎（供 get_session 无参调用）。
      2. 建表（create_all）。
      3. 若开启开关且不存在，则注入默认管理员。

    参数:
        engine:   已创建的异步引擎。
        settings: 框架配置。
    """
    # 绑定默认引擎
    set_default_engine(engine)
    # 建表
    await init_db(engine)

    # 默认管理员注入（受配置控制）
    if settings.create_default_admin:
        # 使用会话层写入（通过 UserRepository 走哈希）
        async with session_scope(engine) as s:
            existing = await UserRepository.get_user_by_username(
                s, DEFAULT_ADMIN_USERNAME
            )
            if existing is None:
                await UserRepository.create_user(
                    s,
                    username=DEFAULT_ADMIN_USERNAME,
                    password=DEFAULT_ADMIN_PASSWORD,
                    email=DEFAULT_ADMIN_EMAIL,
                )
                await s.commit()
