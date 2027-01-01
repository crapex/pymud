"""会话管理 REST 端点。

挂在 ``/api/v1/session`` 下的会话详情路由统一归于本文件：
- 已实现：会话参数 / 连接状态 / 历史 / 补全
- 501 骨架：事件回查 / 脚本清单 / 脚本重载（TODO v0.2 议题）

全部端点受 ``Depends(get_current_user)`` 守卫（未登录 401）。
"""
from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
from datetime import datetime, timezone
from itertools import islice
from typing import TYPE_CHECKING, Annotated, Any, Dict, Optional

from fastapi import Body, Depends, Query, Response

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.models import User
from app_framework.response import ApiResponse, fail, ok

from pymud.core.completion import (
    merge_history_items,
    normalize_predictor_output,
    resolve_completion_policy,
)
from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.i18n import t
from pymud.models.completion import CompletionResponse, CompletionResult
from pymud.models.persistence import EventsResponse, LoggerLogIndexItem, LoggerLogsResponse
from pymud.models.sessions import SessionParamsResponse, TriggerTestRequest
from pymud.models.settings import Settings
from pymud.persistence.export import EXPORT_FORMATS, render_export
from pymud.persistence.paths import find_session_db, sessions_root
from pymud.persistence.store import (
    clear_events,
    clear_logger_logs,
    compact_session_db,
    delete_events,
    delete_logger_logs,
    fetch_events_for_export,
    fetch_logger_logs_for_export,
    list_logger_logs_index,
    query_events,
    query_logger_logs,
)

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp


#: 会话事件回查允许的 payload.kind 全集（与 ``models/trace.py`` 的 TracePayload 对齐）
_PERSISTENCE_KINDS = {
    "server_text",
    "server_gmcp",
    "server_msdp",
    "server_mssp",
    "client_input",
    "info",
    "telnet_command",
    "watcher_fired",
    "connection_opened",
    "connection_closed",
}

#: 回查分页上限（超过按上限截断）
_MAX_EVENTS_LIMIT = 5000


class _PersistenceQueryError(ValueError):
    """查询参数解析失败（映射为 23801）。"""


def _parse_int(text: Optional[str], field: str) -> Optional[int]:
    if text is None or text == "":
        return None
    try:
        return int(text)
    except (TypeError, ValueError) as exc:
        raise _PersistenceQueryError(f"{field} 必须是整数") from exc


def _parse_iso_ns(text: Optional[str], field: str) -> Optional[int]:
    if text is None or text == "":
        return None
    raw = text.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise _PersistenceQueryError(f"{field} 必须是 ISO8601 时间串") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1_000_000_000)


def _parse_kinds(text: Optional[str]) -> Optional[list[str]]:
    if text is None or text.strip() == "":
        return None
    kinds = [part.strip() for part in text.split(",")]
    if any(not k for k in kinds) or any(k not in _PERSISTENCE_KINDS for k in kinds):
        raise _PersistenceQueryError("kind 不在允许范围内")
    return kinds


def _parse_query(text: Optional[str]) -> Optional[str]:
    """搜索词：空串视为未传（空串匹配全部等于没筛选）。"""
    if text is None or text == "":
        return None
    return text


def _parse_query_mode(text: Optional[str]) -> str:
    if text is None or text == "":
        return "raw"
    if text not in ("raw", "text"):
        raise _PersistenceQueryError("q_mode 必须是 raw 或 text")
    return text


def parse_event_filters(
    *,
    since_seq: Optional[str],
    until_seq: Optional[str],
    since: Optional[str],
    until: Optional[str],
    kind: Optional[str],
    q: Optional[str],
    q_mode: Optional[str],
) -> dict[str, Any]:
    """解析并校验事件查询的公共筛选参数；非法抛 ``_PersistenceQueryError``。"""
    return {
        "since_seq": _parse_int(since_seq, "since_seq"),
        "until_seq": _parse_int(until_seq, "until_seq"),
        "since_ns": _parse_iso_ns(since, "since"),
        "until_ns": _parse_iso_ns(until, "until"),
        "kinds": _parse_kinds(kind),
        "query": _parse_query(q),
        "query_mode": _parse_query_mode(q_mode),
    }


def parse_logger_filters(
    *,
    logger: Optional[str],
    run: Optional[str],
    since: Optional[str],
    until: Optional[str],
    q: Optional[str],
    q_mode: Optional[str],
) -> dict[str, Any]:
    """解析并校验 Logger 日志查询的筛选参数；非法抛 ``_PersistenceQueryError``。"""
    _parse_query_mode(q_mode)
    return {
        "logger": logger or None,
        "run": run if run not in (None, "") else None,
        "since_ns": _parse_iso_ns(since, "since"),
        "until_ns": _parse_iso_ns(until, "until"),
        "query": _parse_query(q),
    }


class SessionProvider(RouterProvider):
    """会话详情 REST 端点（挂载在 /api/v1/session）。"""

    def __init__(self, app: PymudFastAPIApp, settings: Settings) -> None:
        # 必须先赋额外参数再 super().__init__()：基类 __init__ 末尾会调
        # register_endpoints()，端点体里会读 self.fastapi / self.settings
        self.fastapi = app
        self.settings = settings
        self.pymud = app.pymud
        # 元数据走 super 注入
        super().__init__(prefix="/api/v1/session", tags=["session"])

    def register_endpoints(self) -> None:
        """把会话管理端点注册到 ``self.router``。"""
        router = self.router

        @router.get("/{name}/params", response_model=ApiResponse[SessionParamsResponse])
        async def get_session_params(name: str, user: User = Depends(get_current_user)) -> ApiResponse:
            """读取会话连接参数，不暴露登录凭据。"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            ctx = session.context
            return ok(SessionParamsResponse(
                name=ctx.name or name,
                host=ctx.server.host,
                port=ctx.server.port,
                encoding=ctx.server.encoding,
                encoding_errors=ctx.server.encoding_errors,
                scripts=list(ctx.scripts),
                terminal=ctx.terminal,
                client=ctx.client,
                address=ctx.address,
            ))

        @router.get("/{name}/connected", response_model=ApiResponse[bool])
        async def is_session_connected(name: str, user: User = Depends(get_current_user)) -> ApiResponse:
            """读取会话当前的连接状态（true=已连上服务器）。"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            return ok(session.connected)

        @router.delete("/{name}", response_model=ApiResponse[Dict[str, Any]])
        async def delete_session(name: str, user: User = Depends(get_current_user)) -> ApiResponse:
            """关闭并销毁会话。

            与 WS 的 ``#close``（``mud.session.close.request`` → ``confirm``）走同一条收尾路径
            （断开连接、插件销毁回调、关闭日志 / 持久化、从注册表移除并广播 ``mud.sessions.changed``）；
            REST 调用是显式操作，不再弹确认框。
            """
            closed = await self.pymud.close_session_now(name)
            if not closed:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )
            return ok({"name": name})

        @router.get("/{name}/history", response_model=ApiResponse[Dict[str, Any]])
        async def get_session_history(
            name: str,
            limit: Optional[int] = None,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """读取命令行历史：新→旧，缺省条数由客户端配置决定。"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            count = session.context.client.history_popup_records if limit is None else limit
            # commandHistory 是定容 FIFO（RingBuffer）：reversed() 为新→旧。
            # 用 islice 只取前 count 条，避免把整份历史物化成 list。
            items = list(islice(reversed(session.commandHistory), count)) if count > 0 else []
            return ok({"items": items})

        @router.post("/{name}/history/remove", response_model=ApiResponse[Dict[str, Any]])
        async def remove_session_history_item(
            name: str,
            payload: Dict[str, Any] = Body(...),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """按条目文本从命令历史移除，匹配到的全部移除（历史可能有重复）。

            只动本端点：/history 与 /complete 的路径、方法、返回结构保持不变。
            """
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                )

            text = str(payload.get("text") or "")
            # commandHistory 是 RingBuffer（定容 FIFO），没有 __setitem__ ——
            # 用 clear + extend 原地重建（对 list 假身同样成立）。
            history = session.commandHistory
            before = len(history)
            kept = [cmd for cmd in history if cmd != text]
            history.clear()
            history.extend(kept)
            return ok({"removed": before - len(history)})

        @router.get(
            "/{name}/complete",
            response_model=ApiResponse[CompletionResponse],
            response_model_exclude_none=True,
        )
        async def complete_session_command(
            name: str,
            prefix: str = "",
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """命令补全：预测函数优先，历史前缀匹配在后，按 text 去重。

            行为策略（auto_show / digit_select）由预测函数的 ``CompletionResult``
            决定，缺省回落到 ``Settings.client.frontend.completion``：
            优先级链 = 预测函数显式值 > Settings > 兜底。
            """
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            defaults = self.settings.client.frontend.completion

            if not prefix:
                # 空输入没有可补的东西，预测函数不调用；但策略照常下发。
                return ok(
                    CompletionResponse(
                        items=[],
                        auto_show=defaults.auto_show,
                        digit_select=defaults.digit_select,
                    )
                )

            predictor = session._exhandlers.get("completion", None)
            result = CompletionResult()
            if predictor is not None:
                try:
                    # 预测函数是同步的，放线程池执行，避免阻塞事件循环。
                    raw = await asyncio.to_thread(predictor, prefix)
                except Exception:
                    logging.getLogger(__name__).exception(
                        "会话 %s 的补全预测函数执行失败", name
                    )
                else:
                    result = normalize_predictor_output(raw)

            policy = resolve_completion_policy(result, defaults)

            items = list(result.items)
            if policy.include_history:
                items = merge_history_items(items, session.commandHistory, prefix)

            return ok(
                CompletionResponse(
                    items=items,
                    auto_show=policy.auto_show,
                    digit_select=policy.digit_select,
                )
            )

        def _resolve_events_db(name: str):
            """按会话名解析会话库路径；返回 ``(db_path, session_known)``。"""
            cfg = self.settings.persistence
            db_path = None
            if cfg.enabled:
                root = sessions_root(self.settings.fastapi.files_root_dir, cfg.dir)
                db_path = find_session_db(root, name)
            return db_path, name in self.pymud.sessions

        def _parse_event_filters(
            *,
            since_seq: str | None,
            until_seq: str | None,
            since: str | None,
            until: str | None,
            kind: str | None,
            q: str | None,
            q_mode: str | None,
        ) -> dict[str, Any]:
            return parse_event_filters(
                since_seq=since_seq,
                until_seq=until_seq,
                since=since,
                until=until,
                kind=kind,
                q=q,
                q_mode=q_mode,
            )

        @router.get("/{name}/events", response_model=ApiResponse[EventsResponse])
        async def list_session_events(
            name: str,
            since_seq: str | None = None,
            until_seq: str | None = None,
            since: str | None = None,
            until: str | None = None,
            kind: str | None = None,
            q: str | None = None,
            q_mode: str | None = None,
            limit: int = 500,
            offset: int = 0,
            order: str = "asc",
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """按序号 / 时间窗 / kind / 全文检索回查该会话的持久化事件日志（分页）。"""
            db_path, session_known = _resolve_events_db(name)

            if db_path is None:
                if not session_known:
                    return fail(
                        ErrorCode.ERR_SESSION_NOT_FOUND,
                        t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                    )
                return ok(
                    EventsResponse(
                        persistence=False,
                        items=[],
                        total=0,
                        limit=limit,
                        offset=offset,
                        has_more=False,
                    )
                )

            # 参数校验（非法一律 23801）
            try:
                filters = _parse_event_filters(
                    since_seq=since_seq,
                    until_seq=until_seq,
                    since=since,
                    until=until,
                    kind=kind,
                    q=q,
                    q_mode=q_mode,
                )
                if limit < 1 or offset < 0:
                    raise _PersistenceQueryError("limit / offset 非法")
                if order not in ("asc", "desc"):
                    raise _PersistenceQueryError("order 非法")
            except _PersistenceQueryError:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_QUERY_INVALID,
                    t(ErrorMessage.ERR_PERSISTENCE_QUERY_INVALID),
                )

            effective_limit = min(limit, _MAX_EVENTS_LIMIT)
            try:
                items, total = await asyncio.to_thread(
                    query_events,
                    db_path,
                    **filters,
                    limit=effective_limit,
                    offset=offset,
                    order=order,
                )
            except sqlite3.Error:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
                )
            except Exception:  # noqa: BLE001 - 兜底不泄露内部异常
                logging.getLogger(__name__).exception(
                    "会话事件回查失败（会话 %s，库 %s）", name, db_path
                )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                    t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                )

            return ok(
                EventsResponse(
                    persistence=True,
                    items=items,
                    total=total,
                    limit=effective_limit,
                    offset=offset,
                    has_more=(offset + len(items) < total),
                )
            )

        def _has_event_filters(filters: dict[str, Any]) -> bool:
            """删除端点要求至少一个筛选条件，否则等于误删整库。"""
            return (
                filters.get("since_seq") is not None
                or filters.get("until_seq") is not None
                or filters.get("since_ns") is not None
                or filters.get("until_ns") is not None
                or bool(filters.get("kinds"))
                or bool(filters.get("query"))
            )

        @router.delete("/{name}/events", response_model=ApiResponse[Dict[str, Any]])
        async def delete_session_events(
            name: str,
            since_seq: str | None = None,
            until_seq: str | None = None,
            since: str | None = None,
            until: str | None = None,
            kind: str | None = None,
            q: str | None = None,
            q_mode: str | None = None,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """按筛选条件删除该会话的持久化事件；要求至少一个筛选条件。"""
            db_path, session_known = _resolve_events_db(name)
            if db_path is None:
                if not session_known:
                    return fail(
                        ErrorCode.ERR_SESSION_NOT_FOUND,
                        t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                    )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_NOT_FOUND,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_NOT_FOUND, session=name),
                )
            try:
                filters = _parse_event_filters(
                    since_seq=since_seq,
                    until_seq=until_seq,
                    since=since,
                    until=until,
                    kind=kind,
                    q=q,
                    q_mode=q_mode,
                )
                if not _has_event_filters(filters):
                    raise _PersistenceQueryError("删除必须至少给出一个筛选条件")
            except _PersistenceQueryError:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_QUERY_INVALID,
                    t(ErrorMessage.ERR_PERSISTENCE_QUERY_INVALID),
                )
            try:
                deleted = await asyncio.to_thread(delete_events, db_path, **filters)
            except sqlite3.Error:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
                )
            except Exception:  # noqa: BLE001 - 兜底不泄露内部异常
                logging.getLogger(__name__).exception(
                    "会话事件删除失败（会话 %s，库 %s）", name, db_path
                )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                    t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                )
            return ok({"deleted": deleted})

        @router.delete("/{name}/events/all", response_model=ApiResponse[Dict[str, Any]])
        async def clear_session_events(
            name: str,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """清空该会话的持久化事件（traces 表全部行）。"""
            db_path, session_known = _resolve_events_db(name)
            if db_path is None:
                if not session_known:
                    return fail(
                        ErrorCode.ERR_SESSION_NOT_FOUND,
                        t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                    )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_NOT_FOUND,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_NOT_FOUND, session=name),
                )
            try:
                deleted = await asyncio.to_thread(clear_events, db_path)
            except sqlite3.Error:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
                )
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception(
                    "会话事件清空失败（会话 %s，库 %s）", name, db_path
                )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                    t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                )
            return ok({"deleted": deleted})

        @router.post("/{name}/events/compact", response_model=ApiResponse[Dict[str, Any]])
        async def compact_session_events(
            name: str,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """回收该会话库的磁盘空间（checkpoint + VACUUM）。"""
            db_path, session_known = _resolve_events_db(name)
            if db_path is None:
                if not session_known:
                    return fail(
                        ErrorCode.ERR_SESSION_NOT_FOUND,
                        t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                    )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_NOT_FOUND,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_NOT_FOUND, session=name),
                )
            try:
                result = await asyncio.to_thread(compact_session_db, db_path)
            except sqlite3.Error:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
                )
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception(
                    "会话库空间回收失败（会话 %s，库 %s）", name, db_path
                )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                    t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                )
            return ok(result)

        @router.get("/{name}/events/export")
        async def export_session_events(
            name: str,
            format: str = "json",
            since_seq: str | None = None,
            until_seq: str | None = None,
            since: str | None = None,
            until: str | None = None,
            kind: str | None = None,
            q: str | None = None,
            q_mode: str | None = None,
            user: User = Depends(get_current_user),
        ) -> Response:
            """按当前筛选条件全量导出事件（ansi / txt / json）；错误走 JSON 信封。"""
            if format not in EXPORT_FORMATS:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_QUERY_INVALID,
                    t(ErrorMessage.ERR_PERSISTENCE_QUERY_INVALID),
                )
            db_path, session_known = _resolve_events_db(name)
            if db_path is None:
                if not session_known:
                    return fail(
                        ErrorCode.ERR_SESSION_NOT_FOUND,
                        t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                    )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_NOT_FOUND,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_NOT_FOUND, session=name),
                )
            try:
                filters = _parse_event_filters(
                    since_seq=since_seq,
                    until_seq=until_seq,
                    since=since,
                    until=until,
                    kind=kind,
                    q=q,
                    q_mode=q_mode,
                )
            except _PersistenceQueryError:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_QUERY_INVALID,
                    t(ErrorMessage.ERR_PERSISTENCE_QUERY_INVALID),
                )
            try:
                items = await asyncio.to_thread(
                    fetch_events_for_export, db_path, **filters
                )
            except sqlite3.Error:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
                )
            except Exception:  # noqa: BLE001 - 兜底不泄露内部异常
                logging.getLogger(__name__).exception(
                    "会话事件导出失败（会话 %s，库 %s）", name, db_path
                )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                    t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                )
            content, media_type, ext = render_export(items, format)
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._-") or "session"
            filename = f"{safe}-events.{ext}"
            return Response(
                content=content,
                media_type=media_type,
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"'
                },
            )

        def _parse_logger_filters(
            *,
            logger: str | None,
            run: str | None,
            since: str | None,
            until: str | None,
            q: str | None,
            q_mode: str | None,
        ) -> dict[str, Any]:
            return parse_logger_filters(
                logger=logger,
                run=run,
                since=since,
                until=until,
                q=q,
                q_mode=q_mode,
            )

        @router.get(
            "/{name}/logger_logs",
            response_model=ApiResponse[LoggerLogsResponse],
        )
        async def list_session_logger_logs(
            name: str,
            logger: str | None = None,
            run: str | None = None,
            since: str | None = None,
            until: str | None = None,
            q: str | None = None,
            q_mode: str | None = None,
            limit: int = 500,
            offset: int = 0,
            order: str = "asc",
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """按 logger / 批次 / 时间 / 关键字回查本会话的命名 Logger 日志。"""
            db_path, session_known = _resolve_events_db(name)
            if db_path is None:
                if not session_known:
                    return fail(
                        ErrorCode.ERR_SESSION_NOT_FOUND,
                        t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                    )
                return ok(
                    LoggerLogsResponse(
                        persistence=False,
                        items=[],
                        total=0,
                        limit=limit,
                        offset=offset,
                        has_more=False,
                    )
                )
            try:
                filters = _parse_logger_filters(
                    logger=logger,
                    run=run,
                    since=since,
                    until=until,
                    q=q,
                    q_mode=q_mode,
                )
                if limit < 1 or offset < 0 or order not in ("asc", "desc"):
                    raise _PersistenceQueryError("limit / offset / order 非法")
            except _PersistenceQueryError:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_QUERY_INVALID,
                    t(ErrorMessage.ERR_PERSISTENCE_QUERY_INVALID),
                )
            effective_limit = min(limit, _MAX_EVENTS_LIMIT)
            try:
                items, total = await asyncio.to_thread(
                    query_logger_logs,
                    db_path,
                    **filters,
                    limit=effective_limit,
                    offset=offset,
                    order=order,
                )
            except sqlite3.Error:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
                )
            except Exception:  # noqa: BLE001 - 兜底不泄露内部异常
                logging.getLogger(__name__).exception(
                    "Logger 日志回查失败（会话 %s，库 %s）", name, db_path
                )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                    t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                )
            return ok(
                LoggerLogsResponse(
                    persistence=True,
                    items=items,
                    total=total,
                    limit=effective_limit,
                    offset=offset,
                    has_more=(offset + len(items) < total),
                )
            )

        @router.get(
            "/{name}/logger_logs/index",
            response_model=ApiResponse[list[LoggerLogIndexItem]],
        )
        async def list_session_logger_log_index(
            name: str,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """列出本会话库中已有的 Logger / 批次概况（回放页下拉用）。"""
            db_path, session_known = _resolve_events_db(name)
            if db_path is None:
                if not session_known:
                    return fail(
                        ErrorCode.ERR_SESSION_NOT_FOUND,
                        t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                    )
                return ok([])
            try:
                items = await asyncio.to_thread(list_logger_logs_index, db_path)
            except sqlite3.Error:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
                )
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception(
                    "Logger 日志索引读取失败（会话 %s，库 %s）", name, db_path
                )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                    t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                )
            return ok([LoggerLogIndexItem.model_validate(item) for item in items])

        def _has_logger_filters(filters: dict[str, Any]) -> bool:
            return any(
                (
                    filters.get("logger"),
                    filters.get("run"),
                    filters.get("since_ns") is not None,
                    filters.get("until_ns") is not None,
                    filters.get("query"),
                )
            )

        @router.delete(
            "/{name}/logger_logs",
            response_model=ApiResponse[Dict[str, Any]],
        )
        async def delete_session_logger_logs(
            name: str,
            logger: str | None = None,
            run: str | None = None,
            since: str | None = None,
            until: str | None = None,
            q: str | None = None,
            q_mode: str | None = None,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """按筛选条件删除本会话 Logger 日志；要求至少一个筛选条件。"""
            db_path, session_known = _resolve_events_db(name)
            if db_path is None:
                if not session_known:
                    return fail(
                        ErrorCode.ERR_SESSION_NOT_FOUND,
                        t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                    )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_NOT_FOUND,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_NOT_FOUND, session=name),
                )
            try:
                filters = _parse_logger_filters(
                    logger=logger, run=run, since=since, until=until, q=q, q_mode=q_mode
                )
                if not _has_logger_filters(filters):
                    raise _PersistenceQueryError("删除必须至少给出一个筛选条件")
            except _PersistenceQueryError:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_QUERY_INVALID,
                    t(ErrorMessage.ERR_PERSISTENCE_QUERY_INVALID),
                )
            try:
                deleted = await asyncio.to_thread(
                    delete_logger_logs, db_path, **filters
                )
            except sqlite3.Error:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
                )
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception(
                    "Logger 日志删除失败（会话 %s，库 %s）", name, db_path
                )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                    t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                )
            return ok({"deleted": deleted})

        @router.delete(
            "/{name}/logger_logs/all",
            response_model=ApiResponse[Dict[str, Any]],
        )
        async def clear_session_logger_logs(
            name: str,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """清空本会话 logger_logs 表（不影响 traces）。"""
            db_path, session_known = _resolve_events_db(name)
            if db_path is None:
                if not session_known:
                    return fail(
                        ErrorCode.ERR_SESSION_NOT_FOUND,
                        t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                    )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_NOT_FOUND,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_NOT_FOUND, session=name),
                )
            try:
                deleted = await asyncio.to_thread(clear_logger_logs, db_path)
            except sqlite3.Error:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
                )
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception(
                    "Logger 日志清空失败（会话 %s，库 %s）", name, db_path
                )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                    t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                )
            return ok({"deleted": deleted})

        @router.get("/{name}/logger_logs/export")
        async def export_session_logger_logs(
            name: str,
            format: str = "json",
            logger: str | None = None,
            run: str | None = None,
            since: str | None = None,
            until: str | None = None,
            q: str | None = None,
            q_mode: str | None = None,
            user: User = Depends(get_current_user),
        ) -> Response:
            """按筛选条件导出本会话 Logger 日志（ansi / txt / json）。"""
            if format not in EXPORT_FORMATS:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_QUERY_INVALID,
                    t(ErrorMessage.ERR_PERSISTENCE_QUERY_INVALID),
                )
            db_path, session_known = _resolve_events_db(name)
            if db_path is None:
                if not session_known:
                    return fail(
                        ErrorCode.ERR_SESSION_NOT_FOUND,
                        t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                    )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_NOT_FOUND,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_NOT_FOUND, session=name),
                )
            try:
                filters = _parse_logger_filters(
                    logger=logger, run=run, since=since, until=until, q=q, q_mode=q_mode
                )
            except _PersistenceQueryError:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_QUERY_INVALID,
                    t(ErrorMessage.ERR_PERSISTENCE_QUERY_INVALID),
                )
            try:
                items = await asyncio.to_thread(
                    fetch_logger_logs_for_export, db_path, **filters
                )
            except sqlite3.Error:
                return fail(
                    ErrorCode.ERR_PERSISTENCE_DB_UNREADABLE,
                    t(ErrorMessage.ERR_PERSISTENCE_DB_UNREADABLE),
                )
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception(
                    "Logger 日志导出失败（会话 %s，库 %s）", name, db_path
                )
                return fail(
                    ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                    t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                )
            content, media_type, ext = render_export(items, format)
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._-") or "session"
            filename = f"{safe}-logger-logs.{ext}"
            return Response(
                content=content,
                media_type=media_type,
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"'
                },
            )

        @router.get("/{name}/scripts", response_model = ApiResponse[list[str]])
        async def list_session_scripts(
            name: str, user: User = Depends(get_current_user)
        ) -> None:
            """列出该会话已加载的脚本/插件清单（§8.4 展示基线）。"""
            
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            return ok(list(session._modules.keys()))
            

        @router.post("/{name}/scripts/{script_name}/reload")
        async def reload_session_script(
            name: str, script_name: str, user: User = Depends(get_current_user)
        ) -> None:
            """热重载：重新加载模块，相当于原来的#reload xxx操作"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            session.reload_module(script_name)
            return ok({"module": script_name})

        @router.post("/{name}/scripts/{script_name}/unload")
        async def unload_session_script(
            name: str, script_name: str, user: User = Depends(get_current_user)
        ) -> None:
            """卸载模块，相当于#unload xxx"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            session.unload_module(script_name)
            return ok({"module": script_name})

        @router.post("/{name}/trigger_test", response_model=ApiResponse[None])
        async def trigger_test_session(
            name: str,
            req: TriggerTestRequest,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """测试触发器命中情况，结果通过 WebSocket session_view 推送。"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                )

            if req.mode not in {"show", "test", "echo"}:
                return fail(
                    ErrorCode.ERR_TRIGGER_TEST_MODE_INVALID,
                    t(ErrorMessage.ERR_TRIGGER_TEST_MODE_INVALID, mode=req.mode),
                )

            # 按 \n 拆行后交给 trigger_test —— 与 handle_test 的调用方式一致
            # （trigger_test 收的是 List[str]，收到 str 会退化成逐字符遍历）。
            lines = req.text.split("\n")
            payload = session.trigger_test(req.mode, lines)
            session.publishSessionView(payload)
            return ok()

        @router.get("/{name}/triggers")
        async def get_session_trigger(
            name: str,
            user: User = Depends(get_current_user),
            ids: Annotated[Optional[list[str]], Query(alias = "id")] = None,
        ) -> ApiResponse:
            """获取会话的指定触发器

            返回 ``{触发器id: {group, patterns}}`` —— 字段名与 server_text 载荷里的
            ``triggered`` 元素对齐，前端一套字段渲染快照与查询结果两处。
            """
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            triggers: dict[str, dict] = {}
            for trigger_id in (ids or []):
                trigger = session._triggers.get(trigger_id)
                if trigger is None:
                    return fail(
                        ErrorCode.ERR_TRIGGER_NOT_FOUND,
                        t(ErrorMessage.ERR_TRIGGER_NOT_FOUND, trigger = trigger_id),
                    )
                triggers[trigger_id] = {
                    "group": str(getattr(trigger, "group", "")),
                    "patterns": str(getattr(trigger, "patterns", "")),
                }

            return ok(triggers)
