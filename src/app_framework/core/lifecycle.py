"""进程生命周期控制：shutdown/restart 端点（框架自带 Provider）。"""
from __future__ import annotations

import os
import sys
from typing import Any

from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTask

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.i18n import t
from app_framework.persistence.models import User
from app_framework.response import ok


def _reexec() -> None:
    """原地替换进程映像，实现"零停机重启"。

    ``os.execv`` 用当前解释器重新执行 ``sys.argv``，PID 不变、内存态全清
    （模块全局变量、DB 连接池、WebSocket 连接表一律重建）。

    由 ``FrameworkApp.lifespan`` 在优雅关停流程最后一步调用：此时 ASGI
    lifespan 的 shutdown 钩子（业务持久化冲刷等）与资源释放均已完成，
    避免旧实现直接 execv 跳过 shutdown 钩子造成数据丢失。
    """
    os.execv(sys.executable, [sys.executable, *sys.argv])


class LifecycleProvider(RouterProvider):
    """框架自带生命周期控制端点（RouterProvider 的具体子类）。

    挂在 ``/api/v1/lifecycle`` 下：
      - ``POST /api/v1/lifecycle/shutdown``  优雅退出（置 uvicorn ``should_exit``）
      - ``POST /api/v1/lifecycle/restart``   重启（``os.execv`` 原地替换进程映像）

    两个端点都必须登录（``get_current_user``）。是否挂载由
    ``FrameworkApp.__init__`` 依据 ``settings.lifecycle_enabled`` 决定——
    开关判断在外层，本类不接收也不保存任何配置。

    重启不依赖任何进程守护者：``restart`` 自己就是自己的守护者。因此在
    systemd ``Restart=on-failure`` 下也能正常工作——systemd 只是额外覆盖了
    崩溃场景，API 重启对它不可见但也无害（PID 不变）。
    """

    def __init__(self) -> None:
        super().__init__(prefix="/api/v1/lifecycle", tags=["lifecycle"])

    def register_endpoints(self) -> None:
        """把生命周期端点注册到 ``self.router``。"""

        @self.router.post("/shutdown")
        async def shutdown(
            request: Request,
            user: User = Depends(get_current_user),
        ) -> Any:
            uvicorn_server = getattr(request.app.state, "uvicorn_server", None)
            if uvicorn_server is None:
                # 没有 uvicorn Server 引用（如 TestClient / 裸 ASGI 调用），
                # 无从优雅退出，直接返回成功语义。
                return ok(
                    data={
                        "shutdown": True,
                        "message": t("lifecycle.server_unavailable"),
                    }
                )
            # 置 should_exit 让 uvicorn 的 main_loop 走完 in-flight 请求后
            # 正常 shutdown；响应由框架的正常返回路径发出，无需额外调度。
            uvicorn_server.should_exit = True
            return ok(data={"shutdown": True})

        @self.router.post("/restart")
        async def restart(
            request: Request,
            user: User = Depends(get_current_user),
        ) -> Any:
            uvicorn_server = getattr(request.app.state, "uvicorn_server", None)
            if uvicorn_server is None:
                return ok(
                    data={
                        "restart": True,
                        "message": t("lifecycle.server_unavailable"),
                    }
                )
            # 优雅重启：响应发出后只置 should_exit 与重启标记，由 uvicorn 走
            # 完整 lifespan shutdown（业务持久化冲刷 / 插件销毁）后，在
            # FrameworkApp.lifespan 末尾统一 os.execv。
            app_state = request.app.state

            def _request_restart() -> None:
                app_state.restart_requested = True
                uvicorn_server.should_exit = True

            return JSONResponse(
                content=ok(
                    data={"shutdown": True, "restart": True},
                    message=t("lifecycle.restart_scheduled"),
                ).model_dump(),
                background=BackgroundTask(_request_restart),
            )