"""app.db 升级：兼容旧版数据库，自动补建新表并为已有表补齐新列。"""
from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app_framework.persistence.models import Base
# 导入 pymud 旁挂模型，确保它们注册进 Base.metadata（create_all 才会建表）。
from pymud.models.broadcast import BroadcastMessage  # noqa: F401
from pymud.models.userprefs import DevicePref, UserPref  # noqa: F401


#: broadcast_messages 可能缺失的列及补列 DDL（create_all 不会给已有表加列）。
_BROADCAST_COLUMN_DDL: dict[str, str] = {
    "message_id": "VARCHAR(64) NOT NULL DEFAULT ''",
    "created_at_ns": "BIGINT NOT NULL DEFAULT 0",
    "timestamp": "VARCHAR(64) NOT NULL DEFAULT ''",
    "session_name": "VARCHAR(255) NOT NULL DEFAULT ''",
    "panel": "VARCHAR(255) NOT NULL DEFAULT ''",
    "text": "TEXT NOT NULL DEFAULT ''",
    "img_json": "TEXT NOT NULL DEFAULT '\"\"'",
    "payload_json": "TEXT NOT NULL DEFAULT '{}'",
}


def _upgrade_sync(conn) -> None:
    """同步升级流程（在 async engine 的 run_sync 中执行）。"""
    Base.metadata.create_all(conn)
    inspector = inspect(conn)
    if not inspector.has_table("broadcast_messages"):
        return
    existing = {col["name"] for col in inspector.get_columns("broadcast_messages")}
    for name, ddl in _BROADCAST_COLUMN_DDL.items():
        if name in existing:
            continue
        conn.execute(text(f'ALTER TABLE broadcast_messages ADD COLUMN "{name}" {ddl}'))
    # 旧表补列后补齐查询索引（幂等）。
    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_broadcast_messages_created "
            "ON broadcast_messages (created_at_ns)"
        )
    )
    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_broadcast_messages_session_created "
            "ON broadcast_messages (session_name, created_at_ns)"
        )
    )
    conn.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_broadcast_messages_panel_created "
            "ON broadcast_messages (panel, created_at_ns)"
        )
    )


async def upgrade_app_db(engine: AsyncEngine) -> None:
    """升级应用主库 app.db（幂等）。

    - 旧版 app.db 缺少的新表由 ``Base.metadata.create_all`` 自动补建；
    - 已有表缺少的新列通过 ``ALTER TABLE ADD COLUMN`` 补齐（create_all 不做）；
    - 不会修改/删除旧表已有数据。
    """
    async with engine.begin() as conn:
        await conn.run_sync(_upgrade_sync)
