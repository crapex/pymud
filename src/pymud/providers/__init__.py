"""pymud 业务 REST 端点层公开 API（§2.5）。

业务 ``RouterProvider`` 子类，由 ``PymudFastAPIApp.register_default_routes`` 通过
``use_providers(...)`` 挂载：

===================== ========================================= ================
Provider              端点                                        v0.2 议题
===================== ========================================= ================
PyMudProvider         /api/v1/pymud 下的预设/配置/会话集合/WS     -
SessionProvider       /api/v1/session 下的会话详情查询            #2 / #3
UserPrefsProvider     /api/v1/userprefs 用户偏好                  -
FontsProvider         /fonts/* 字体静态资源                        -
SqliteProvider        /api/v1/sqlite SQLite 在线查看/编辑           -
===================== ========================================= ================

均无父类端点需要接管（不继承框架 Provider），故走 ``super().__init__(prefix, tags)``
常规路径，不需要 ``include_parent_endpoints``。
"""
from __future__ import annotations

from pymud.providers.pymud import PyMudProvider
from pymud.providers.sessions import SessionProvider
from pymud.providers.userprefs import UserPrefsProvider
from pymud.providers.fonts import FontsProvider
from pymud.providers.sqlite import SqliteProvider
from pymud.providers.styles import StylesProvider
from pymud.providers.export import ExportProvider
from pymud.providers.storage import StorageProvider

__all__ = [
    "PyMudProvider",
    "SessionProvider",
    "UserPrefsProvider",
    "FontsProvider",
    "SqliteProvider",
    "StylesProvider",
    "ExportProvider",
    "StorageProvider",
]
