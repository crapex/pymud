"""会话库 schema 与连接工具。

单库同时承载 ``traces`` / ``variables`` / ``var_changes``（议题 #9 的结论：
同库才能让变量快照与事件写入落在同一个文件与同一次事务域里）。
WAL + ``synchronous=NORMAL``：写不阻塞读（``/editor`` 可边跑边看）。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 2

_DDL = (
    "CREATE TABLE IF NOT EXISTS meta ("
    "  key TEXT PRIMARY KEY,"
    "  value TEXT NOT NULL"
    ")",
    "CREATE TABLE IF NOT EXISTS traces ("
    "  seq INTEGER PRIMARY KEY,"
    "  ts_ns INTEGER NOT NULL,"
    "  kind TEXT NOT NULL,"
    "  payload TEXT NOT NULL"
    ")",
    "CREATE INDEX IF NOT EXISTS ix_traces_ts ON traces(ts_ns)",
    "CREATE INDEX IF NOT EXISTS ix_traces_kind ON traces(kind)",
    "CREATE TABLE IF NOT EXISTS variables ("
    "  name TEXT PRIMARY KEY,"
    "  value BLOB NOT NULL,"
    "  preview TEXT,"
    "  updated_ns INTEGER NOT NULL"
    ")",
    "CREATE TABLE IF NOT EXISTS var_changes ("
    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "  ts_ns INTEGER NOT NULL,"
    "  var_seq INTEGER NOT NULL,"
    "  name TEXT NOT NULL,"
    "  change TEXT NOT NULL,"
    "  old_value BLOB,"
    "  new_value BLOB,"
    "  direction TEXT,"
    "  delta REAL"
    ")",
    "CREATE INDEX IF NOT EXISTS ix_var_changes_ts ON var_changes(ts_ns)",
    # 用户级命名 Logger 日志（默认会话 Logger 只做 trace_enabled 开关，不写此表）
    "CREATE TABLE IF NOT EXISTS logger_logs ("
    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "  ts_ns INTEGER NOT NULL,"
    "  logger TEXT NOT NULL,"
    "  run TEXT NOT NULL DEFAULT '',"
    "  content TEXT NOT NULL,"
    "  raw INTEGER NOT NULL DEFAULT 0"
    ")",
    "CREATE INDEX IF NOT EXISTS ix_logger_logs_logger_id ON logger_logs(logger, id)",
    "CREATE INDEX IF NOT EXISTS ix_logger_logs_ts ON logger_logs(ts_ns)",
)


def connect(path: Path | str, *, readonly: bool = False) -> sqlite3.Connection:
    """打开会话库连接。

    - 可写连接：自动建父目录、WAL + synchronous=NORMAL、``check_same_thread=False``
      （写批由后台线程串行执行，读连接各自独立）；
    - 只读连接：``mode=ro`` URI，避免只读查询产生 ``-wal`` / ``-shm``。
    """
    path = Path(path)
    if readonly:
        conn = sqlite3.connect(
            f"file:{path.as_posix()}?mode=ro", uri=True, timeout=5.0
        )
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=5.0, check_same_thread=False)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """建表 + 写 ``user_version``（幂等）。"""
    for stmt in _DDL:
        conn.execute(stmt)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
