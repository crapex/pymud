"""userdata 路径配置只读端点（§2.5 / §8.7）。

挂在 ``/api/v1/userdata`` 下：
  - GET /api/v1/userdata/config    读取 userdata 路径配置

**只读**：userdata 下**文件内容**的读写由框架 ``FilesProvider`` 负责（§2.5 规则 2
「WS 不能写 L1」的对偶——L1 持久化配置的修改统一走 REST FilesProvider）。
本 Provider 只暴露「userdata 根路径在哪」这一条元信息，
供前端拼装脚本管理入口路径，**不暴露任何文件内容**。

受 ``Depends(get_current_user)`` 守卫（未登录 401），见 docs/architecture.md §6.1。
"""
from __future__ import annotations

from fastapi import Depends, HTTPException

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.models import User


class UserdataSettingsProvider(RouterProvider):
    """userdata 路径配置只读查询（§8.7 脚本目录 ``userdata/scripts/``）。

    端点体是 v0.1 骨架桩：一律 501 Not Implemented，TODO 标注 v0.2 议题 #11。
    """

    def __init__(self) -> None:
        super().__init__(prefix="/api/v1/userdata", tags=["userdata"])

    def register_endpoints(self) -> None:
        """把 userdata 配置端点注册到 ``self.router``。"""
        router = self.router

        @router.get("/config")
        async def get_userdata_config(user: User = Depends(get_current_user)) -> None:
            """读取 userdata 根路径 + 脚本子目录路径（§8.7）。

            TODO v0.2 议题 #11（Q7.2 暂缓项）：userdata 路径采用方案 P
            （homepage F6.1b 范式）vs 备选方案**未拍板**，故此处不锁定字段。
            """
            raise HTTPException(status_code=501, detail="TODO v0.2 议题 #11")
