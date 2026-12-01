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
    （模块全局变量、DB 连接池、WebSocket 连接表一律重建），无需任何外部
    守护者（systemd / shell 循环）参与。

    代价：不执行 ``atexit``，因此 ASGI ``lifespan`` 的 shutdown 钩子不会跑
    （SQLAlchemy 引擎不经过 ``engine.dispose()``）。但 Python 的 fd 默认带
    CLOEXEC（PEP 446），exec 时内核会关闭套接字与数据库连接，无句柄泄漏。

    ponytail: 未来若需要"先优雅收尾再换映像"，在 lifespan 的 finally 里
    检查 ``app.state.restart_requested`` 标记；当前不需要——重启语义本就是
    丢弃全部内存态。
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
            # execv 换映像即可重启，不必（也不能）置 should_exit——那会让
            # 进程退出而不是重启。
            #
            # 用 BackgroundTask 而非 call_later(0.2)：BackgroundTask 在 ASGI
            # 响应体 send 完毕之后才执行（starlette Response.__call__ 末尾），
            # 天然保证"响应先 flush、进程映像后替换"，无需猜测延时。
            return JSONResponse(
                content=ok(
                    data={"shutdown": True, "restart": True},
                    message=t("lifecycle.restart_scheduled"),
                ).model_dump(),
                background=BackgroundTask(_reexec),
            )