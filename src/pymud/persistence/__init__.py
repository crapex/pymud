"""会话数据持久化（SQLite）：TraceHistory + 变量快照 / 变更日志。

分层约定（见 ``tests/test_layering.py``）：
- 本包是适配器，只依赖 ``models`` / ``extras``，不 import ``core`` / ``ws`` / ``app``；
- core 通过 ``core/ports.py`` 的 ``SessionPersistencePort`` 使用能力，实现在 app 层注入。
"""
from pymud.persistence.paths import (
    find_session_db,
    session_db_path,
    session_slug,
    sessions_root,
)
from pymud.persistence.schema import SCHEMA_VERSION, connect, init_schema
from pymud.persistence.sink import SessionSink

__all__ = [
    "SCHEMA_VERSION",
    "SessionSink",
    "connect",
    "find_session_db",
    "init_schema",
    "session_db_path",
    "session_slug",
    "sessions_root",
]
