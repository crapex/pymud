"""pymud 业务 REST 端点层公开 API（§2.5）。

4 个 ``RouterProvider`` 子类，由 ``PymudApp.register_default_routes`` 通过
``use_providers(...)`` 一次性挂载：

===================== ========================================= ================
Provider              端点                                        v0.2 议题
===================== ========================================= ================
SessionsProvider      POST/GET /sessions, GET/DELETE /sessions/{id}     #2
SessionEventsProvider GET /sessions/{id}/events?since&until&type        #2 / #10
SessionScriptsProvider GET /sessions/{id}/scripts, POST .../reload       #3
UserdataSettingsProvider GET /userdata/config                            #11
===================== ========================================= ================

均无父类端点需要接管（不继承框架 Provider），故走 ``super().__init__(prefix, tags)``
常规路径，不需要 ``include_parent_endpoints``。
"""
from __future__ import annotations

from pymud.providers.pymud import PyMudProvider
from pymud.providers.events import SessionEventsProvider
from pymud.providers.scripts import SessionScriptsProvider
from pymud.providers.sessions import SessionsProvider
from pymud.providers.userdata import UserdataSettingsProvider
from pymud.providers.userprefs import UserPrefsProvider
from pymud.providers.fonts import FontsProvider

__all__ = [
    "PyMudProvider",
    "SessionEventsProvider",
    "SessionScriptsProvider",
    "SessionsProvider",
    "UserdataSettingsProvider",
    "UserPrefsProvider",
    "FontsProvider",
]
