"""日志落库：有界队列 + 异步批量写入。

设计要点：
  1. **同步有界队列**（``queue.Queue``）——线程安全，``put_nowait`` 满了直接抛
     ``Full``。因此 emit 路径零阻塞、也无需跨线程唤醒事件循环。
  2. **轮询批量刷盘**——drain 协程每隔 ``flush_interval`` 秒醒来取一批入库。
     1 秒的落库延迟对日志查询毫无影响，却省掉了整套跨线程调度代码。
  3. **写库失败绝不走日志链路**——否则「写库失败 → 记日志 → 再写库」会递归。
     失败信息直接写 stderr。
  4. shutdown 时取消 drain 任务后**再冲一次最后一批**，顺序在引擎 dispose 之前。
"""
from __future__ import annotations

import asyncio
import logging
import logging.handlers
import queue
import sys
import time
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app_framework.config.settings import Settings
from app_framework.logs.models import LogBase, LogEntry
from app_framework.middleware.request_id import get_request_id
from app_framework.persistence.engine import session_scope

# 队列满 / 写库失败时的直接输出通道（不经 logging，避免递归）
def _sink_error(msg: str) -> None:
    print(f"[log-sink] {msg}", file=sys.stderr, flush=True)


class _QueueLogHandler(logging.handlers.QueueHandler):
    """有界队列 handler。

    默认 ``QueueHandler.emit`` 在队列满时会走 ``handleError`` 往 stderr 刷
    traceback——日志风暴时反而刷爆 stderr。这里吞掉 ``queue.Full``，
    宁可丢日志也不阻塞业务线程。
    """

    def enqueue(self, record: logging.LogRecord) -> None:
        # 必须在 emit 这一刻取 request_id：入队发生在请求任务里，ContextVar 可读；
        # 而 flush 跑在后台 drain task 中，那里 ContextVar 恒为默认值，
        # 事后取值只会得到 None。
        record.app_request_id = get_request_id()
        try:
            super().enqueue(record)
        except queue.Full:
            pass


class LogStore:
    """日志落库的生命周期管理者。"""

    def __init__(
        self,
        settings: Settings,
        *,
        queue_size: int = 10000,
        flush_interval: float = 1.0,
        batch_size: int = 200,
        prune_interval: float = 60.0,
    ) -> None:
        self.settings = settings
        self.queue: queue.Queue = queue.Queue(maxsize=queue_size)
        self.flush_interval = flush_interval
        self.batch_size = batch_size
        self.prune_interval = prune_interval
        self.handler = _QueueLogHandler(self.queue)
        self._engine: AsyncEngine | None = None
        self._owns_engine = False
        self._task: asyncio.Task | None = None
        # -inf：保证启动后第一次 flush 就执行一次清理，不依赖系统 uptime
        self._last_prune = float("-inf")

    async def start(self, main_engine: AsyncEngine) -> AsyncEngine:
        """决定引擎归属、建表、启动 drain 协程。

        ``log_db_url`` 留空或与 ``db_url`` 相同时复用主引擎；否则另建引擎，
        且**只**建日志表（业务表留在主库里）。
        """
        url = (self.settings.log_db_url or "").strip()
        if not url or url == self.settings.db_url:
            self._engine = main_engine
            self._owns_engine = False
        else:
            self._engine = create_async_engine(url, echo=False, future=True)
            self._owns_engine = True

        # 只建日志表——不能用 init_db()，它写死了 Base.metadata，会把
        # users / refresh_tokens 一起建到日志库里
        async with self._engine.begin() as conn:
            await conn.run_sync(LogBase.metadata.create_all)

        set_log_engine(self._engine)
        self._task = asyncio.create_task(self._drain_loop())
        return self._engine

    async def stop(self) -> None:
        """停 drain 协程 → 冲最后一批 → 释放自有引擎。"""
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        try:
            await self.flush()
        except Exception as exc:  # noqa: BLE001 - 关闭期尽力而为，不向上抛
            _sink_error(f"关闭前 flush 失败: {exc!r}")
        if self._owns_engine and self._engine is not None:
            await self._engine.dispose()

    async def _drain_loop(self) -> None:
        while True:
            await asyncio.sleep(self.flush_interval)
            try:
                await self.flush()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                _sink_error(f"批量写入失败: {exc!r}")

    async def flush(self) -> int:
        """取一批日志批量入库，并按保留策略清理。返回本批写入条数。"""
        rows: list[LogEntry] = []
        while len(rows) < self.batch_size:
            try:
                record = self.queue.get_nowait()
            except queue.Empty:
                break
            rows.append(_to_row(record))

        if rows and self._engine is not None:
            async with session_scope(self._engine) as session:
                session.add_all(rows)
                await session.commit()

        await self._maybe_prune()
        return len(rows)

    async def _maybe_prune(self) -> None:
        """按 ``log_retention_days`` 定期删除超期日志（0 表示不清理）。"""
        days = self.settings.log_retention_days
        if days <= 0 or self._engine is None:
            return
        now = time.monotonic()
        if now - self._last_prune < self.prune_interval:
            return
        self._last_prune = now
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        async with session_scope(self._engine) as session:
            await session.execute(delete(LogEntry).where(LogEntry.created_at < cutoff))
            await session.commit()


def _to_row(record: logging.LogRecord) -> LogEntry:
    """把 LogRecord 转成待入库的 ORM 对象。"""
    return LogEntry(
        level=record.levelname,
        level_no=record.levelno,
        logger=record.name,
        message=record.getMessage(),
        request_id=getattr(record, "app_request_id", None),
        module=record.module,
        func_name=record.funcName,
        line_no=record.lineno,
        exc_text=getattr(record, "exc_text", None),
    )


# 模块级日志引擎（由 LogStore.start 设置）——照搬 persistence.engine 里
# _default_engine 的既有范式：FastAPI 依赖拿不到 lifespan 的局部变量
_log_engine: AsyncEngine | None = None


def set_log_engine(engine: AsyncEngine) -> None:
    """设置查询端点使用的日志引擎。"""
    global _log_engine
    _log_engine = engine


def get_log_engine() -> AsyncEngine | None:
    """返回当前日志引擎（未初始化时为 None）。"""
    return _log_engine


async def get_log_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖版日志会话。

    不能复用 ``get_db_session``——它只认主引擎，日志库独立时会查错库。
    """
    engine = _log_engine
    if engine is None:
        raise RuntimeError("日志引擎未初始化，无法查询日志")
    async with session_scope(engine) as session:
        yield session