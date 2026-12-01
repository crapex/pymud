"""日志查询 Provider（受 ``settings.log_query_enabled`` 控制）。

端点：``GET /api/v1/logs``——按级别 / logger / request_id / 关键字 / 时间范围筛选，
分页返回。守卫为 ``get_current_user``（任意已登录用户可读）。

范围刻意收敛：本期只做列表查询，不做 /logs/{id}、/logs/stats、DELETE /logs。
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.logs.models import LogEntry
from app_framework.logs.store import get_log_session
from app_framework.response import ok


class LogsProvider(RouterProvider):
    """日志查询路由。"""

    def __init__(self) -> None:
        # 不接收 settings：挂载与否已由 FrameworkApp 依据 log_query_enabled 决定，
        # 端点内部用不到配置。确有需要时再加参数。
        super().__init__(prefix="/api/v1/logs", tags=["logs"])

    def register_endpoints(self) -> None:
        @self.router.get("")
        async def list_logs(
            level: str | None = Query(None, description="级别名，如 INFO / ERROR"),
            logger: str | None = Query(None, description="logger 名（精确匹配）"),
            request_id: str | None = Query(None, description="按请求 ID 精确匹配"),
            keyword: str | None = Query(None, description="消息正文模糊匹配"),
            since: datetime | None = Query(None, description="起始时间（含）"),
            until: datetime | None = Query(None, description="结束时间（含）"),
            limit: int = Query(50, ge=1, le=500),
            offset: int = Query(0, ge=0),
            _user=Depends(get_current_user),
            session: AsyncSession = Depends(get_log_session),
        ):
            """分页查询日志。参数非法由全局 RequestValidationError 处理器
            统一转成 code=10001 / HTTP 422 的信封。"""
            stmt = select(LogEntry)
            if level:
                stmt = stmt.where(LogEntry.level == level.upper())
            if logger:
                stmt = stmt.where(LogEntry.logger == logger)
            if request_id:
                stmt = stmt.where(LogEntry.request_id == request_id)
            if keyword:
                stmt = stmt.where(LogEntry.message.ilike(f"%{keyword}%"))
            if since:
                stmt = stmt.where(LogEntry.created_at >= since)
            if until:
                stmt = stmt.where(LogEntry.created_at <= until)

            total = await session.scalar(
                select(func.count()).select_from(stmt.subquery())
            )
            rows = await session.scalars(
                stmt.order_by(LogEntry.created_at.desc(), LogEntry.id.desc())
                .offset(offset)
                .limit(limit)
            )
            items = [_serialize(r) for r in rows.all()]
            return ok(
                data={
                    "items": items,
                    "total": int(total or 0),
                    "limit": limit,
                    "offset": offset,
                }
            )


def _serialize(row: LogEntry) -> dict:
    """ORM 行转可 JSON 序列化的 dict。"""
    return {
        "id": row.id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "level": row.level,
        "level_no": row.level_no,
        "logger": row.logger,
        "message": row.message,
        "request_id": row.request_id,
        "module": row.module,
        "func_name": row.func_name,
        "line_no": row.line_no,
        "exc_text": row.exc_text,
    }