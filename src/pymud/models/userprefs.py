"""用户配置旁挂表（用户级与设备级），与框架用户表共享元数据。"""
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app_framework.persistence.models import Base


class UserPref(Base):
    """每位用户每个配置名仅保存一份 JSON 值。"""

    __tablename__ = "user_prefs"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_user_prefs_user_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(64), index=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class DevicePref(Base):
    """每位用户每个客户端设备各配置名保存一份 JSON 值。

    设备级配置（前端布局 / 编辑器宽度 / 表格列宽等）与用户级 ``user_prefs``
    分开存储；新表由 ``Base.metadata.create_all`` 在存量 ``app.db`` 启动时自动补建。
    """

    __tablename__ = "device_prefs"
    __table_args__ = (
        UniqueConstraint("user_id", "device_id", "key", name="uq_device_prefs_user_device_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    key: Mapped[str] = mapped_column(String(64), index=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
