"""会话事件历史回查 REST 端点（§2.5 / §4.5 DB 用途）。

挂在 ``/api/v1/sessions`` 下：
  - GET /api/v1/sessions/{session_id}/events?since=&until=&type=

**只读**：不参与实时数据通路（实时走 WS 推送 + ring buffer，§4.5），
也不写 L1/L2 配置（§2.5 边界规则 1/2）。

受 ``Depends(get_current_user)`` 守卫（未登录 401），见 docs/architecture.md §6.1。
"""
from __future__ import annotations

from fastapi import Depends, HTTPException

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.models import User


class SessionEventsProvider(RouterProvider):
    """会话事件历史回查（§4.5「DB 用途」）。

    端点体是 v0.1 骨架桩：一律 501 Not Implemented，TODO 标注 v0.2 议题 #2 / #10。
    """

    def __init__(self) -> None:
        # 与 SessionsProvider 同前缀（/sessions/{id}/... 是它的子路径）
        super().__init__(prefix="/api/v1/sessions", tags=["session-events"])

    def register_endpoints(self) -> None:
        """把事件回查端点注册到 ``self.router``。"""
        router = self.router

        @router.get("/{session_id}/events")
        async def list_session_events(
            session_id: str,
            since: str | None = None,
            until: str | None = None,
            type: str | None = None,
            user: User = Depends(get_current_user),
        ) -> None:
            """按时间窗 + 事件类型回查该会话的 DB 事件日志。

            TODO v0.2 议题 #2：since/until 的时间格式（ISO 串 vs seq）未定——
            当前按 ISO 时间串占位；type 复用 EventType 三值。
            """
            # TODO v0.2 议题 #10：分页 / 上限策略（与「重连 last-seen-seq 增量同步」共享语义）
            raise HTTPException(status_code=501, detail="TODO v0.2 议题 #2 / #10")
