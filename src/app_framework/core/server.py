"""服务启动入口：封装 FrameworkApp 并通过 uvicorn 启动。"""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import uvicorn

from app_framework.config.settings import Settings

if TYPE_CHECKING:
    from app_framework.core.app import FrameworkApp


class Server:
    """通过 uvicorn 运行 FrameworkApp 的封装类。"""

    def __init__(self, app: FrameworkApp) -> None:
        self.app = app
        self.settings = app.settings
        self._uvicorn: uvicorn.Server | None = None

    def build_config(self) -> uvicorn.Config:
        """基于框架配置构建一个 uvicorn Config。"""
        config_kwargs = dict(
            host=self.settings.host,
            port=self.settings.port,
            log_level=self.settings.log_level,
        )
        if getattr(self.settings, "lifecycle_timeout", None) is not None:
            config_kwargs["timeout_graceful_shutdown"] = self.settings.lifecycle_timeout
        return uvicorn.Config(
            self.app.app,
            **config_kwargs,
        )

    def _make_uvicorn_server(self, config: uvicorn.Config) -> uvicorn.Server:
        return uvicorn.Server(config)

    async def _wait_until_ready(
        self, uvicorn_server: uvicorn.Server, timeout: float = 5.0
    ) -> None:
        """等待 uvicorn 服务开始接受连接。"""
        deadline = asyncio.get_event_loop().time() + timeout
        while asyncio.get_event_loop().time() < deadline:
            if uvicorn_server.started:
                return
            await asyncio.sleep(0.05)
        raise TimeoutError("服务未能在限定时间内就绪")

    def run(self) -> None:
        """启动服务（阻塞式）。适用于 console_scripts / systemd 入口。"""
        config = self.build_config()
        self._uvicorn = uvicorn.Server(config)
        self.app.app.state.uvicorn_server = self._uvicorn  # 关键注入点
        self._uvicorn.run()

    @property
    def uvicorn_server(self) -> uvicorn.Server | None:
        return self._uvicorn
