"""pymud 鉴权薄封装（v5 决策 2026-09-26）。

A 风格 + override verify_user 钩子：
- 继承 framework AuthProvider，挂到 /api/v1/auth/*
- 业务侧手动实现 verify_user 替换 framework 默认的 bcrypt 路径
- parse_credentials 沿用 framework 默认（OAuth2 表单 + JSON 双解析）
- 通过 use_providers(PymudAuthProvider(self.settings)) 装配
"""
from __future__ import annotations

from app_framework.auth.routers import AuthProvider as FrameworkAuthProvider
from app_framework.config.settings import Settings
from app_framework.persistence.models import User


class PyMudAuthProvider(FrameworkAuthProvider):
    """pymud 鉴权 Provider：复用父类全部端点，override 校验钩子。

    父类 AuthProvider 提供：
      POST /api/v1/auth/register  公开注册
      POST /api/v1/auth/login     登录（继承 parse_credentials，override verify_user）
      POST /api/v1/auth/refresh   refresh 换 access
      POST /api/v1/auth/logout    吊销 refresh
      PUT  /api/v1/auth/password  修改密码（继承 verify_user）

    本子类 override verify_user：替换 framework 默认的 bcrypt 路径（v5 决策）。
    parse_credentials 沿用 framework 默认（OAuth2 表单 + JSON 双解析）。
    """

    def __init__(self, settings: Settings | None = None) -> None:
        # 保留 v4 已有的签名（settings | None = None，向后兼容）
        # 父类 AuthProvider.__init__ 已经处理 self.settings，无需显式赋值
        super().__init__(settings)

        # logger = logging.getLogger("uvicorn.error")
        # logger.info(msg=f"The user is {username}, and password is {password}。")

    def verify_user(self, user: User, password: str) -> bool:
        """验证用户密码（pymud 业务侧手动实现）。

        v6决策（2026-10-02）：退回到使用框架默认的方式
        """
        return super().verify_user(user, password)


__all__ = ["PyMudAuthProvider"]