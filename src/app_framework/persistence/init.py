"""持久化初始化：建表 + 默认管理员注入。

在应用启动（lifespan）时调用，完成引擎绑定与初始数据准备。
"""
from __future__ import annotations

from app_framework.config.settings import Settings
from app_framework.persistence.engine import init_db, session_scope, set_default_engine
from app_framework.persistence.repositories import (
    DefaultAccountRepository,
    UserRepository,
)

# 默认管理员账号（仅用于开发便利；生产应通过配置关闭或自行管理）
DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "admin123"
DEFAULT_ADMIN_EMAIL = "admin@example.com"


async def setup_persistence(engine, settings: Settings) -> None:
    """启动期持久化初始化。

    步骤：
      1. 注册模块级默认引擎（供 get_session 无参调用）。
      2. 建表（create_all）。
      3. 若开启开关且尚未登记，则注入（或认领）默认管理员。

    默认账号的**认领语义**（默认账号可被改名后的关键）：
      框架用 ``default_account`` 标记表记录「哪个用户是默认账号」。

      - 标记已存在 → 默认账号可能已被改名 / 改密，**什么都不做**。
        （旧实现只看「名为 admin 的用户是否存在」，改名后重启会复活一个
        admin/admin123 的高权账号——此处已修正。）
      - 标记不存在但 ``admin`` 已存在 → **认领**它并补写标记，
        兼容升级前的存量库（不改其密码、不重复创建）。
      - 标记不存在且 ``admin`` 也不存在 → 创建默认管理员并写入标记。

    参数:
        engine:   已创建的异步引擎。
        settings: 框架配置。
    """
    # 绑定默认引擎
    set_default_engine(engine)
    # 建表
    await init_db(engine)

    # 默认管理员注入（受配置控制）
    if not settings.create_default_admin:
        return

    # 使用会话层写入（通过 UserRepository 走哈希）
    async with session_scope(engine) as s:
        marker = await DefaultAccountRepository.get_default_account(s)
        if marker is not None:
            # 默认账号已登记（可能已被改名）——不重复创建，也不再复活 admin
            return

        user = await UserRepository.get_user_by_username(s, DEFAULT_ADMIN_USERNAME)
        if user is None:
            user = await UserRepository.create_user(
                s,
                username=DEFAULT_ADMIN_USERNAME,
                password=DEFAULT_ADMIN_PASSWORD,
                email=DEFAULT_ADMIN_EMAIL,
            )
        # 认领（存量库）或登记（新建）默认账号标记
        await DefaultAccountRepository.set_default_account(s, user.id)
        await s.commit()
