"""refresh token 定期清理（持久化层）。

背景：refresh 流程每次都**插入**一条新 token 行，旧行只标记 ``revoked``
从不物理删除——长期运行后 refresh_tokens 表会持续膨胀（生产曾达数百万行）。

清理策略：只删除「已撤销或已过期」**且**「早于保留期」的行——
正在使用的令牌（未撤销、未过期）绝不会被误删。

本模块只提供**清理动作**（SQL + 执行函数）；调度（周期触发、任务生命周期）
由 core/app.py 的 lifespan 负责，与 WS 心跳同一模式。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app_framework.persistence.models import RefreshToken


async def cleanup_expired_refresh_tokens(
    session: AsyncSession, *, retention_days: int
) -> int:
    """删除「已撤销或已过期」且「早于保留期」的 refresh token 行。

    参数:
        session:        异步会话。
        retention_days: 保留天数；``<= 0`` 表示关闭清理（不删任何行）。
    返回:
        int: 删除的行数。
    """
    if retention_days <= 0:
        return 0

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = now - timedelta(days=retention_days)
    # 删除条件 = （已撤销 或 已过期）且 created_at < cutoff：
    #   - 「已过期」用 expires_at < now（令牌本身已失效）；
    #   - 「早于保留期」用 created_at < cutoff（这行有多旧）。
    # 正在使用的新行（未撤销、未过期）不满足任一条件，绝不会被误删。
    stmt = delete(RefreshToken).where(
        or_(RefreshToken.revoked.is_(True), RefreshToken.expires_at < now),
        RefreshToken.created_at < cutoff,
    )
    result = await session.execute(stmt)
    await session.commit()
    return int(result.rowcount or 0)


async def run_refresh_token_cleanup(engine, *, retention_days: int) -> int:
    """用独立会话执行一次清理（供后台任务调用）。

    参数:
        engine:        异步引擎。
        retention_days: 保留天数；``<= 0`` 表示关闭清理。
    返回:
        int: 删除的行数。
    """
    if retention_days <= 0:
        return 0
    from app_framework.persistence.engine import session_scope

    async with session_scope(engine) as session:
        return await cleanup_expired_refresh_tokens(
            session, retention_days=retention_days
        )


class RefreshTokenCleaner:
    """refresh token 清理任务（周期执行）。

    生命周期管理与 :class:`app_framework.websocket.heartbeat.HeartbeatSender`
    一致：由 lifespan 创建任务、关闭时取消。
    """

    def __init__(self, engine, *, interval_minutes: float, retention_days: int) -> None:
        self.engine = engine
        self.interval_minutes = interval_minutes
        self.retention_days = retention_days

    async def run(self) -> None:
        """按固定间隔循环清理，直到任务被取消。"""
        import asyncio

        interval = max(self.interval_minutes, 0.01) * 60
        while True:
            await asyncio.sleep(interval)
            try:
                await run_refresh_token_cleanup(
                    self.engine, retention_days=self.retention_days
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - 后台任务不因单次失败而退出
                logging.warning("refresh token 清理失败: %r", exc)
