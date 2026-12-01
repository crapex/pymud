"""日志表模型。

刻意与业务 ``Base`` 分开：``log_db_url`` 可以指向另一个数据库，建表时
必须只建日志表，绝不能把 ``users`` / ``refresh_tokens`` 一并建过去
（框架的 ``init_db()`` 写死了 ``Base.metadata``，因此这里不复用它）。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utcnow() -> datetime:
    """当前 UTC 时间（带时区）。

    用 ``timezone.utc`` 而非 3.11 才有的 ``datetime.UTC``——框架
    ``requires-python`` 下限是 3.10。
    """
    return datetime.now(timezone.utc)


class LogBase(DeclarativeBase):
    """日志库独立的声明基类。"""


class LogEntry(LogBase):
    """单条日志记录。"""

    __tablename__ = "app_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 落库时间（按 UTC 存，查询端点按需转换展示）
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, index=True
    )
    # 级别名（INFO / ERROR ...）与数值，便于按数值范围筛选
    level: Mapped[str] = mapped_column(String(16), index=True)
    level_no: Mapped[int] = mapped_column(Integer)
    # 产生日志的 logger 名
    logger: Mapped[str] = mapped_column(String(255), index=True)
    # 已格式化的日志正文
    message: Mapped[str] = mapped_column(Text)
    # 请求 ID：关联到一次 HTTP 请求（WebSocket / 框架内部日志可能为空）
    request_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    # 调用点定位，便于定位到源码
    module: Mapped[str | None] = mapped_column(String(255), nullable=True)
    func_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    line_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 异常堆栈（logger.exception / exc_info=True 时才有）
    exc_text: Mapped[str | None] = mapped_column(Text, nullable=True)