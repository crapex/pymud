"""会话脚本清单 + 热重载 REST 端点（§2.5 / §8.6）。

挂在 ``/api/v1/sessions`` 下：
  - GET  /api/v1/sessions/{session_id}/scripts                    脚本清单
  - POST /api/v1/sessions/{session_id}/scripts/{name}/reload      脚本热重载

两个端点均受 ``Depends(get_current_user)`` 守卫（未登录 401），见 docs/architecture.md §6.1。
"""
from __future__ import annotations

from fastapi import Depends, HTTPException

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.models import User


class SessionScriptsProvider(RouterProvider):
    """会话脚本清单与热重载（§8.6）。

    端点体是 v0.1 骨架桩：一律 501 Not Implemented，TODO 标注 v0.2 议题 #3。
    """

    def __init__(self) -> None:
        # 与 SessionsProvider 同前缀（/sessions/{id}/... 是它的子路径）
        super().__init__(prefix="/api/v1/sessions", tags=["session-scripts"])

    def register_endpoints(self) -> None:
        """把脚本端点注册到 ``self.router``。"""
        router = self.router

        @router.get("/{session_id}/scripts")
        async def list_session_scripts(
            session_id: str, user: User = Depends(get_current_user)
        ) -> None:
            """脚本清单：列出该会话已加载的模块名（§8.7 目录下的 ``*.py``）。"""
            # TODO v0.2 议题 #3：清单来源（default_script 配置 vs 已加载 _modules）
            raise HTTPException(status_code=501, detail="TODO v0.2 议题 #3")

        @router.post("/{session_id}/scripts/{name}/reload")
        async def reload_session_script(
            session_id: str, name: str, user: User = Depends(get_current_user)
        ) -> None:
            """热重载：重新 exec_module，再次触发 ``PLUGIN_SESSION_CREATE``（§8.6）。"""
            # TODO v0.2 议题 #3：先 unload（触发 PLUGIN_SESSION_DESTROY）再 load 的顺序
            raise HTTPException(status_code=501, detail="TODO v0.2 议题 #3")
