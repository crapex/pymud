"""数据库维护端点：/api/v1/pymud/storage。

- ``GET  /api/v1/pymud/storage``          盘点受管数据库（体积 / 是否存在）
- ``POST /api/v1/pymud/storage/compact``  先 flush 异步写入器，再逐库 checkpoint + VACUUM
"""
from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from fastapi import Depends, Response

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.models import User
from app_framework.response import ApiResponse, fail, ok

from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.i18n import t
from pymud.models.settings import Settings
from pymud.persistence.storage import (
    collect_managed_databases,
    compact_managed_item,
    summarize_compact_results,
)

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp

logger = logging.getLogger(__name__)


class StorageProvider(RouterProvider):
    """受管数据库盘点与全库空间回收入口。"""

    def __init__(self, app: PymudFastAPIApp, settings: Settings) -> None:
        # 先赋额外参数再 super().__init__()（基类构造末尾会调 register_endpoints）
        self.fastapi = app
        self.settings = settings
        super().__init__(prefix="/api/v1/pymud/storage", tags=["storage"])

    def register_endpoints(self) -> None:
        router = self.router

        @router.get("", response_model=ApiResponse[dict[str, Any]])
        async def list_storage(user: User = Depends(get_current_user)) -> ApiResponse:
            """盘点受管 SQLite 库（app / 独立日志库 / 会话库）。"""
            items = collect_managed_databases(self.settings)
            summary = {
                "count": len(items),
                "size_bytes": sum(int(item.get("size_bytes") or 0) for item in items),
            }
            return ok({"items": items, "summary": summary})

        @router.post("/compact", response_model=ApiResponse[dict[str, Any]])
        async def compact_storage(
            response: Response,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """回收全部受管数据库的空间（逐库容错，失败项写入 error）。"""
            try:
                await self._flush_writers()
                items = collect_managed_databases(self.settings)
                results = [
                    await asyncio.to_thread(compact_managed_item, item)
                    for item in items
                ]
                return ok(
                    {
                        "items": results,
                        "summary": summarize_compact_results(results),
                    }
                )
            except Exception:  # noqa: BLE001 - 顶层兜底，不泄露内部异常
                logger.exception("全库空间回收失败")
                response.status_code = 500
                return fail(
                    ErrorCode.ERR_STORAGE_COMPACT_FAILED,
                    t(ErrorMessage.ERR_STORAGE_COMPACT_FAILED),
                )

    async def _flush_writers(self) -> None:
        """回收前先冲刷异步写入队列，减少并发写锁与 WAL 波动。"""
        broadcast_history = getattr(self.fastapi, "broadcast_history", None)
        if broadcast_history is not None and hasattr(broadcast_history, "flush"):
            try:
                await broadcast_history.flush()
            except Exception:  # noqa: BLE001 - flush 失败不阻断后续逐库容错
                logger.exception("flush 广播历史写入器失败")

        log_store = getattr(self.fastapi, "log_store", None)
        if log_store is not None and hasattr(log_store, "flush"):
            queue = getattr(log_store, "queue", None)
            # flush 单次只取一批（batch_size），循环有限轮直到队列清空
            for _ in range(50):
                try:
                    await log_store.flush()
                except Exception:  # noqa: BLE001
                    logger.exception("flush 日志写入器失败")
                    break
                if queue is None or getattr(queue, "empty", lambda: True)():
                    break

        pymud = getattr(self.fastapi, "pymud", None)
        sessions = getattr(pymud, "sessions", {}) or {}
        for session in list(sessions.values()):
            sink = getattr(session, "_persistence", None)
            if sink is None or not hasattr(sink, "flush"):
                continue
            try:
                await sink.flush()
            except Exception:  # noqa: BLE001
                logger.exception("flush 会话持久化写入器失败")
