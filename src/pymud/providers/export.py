"""统一导出入口：/api/v1/pymud/export。

覆盖四类数据源（同一套请求参数与下载响应约定）：
- ``events``   会话库 traces（ansi / txt / json）
- ``logger``   会话库 logger_logs（ansi / txt / json）
- ``logs``     服务端日志库 app_logs（json / txt）
- ``broadcast`` app.db 广播历史 broadcast_messages（json / txt）

各来源的筛选条件沿用对应查询端点的语义，空值视作未传。
"""
from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Optional

from fastapi import Depends, Query, Response
from sqlalchemy import select

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.logs.models import LogEntry
from app_framework.logs.store import get_log_engine, log_filter_conditions
from app_framework.persistence.engine import get_db_session, session_scope
from app_framework.persistence.models import User
from app_framework.response import fail

from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.i18n import t
from pymud.models.settings import Settings
from pymud.persistence.broadcast import fetch_broadcast_history_for_export
from pymud.persistence.export import (
    EXPORT_FORMATS,
    STRUCTURED_EXPORT_FORMATS,
    render_broadcast_export,
    render_export,
    render_logs_export,
)
from pymud.persistence.paths import find_session_db, sessions_root
from pymud.persistence.store import fetch_events_for_export, fetch_logger_logs_for_export
from pymud.providers.sessions import (
    _PersistenceQueryError,
    _parse_iso_ns,
    parse_event_filters,
    parse_logger_filters,
)

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp

logger = logging.getLogger(__name__)

# 日志导出失败（框架日志模块 202xx 预留码）
LOG_EXPORT_FAILED = 20206


def _safe_filename_part(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("._-") or "session"


def _clean_optional(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_log_datetime(text: Optional[str], field: str) -> Optional[datetime]:
    """解析 ISO8601 时间串为带时区 UTC datetime；空值返回 None。"""
    if text is None or not str(text).strip():
        return None
    raw = str(text).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise _PersistenceQueryError(f"{field} 必须是 ISO8601 时间串") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _serialize_log_row(row: LogEntry) -> dict[str, Any]:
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


class ExportProvider(RouterProvider):
    """四类数据源的统一导出端点。"""

    def __init__(self, app: PymudFastAPIApp, settings: Settings) -> None:
        # 先赋额外参数再 super().__init__()（基类构造末尾会调 register_endpoints）
        self.fastapi = app
        self.settings = settings
        super().__init__(prefix="/api/v1/pymud/export", tags=["export"])

    def register_endpoints(self) -> None:
        router = self.router

        @router.get("")
        async def export_data(
            response: Response,
            source: str = Query("", description="events / logger / logs / broadcast"),
            fmt: str = Query("json", alias="format"),
            session: Optional[str] = None,
            panel: Optional[str] = None,
            level: Optional[str] = None,
            logger_name: Optional[str] = Query(None, alias="logger"),
            run: Optional[str] = None,
            keyword: Optional[str] = None,
            request_id: Optional[str] = None,
            kind: Optional[str] = None,
            q: Optional[str] = None,
            q_mode: Optional[str] = None,
            since: Optional[str] = None,
            until: Optional[str] = None,
            since_seq: Optional[str] = None,
            until_seq: Optional[str] = None,
            db=Depends(get_db_session),
            _user: User = Depends(get_current_user),
        ):
            """按来源与筛选条件导出数据（文件下载）。"""
            src = (source or "").strip().lower()
            fmt_norm = (fmt or "json").strip().lower()

            def _invalid() -> Any:
                return fail_persistence_query()

            if src in ("events", "logger"):
                return await self._export_session(
                    src=src,
                    fmt=fmt_norm,
                    session=session,
                    logger_name=logger_name,
                    run=run,
                    since=since,
                    until=until,
                    q=q,
                    q_mode=q_mode,
                    kind=kind,
                    since_seq=since_seq,
                    until_seq=until_seq,
                )

            if src == "logs":
                if fmt_norm not in STRUCTURED_EXPORT_FORMATS:
                    return _invalid()
                try:
                    since_dt = _parse_log_datetime(since, "since")
                    until_dt = _parse_log_datetime(until, "until")
                except _PersistenceQueryError:
                    return _invalid()
                engine = get_log_engine()
                if engine is None:
                    response.status_code = 500
                    return fail(
                        LOG_EXPORT_FAILED, t(ErrorMessage.ERR_LOG_EXPORT_FAILED)
                    )
                try:
                    conditions = log_filter_conditions(
                        level=_clean_optional(level),
                        logger=_clean_optional(logger_name),
                        request_id=_clean_optional(request_id),
                        keyword=_clean_optional(keyword),
                        since=since_dt,
                        until=until_dt,
                    )
                    async with session_scope(engine) as log_session:
                        stmt = select(LogEntry)
                        if conditions:
                            stmt = stmt.where(*conditions)
                        stmt = stmt.order_by(
                            LogEntry.created_at.asc(), LogEntry.id.asc()
                        )
                        rows = (await log_session.scalars(stmt)).all()
                except Exception:  # noqa: BLE001 - 统一转业务错误，不泄露内部异常
                    logger.exception("服务端日志导出失败")
                    response.status_code = 500
                    return fail(
                        LOG_EXPORT_FAILED, t(ErrorMessage.ERR_LOG_EXPORT_FAILED)
                    )
                items = [_serialize_log_row(row) for row in rows]
                content, media_type, ext = render_logs_export(items, fmt_norm)
                return _attachment(content, media_type, f"server-logs.{ext}")

            if src == "broadcast":
                if fmt_norm not in STRUCTURED_EXPORT_FORMATS:
                    return _invalid()
                try:
                    since_ns = _parse_iso_ns(since, "since")
                    until_ns = _parse_iso_ns(until, "until")
                except _PersistenceQueryError:
                    return _invalid()
                try:
                    items = await fetch_broadcast_history_for_export(
                        db,
                        session_name=_clean_optional(session),
                        panel=_clean_optional(panel),
                        since_ns=since_ns,
                        until_ns=until_ns,
                        q=_clean_optional(q),
                    )
                except Exception:  # noqa: BLE001
                    logger.exception("广播历史导出失败")
                    response.status_code = 500
                    return fail(
                        ErrorCode.ERR_BROADCAST_OPERATION_FAILED,
                        t(ErrorMessage.ERR_BROADCAST_OPERATION_FAILED),
                    )
                content, media_type, ext = render_broadcast_export(items, fmt_norm)
                return _attachment(content, media_type, f"broadcast-history.{ext}")

            return _invalid()

    async def _export_session(
        self,
        *,
        src: str,
        fmt: str,
        session: Optional[str],
        logger_name: Optional[str],
        run: Optional[str],
        since: Optional[str],
        until: Optional[str],
        q: Optional[str],
        q_mode: Optional[str],
        kind: Optional[str],
        since_seq: Optional[str],
        until_seq: Optional[str],
    ) -> Any:
        if fmt not in EXPORT_FORMATS:
            return fail_persistence_query()
        name = _clean_optional(session)
        if not name:
            return fail_persistence_query()

        cfg = self.settings.persistence
        db_path = None
        if cfg.enabled:
            root = sessions_root(self.settings.fastapi.files_root_dir, cfg.dir)
            db_path = find_session_db(root, name)
        if db_path is None:
            if name not in self.fastapi.pymud.sessions:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                )
            return fail(
                ErrorCode.ERR_PERSISTENCE_DB_NOT_FOUND,
                t(ErrorMessage.ERR_PERSISTENCE_DB_NOT_FOUND, session=name),
            )

        try:
            if src == "logger":
                filters = parse_logger_filters(
                    logger=logger_name,
                    run=run,
                    since=since,
                    until=until,
                    q=q,
                    q_mode=q_mode,
                )
                fetch = fetch_logger_logs_for_export
                suffix = "logger-logs"
            else:
                filters = parse_event_filters(
                    since_seq=since_seq,
                    until_seq=until_seq,
                    since=since,
                    until=until,
                    kind=kind,
                    q=q,
                    q_mode=q_mode,
                )
                fetch = fetch_events_for_export
                suffix = "events"
        except _PersistenceQueryError:
            return fail_persistence_query()

        try:
            items = await asyncio.to_thread(fetch, db_path, **filters)
        except sqlite3.Error:
            return fail(
                ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
            )
        except Exception:  # noqa: BLE001
            logger.exception("会话数据导出失败（会话 %s，库 %s）", name, db_path)
            return fail(
                ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
            )
        content, media_type, ext = render_export(items, fmt)
        filename = f"{_safe_filename_part(name)}-{suffix}.{ext}"
        return _attachment(content, media_type, filename)


def fail_persistence_query():
    """统一导出参数非法（含 source/format/筛选条件）→ 23801。"""
    return fail(
        ErrorCode.ERR_PERSISTENCE_QUERY_INVALID,
        t(ErrorMessage.ERR_PERSISTENCE_QUERY_INVALID),
    )


def _attachment(content: str, media_type: str, filename: str) -> Response:
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
