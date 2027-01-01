"""APP_MESSAGE 广播历史：写入队列、查询与过期清理（app.db）。"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from pymud.models.broadcast import (
    BroadcastHistoryItem,
    BroadcastHistoryPage,
    BroadcastHistoryRecord,
    BroadcastMessage,
    decode_img,
)
from app_framework.persistence.engine import session_scope

logger = logging.getLogger(__name__)

#: 历史清理检查间隔（秒）
RETENTION_INTERVAL_SECONDS = 3600
#: 单批写库条数上限
_BATCH_SIZE = 200


class BroadcastHistorySink:
    """广播历史异步写入器：同步 record() 入队，后台批量写 app.db。"""

    def __init__(self, *, retention_days: int = 30, max_queue_size: int = 2000) -> None:
        self.retention_days = max(0, int(retention_days))
        self.max_queue_size = max(1, int(max_queue_size))
        self._queue: asyncio.Queue[BroadcastHistoryRecord] = asyncio.Queue(
            maxsize=self.max_queue_size
        )
        self.dropped = 0
        self._engine: AsyncEngine | None = None
        self._task: asyncio.Task | None = None
        self._retention_task: asyncio.Task | None = None
        self._closed = False

    def record(self, record: BroadcastHistoryRecord) -> bool:
        """同步入队（不阻塞）；队列满或已关闭时丢弃并返回 False。"""
        if self._closed:
            return False
        try:
            self._queue.put_nowait(record)
        except asyncio.QueueFull:
            self.dropped += 1
            return False
        self._ensure_task()
        return True

    def _ensure_task(self) -> None:
        if self._engine is None or self._task is not None and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._task = loop.create_task(self._drain_loop(), name="pymud-broadcast-history")

    async def start(self, engine: AsyncEngine) -> None:
        """绑定数据库引擎并启动后台写入/清理任务。"""
        self._engine = engine
        self._closed = False
        self._ensure_task()
        if self.retention_days > 0 and (
            self._retention_task is None or self._retention_task.done()
        ):
            loop = asyncio.get_running_loop()
            self._retention_task = loop.create_task(
                self._retention_loop(), name="pymud-broadcast-history-retention"
            )

    async def _drain_loop(self) -> None:
        while True:
            first = await self._queue.get()
            batch = [first]
            while len(batch) < _BATCH_SIZE:
                try:
                    batch.append(self._queue.get_nowait())
                except asyncio.QueueEmpty:
                    break
            try:
                await self._write_batch(batch)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 广播历史写失败不阻断广播
                logger.exception("写入广播历史失败（%s 条）", len(batch))
            finally:
                for _ in batch:
                    self._queue.task_done()

    async def _write_batch(self, batch: list[BroadcastHistoryRecord]) -> None:
        if self._engine is None:
            return
        async with session_scope(self._engine) as session:
            session.add_all(
                [
                    BroadcastMessage(
                        message_id=item.message_id,
                        created_at_ns=item.created_at_ns,
                        timestamp=item.timestamp,
                        session_name=item.session_name,
                        panel=item.panel,
                        text=item.text,
                        img_json=item.img_json,
                        payload_json=item.payload_json,
                    )
                    for item in batch
                ]
            )
            await session.commit()

    async def flush(self) -> None:
        """等待队列中已入队的记录全部处理完（未启动引擎时直接返回）。"""
        if self._engine is None:
            return
        await self._queue.join()

    async def purge_expired(self, *, now_ns: int | None = None) -> int:
        if self._engine is None:
            return 0
        return await purge_expired_broadcast_messages(
            self._engine, self.retention_days, now_ns=now_ns
        )

    async def _retention_loop(self) -> None:
        # 先等待一个周期再清理，避免启动瞬间与测试/刚写入的旧时间戳记录竞争；
        # 运行期每小时清理一次过期历史。
        while True:
            await asyncio.sleep(RETENTION_INTERVAL_SECONDS)
            try:
                await self.purge_expired()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("清理过期广播历史失败")

    async def close(self) -> None:
        """冲刷队列并停止后台任务。"""
        try:
            await self.flush()
        finally:
            self._closed = True
            for task in (self._task, self._retention_task):
                if task is not None and not task.done():
                    task.cancel()
            tasks = [t for t in (self._task, self._retention_task) if t is not None]
            self._task = None
            self._retention_task = None
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)


async def purge_expired_broadcast_messages(
    engine: AsyncEngine, retention_days: int, *, now_ns: int | None = None
) -> int:
    """删除超过保留天数的广播历史；retention_days <= 0 表示不清理。"""
    days = max(0, int(retention_days))
    if days <= 0:
        return 0
    now_ns = time.time_ns() if now_ns is None else int(now_ns)
    cutoff = now_ns - days * 86400 * 1_000_000_000
    async with session_scope(engine) as session:
        result = await session.execute(
            delete(BroadcastMessage).where(BroadcastMessage.created_at_ns < cutoff)
        )
        await session.commit()
        return int(result.rowcount or 0)


def _history_conditions(
    *,
    session_name: str | None = None,
    panel: str | None = None,
    since_ns: int | None = None,
    until_ns: int | None = None,
    q: str | None = None,
) -> list[Any]:
    """构造广播历史筛选条件（查询 / 删除 / 导出共用同一口径）。"""
    conditions: list[Any] = []
    if session_name:
        conditions.append(BroadcastMessage.session_name == session_name)
    if panel:
        conditions.append(BroadcastMessage.panel == panel)
    if since_ns is not None:
        conditions.append(BroadcastMessage.created_at_ns >= since_ns)
    if until_ns is not None:
        conditions.append(BroadcastMessage.created_at_ns <= until_ns)
    if q:
        conditions.append(BroadcastMessage.text.contains(q))
    return conditions


def _payload_dict(row: BroadcastMessage) -> dict[str, Any]:
    """尽量把 payload_json 解析成 dict；非法 JSON 返回空 dict。"""
    try:
        parsed = json.loads(row.payload_json) if row.payload_json else {}
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _row_image(row: BroadcastMessage) -> Any:
    """读取广播图片：img_json 为空时回退 payload.img（兼容旧记录）。"""
    img = decode_img(row.img_json)
    if img:
        return img
    return _payload_dict(row).get("img", "")


async def list_broadcast_facets(
    session: AsyncSession,
    *,
    panel: str | None = None,
    session_name: str | None = None,
) -> dict[str, list[str]]:
    """SELECT DISTINCT 广播历史中的会话名与面板名（供筛选下拉）。

    可选 ``panel`` / ``session_name`` 收窄另一维候选：例如历史弹窗固定面板时，
    只列该面板出现过的会话。
    """
    session_stmt = select(BroadcastMessage.session_name).where(
        BroadcastMessage.session_name != ""
    )
    if panel:
        session_stmt = session_stmt.where(BroadcastMessage.panel == panel)
    session_rows = (await session.scalars(session_stmt.distinct())).all()

    panel_stmt = select(BroadcastMessage.panel).where(BroadcastMessage.panel != "")
    if session_name:
        panel_stmt = panel_stmt.where(BroadcastMessage.session_name == session_name)
    panel_rows = (await session.scalars(panel_stmt.distinct())).all()
    return {
        "sessions": sorted({str(x) for x in session_rows if x}),
        "panels": sorted({str(x) for x in panel_rows if x}),
    }


def has_broadcast_filters(
    *,
    session_name: str | None = None,
    panel: str | None = None,
    since_ns: int | None = None,
    until_ns: int | None = None,
    q: str | None = None,
) -> bool:
    """是否至少给出一个筛选条件（删除端点防误删全表）。"""
    return bool(_history_conditions(
        session_name=session_name,
        panel=panel,
        since_ns=since_ns,
        until_ns=until_ns,
        q=q,
    ))


async def query_broadcast_history(
    session: AsyncSession,
    *,
    session_name: str | None = None,
    panel: str | None = None,
    since_ns: int | None = None,
    until_ns: int | None = None,
    q: str | None = None,
    before_id: int | None = None,
    limit: int = 100,
) -> BroadcastHistoryPage:
    """按 id 倒序查询广播历史（游标分页），并返回同筛选条件下的总条数。"""
    bounded = max(1, min(int(limit), 200))
    conditions = _history_conditions(
        session_name=session_name,
        panel=panel,
        since_ns=since_ns,
        until_ns=until_ns,
        q=q,
    )

    count_stmt = select(func.count()).select_from(BroadcastMessage)
    if conditions:
        count_stmt = count_stmt.where(*conditions)
    total = int((await session.scalar(count_stmt)) or 0)

    stmt = select(BroadcastMessage)
    if conditions:
        stmt = stmt.where(*conditions)
    if before_id is not None:
        stmt = stmt.where(BroadcastMessage.id < before_id)
    stmt = stmt.order_by(BroadcastMessage.id.desc()).limit(bounded + 1)

    rows = list((await session.scalars(stmt)).all())
    has_more = len(rows) > bounded
    rows = rows[:bounded]
    items = [
        BroadcastHistoryItem(
            id=row.id,
            message_id=row.message_id,
            timestamp=row.timestamp,
            session=row.session_name,
            panel=row.panel,
            text=row.text,
            img=_row_image(row),
        )
        for row in rows
    ]
    return BroadcastHistoryPage(
        items=items,
        total=total,
        has_more=has_more,
        next_before_id=items[-1].id if has_more and items else None,
    )


async def delete_broadcast_history(
    session: AsyncSession,
    *,
    session_name: str | None = None,
    panel: str | None = None,
    since_ns: int | None = None,
    until_ns: int | None = None,
    q: str | None = None,
) -> int:
    """按筛选条件删除广播历史，返回受影响行数（调用方须先保证有条件）。"""
    conditions = _history_conditions(
        session_name=session_name,
        panel=panel,
        since_ns=since_ns,
        until_ns=until_ns,
        q=q,
    )
    if not conditions:
        return 0
    result = await session.execute(delete(BroadcastMessage).where(*conditions))
    await session.commit()
    return int(result.rowcount or 0)


async def clear_broadcast_history(session: AsyncSession) -> int:
    """清空全部广播历史，返回受影响行数。"""
    result = await session.execute(delete(BroadcastMessage))
    await session.commit()
    return int(result.rowcount or 0)


async def fetch_broadcast_history_for_export(
    session: AsyncSession,
    *,
    session_name: str | None = None,
    panel: str | None = None,
    since_ns: int | None = None,
    until_ns: int | None = None,
    q: str | None = None,
) -> list[dict[str, Any]]:
    """按筛选条件读取全部广播历史（按 id 升序），供统一导出使用。"""
    conditions = _history_conditions(
        session_name=session_name,
        panel=panel,
        since_ns=since_ns,
        until_ns=until_ns,
        q=q,
    )
    stmt = select(BroadcastMessage)
    if conditions:
        stmt = stmt.where(*conditions)
    rows = (await session.scalars(stmt.order_by(BroadcastMessage.id.asc()))).all()
    out: list[dict[str, Any]] = []
    for row in rows:
        try:
            payload = json.loads(row.payload_json) if row.payload_json else {}
        except (TypeError, ValueError):
            payload = row.payload_json
        out.append(
            {
                "id": row.id,
                "message_id": row.message_id,
                "created_at_ns": row.created_at_ns,
                "timestamp": row.timestamp,
                "session": row.session_name,
                "panel": row.panel,
                "text": row.text,
                "img": _row_image(row),
                "payload": payload,
            }
        )
    return out
