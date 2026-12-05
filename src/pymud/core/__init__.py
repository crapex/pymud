"""pymud 核心层公开 API。

core/ 目录同时承载三类内容：
- 工具：constants（常量）/ helper（Helper）/ logger（Logger）
- 会话子系统（原 session/ 目录整体迁入）：session.py / pymud.py / objects.py
  / modules.py / decorators.py / protocol.py

`Session` / `Settings` / `SessionContext` 采用 PEP 562 惰性导出：
core/session.py 里有 `from pymud.core import PLAIN_TEXT_REGX`（同包回引），
若这里 eager import core.session 就会形成
`core.__init__ → core.session → core.__init__` 的循环导入。
惰性导出既保住 `from pymud.core import Session` 的用法，又不断开导入环。
"""
from pymud.core.constants import PYMUD_APP_NAME, PYMUD_APP_VERSION, PYMUD_AUTHOR, PLAIN_TEXT_REGX

__all__ = [
    "PYMUD_APP_NAME", "PYMUD_APP_VERSION", "PYMUD_AUTHOR", "PLAIN_TEXT_REGX",
    "Settings",
    "SessionContext",
    "Session",
]


def __getattr__(name: str):
    """PEP 562 惰性导出，避免 core.__init__ ↔ core.session 循环导入。"""
    if name == "Settings":
        from pymud.models import Settings
        return Settings
    if name == "SessionContext":
        from pymud.models import SessionContext
        return SessionContext
    if name == "Session":
        from pymud.core.session import Session
        return Session
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
