"""会话管理 REST 端点（§2.5 / §3.2）。

挂在 ``/api/v1/sessions`` 下：
  - POST   /api/v1/sessions                    创建会话
  - GET    /api/v1/sessions                    会话列表
  - GET    /api/v1/sessions/{session_id}       会话详情（状态查询）
  - DELETE /api/v1/sessions/{session_id}       销毁会话

全部端点受 ``Depends(get_current_user)`` 守卫（未登录 401），见 docs/architecture.md §6.1。
"""
from __future__ import annotations

import logging
from typing import Union

from fastapi import Depends, HTTPException
from pydantic import BaseModel, RootModel

from app_framework.response import ApiResponse, ok, fail, from_error
from app_framework.response.errors import BusinessError
from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.models import User

from pymud.i18n import t
from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.models.settings import Settings
from pymud.models.sessions import SessionCreateByConfigModel, SessionCreateByInputModel, SessionCreatePayload, SessionContext



class SessionsProvider(RouterProvider):
    """会话生命周期管理（§3.2 创建 / 销毁）。

    端点体全部是 v0.1 骨架桩：一律 501 Not Implemented，TODO 标注 v0.2 议题 #2。
    骨架阶段刻意不返回假数据——避免被误当成已实现的端点。
    """

    def __init__(self) -> None:
        # 元数据走 super 注入；基类 __init__ 末尾会自动调用 register_endpoints()
        # 端点目前全是 501 骨架桩，暂不需要 settings / app——
        # 真要用时按 PyMudProvider(app, settings) 的方式注入，别退回全局注册器
        super().__init__(prefix="/api/v1/sessions", tags=["sessions"])

    def register_endpoints(self) -> None:
        """把会话生命周期端点注册到 ``self.router``。"""
        router = self.router

        @router.get("/{session_id}")
        async def get_session(
            session_id: str, user: User = Depends(get_current_user)
        ) -> None:
            """会话详情：状态查询（§2.5 L3 只读视图）。"""
            # TODO v0.2 议题 #2：返回字段 + 会话不存在时的错误码（20000 段）
            raise HTTPException(status_code=501, detail="TODO v0.2 议题 #2")

        @router.delete("/{session_id}")
        async def destroy_session(
            session_id: str, user: User = Depends(get_current_user)
        ) -> None:
            """销毁会话：关 TCP 连接 + 丢弃运行期状态，**保留 DB 事件日志**（§3.2）。"""
            # TODO v0.2 议题 #2：销毁后 PLUGIN_SESSION_DESTROY 钩子触发顺序（§8.5）
            raise HTTPException(status_code=501, detail="TODO v0.2 议题 #2")
