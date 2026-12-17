"""日志管理 Provider（受 ``settings.log_enabled`` 控制）。

端点：
  - ``GET    /api/v1/logs``         按级别 / logger / request_id / 关键字 / 时间范围筛选，分页返回
  - ``DELETE /api/v1/logs``         按同一组筛选条件删除（必须至少给一个条件）
  - ``DELETE /api/v1/logs/all``     清空全部日志行
  - ``POST   /api/v1/logs/compact`` 回收日志库空间（SQLite VACUUM）

守卫统一为 ``get_current_user``（任意已登录用户可读、可删、可瘦身）。
删除与瘦身是**两个独立动作**：删行不会让 SQLite 文件变小，回收空间必须
另外调 compact。
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.i18n import t
from app_framework.logs.models import LogEntry
from app_framework.logs.store import (
    CompactFailedError,
    CompactUnsupportedError,
    clear_log_rows,
    compact_log_db,
    delete_log_rows,
    get_log_engine,
    get_log_session,
    log_db_size_bytes,
    log_filter_conditions,
)
from app_framework.persistence.engine import session_scope
from app_framework.response import fail, ok

# 日志管理功能业务码（框架功能 202xx，见 docs/error-code-spec.md）
LOG_DELETE_NO_FILTER = 20201    # 删除条件缺失（400）
LOG_DB_NOT_READY = 20202         # 日志库未就绪（503）
LOG_COMPACT_FAILED = 20203       # 瘦身失败（500）
LOG_COMPACT_UNSUPPORTED = 20204  # 数据库不支持瘦身（501）


class LogsProvider(RouterProvider):
    """日志查询与日志库维护路由。"""

    def __init__(self) -> None:
        # 不接收 settings：挂载与否已由 FrameworkApp 依据 log_enabled 决定，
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
            conditions = log_filter_conditions(
                level=level,
                logger=logger,
                request_id=request_id,
                keyword=keyword,
                since=since,
                until=until,
            )
            if conditions:
                stmt = stmt.where(*conditions)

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
                    # 日志库当前体积（字节）：前端据此显示「库有多大」
                    "db_size_bytes": log_db_size_bytes(get_log_engine()),
                }
            )

        @self.router.delete("")
        async def delete_logs(
            response: Response,
            level: str | None = Query(None, description="级别名，如 INFO / ERROR"),
            logger: str | None = Query(None, description="logger 名（精确匹配）"),
            request_id: str | None = Query(None, description="按请求 ID 精确匹配"),
            keyword: str | None = Query(None, description="消息正文模糊匹配"),
            since: datetime | None = Query(None, description="起始时间（含）"),
            until: datetime | None = Query(None, description="结束时间（含）"),
            _user=Depends(get_current_user),
        ):
            """按筛选条件删除日志行，返回被删除行数。

            筛选参数与查询端点完全一致（同一份条件构造逻辑）。**必须至少
            给出一个条件**——否则会清掉整库，直接返回 20201 / HTTP 400。
            """
            engine = get_log_engine()
            if engine is None:
                response.status_code = 503
                return fail(code=LOG_DB_NOT_READY, message=t("logs.db_not_ready"))
            if not any((level, logger, request_id, keyword, since, until)):
                response.status_code = 400
                return fail(
                    code=LOG_DELETE_NO_FILTER, message=t("logs.delete.no_filter")
                )
            async with session_scope(engine) as session:
                deleted = await delete_log_rows(
                    session,
                    level=level,
                    logger=logger,
                    request_id=request_id,
                    keyword=keyword,
                    since=since,
                    until=until,
                )
            return ok(data={"deleted": deleted})

        @self.router.delete("/all")
        async def clear_logs(response: Response, _user=Depends(get_current_user)):
            """清空全部日志行，返回被删除行数。"""
            engine = get_log_engine()
            if engine is None:
                response.status_code = 503
                return fail(code=LOG_DB_NOT_READY, message=t("logs.db_not_ready"))
            async with session_scope(engine) as session:
                deleted = await clear_log_rows(session)
            return ok(data={"deleted": deleted})

        @self.router.post("/compact")
        async def compact_logs(response: Response, _user=Depends(get_current_user)):
            """回收日志库空间，返回 ``{size_before, size_after, reclaimed}``。

            删行不会让文件变小——空间回收是独立动作。
            """
            engine = get_log_engine()
            if engine is None:
                response.status_code = 503
                return fail(code=LOG_DB_NOT_READY, message=t("logs.db_not_ready"))
            try:
                result = await compact_log_db(engine)
            except CompactUnsupportedError:
                response.status_code = 501
                return fail(
                    code=LOG_COMPACT_UNSUPPORTED, message=t("logs.compact.unsupported")
                )
            except CompactFailedError:
                response.status_code = 500
                return fail(code=LOG_COMPACT_FAILED, message=t("logs.compact.failed"))
            return ok(data=result)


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
