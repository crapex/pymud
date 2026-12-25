"""核心 FrameworkApp：对 FastAPI 实例的面向对象封装。"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, AsyncGenerator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any, Awaitable, Sequence

from fastapi import APIRouter, FastAPI

from app_framework.config.settings import Settings
from app_framework.core.router_provider import RouterProvider
from app_framework.core.router_registry import RouterRegistry
from app_framework.middleware.cors import setup_cors
from app_framework.middleware.openapi import setup_openapi
from app_framework.middleware.ratelimit import setup_ratelimit
from app_framework.middleware.request_id import setup_request_id_logging
from app_framework.persistence.engine import create_engine, session_scope
from app_framework.persistence import init as persistence_init
from app_framework.persistence.refresh_cleanup import RefreshTokenCleaner
from app_framework.response.exception_handlers import setup_exception_handlers
from app_framework.i18n import LocaleMiddleware
from app_framework.logs.routers import LogsProvider
from app_framework.logs.setup import setup_logging
from app_framework.logs.store import LogStore
from app_framework.files.routers import FilesProvider
from app_framework.files.ws import FilesEventHub, ws_events_router
from app_framework.websocket.heartbeat import HeartbeatSender
from app_framework.websocket.manager import ConnectionManager
from app_framework.websocket.protocol import WebsocketFrame

if TYPE_CHECKING:
    from fastapi import FastAPI as FastAPIType

LifespanHook = Callable[["FrameworkApp"], Awaitable[None]]

class FrameworkApp:
    """以面向对象接口封装一个 FastAPI 应用。

    业务项目继承此类，并通过 lifespan 钩子定制启动/关闭逻辑。
    路由通过 ``register_router`` 挂载。

    构造函数遵循「1+2+3 扩展模式」（2026-09-13 锁定）：
      1) 5 个显式核心参数（version/description/default_locale/openapi_tags/lifespan）
      2) Settings 3 个新字段（api_version/api_description/default_locale）作为默认值
      3) **fastapi_kwargs 透传所有 FastAPI 原生参数

    优先级链：kwargs 显式 > Settings 默认值 > 框架硬编码 fallback。
    """

    @staticmethod
    def _pick(explicit, settings_value, fallback):
        """三段优先级辅助：显式 kwargs > Settings > 框架硬编码 fallback。

        返回第一个 ``is not None`` 的值；全 None 时返回 fallback。
        与原写法 ``a if a is not None else b or c`` 语义等价。
        """
        if explicit is not None:
            return explicit
        if settings_value is not None:
            return settings_value
        return fallback

    def __init__(
        self,
        settings: Settings,
        *,
        on_startup: LifespanHook | Sequence[LifespanHook] | None = None,
        on_shutdown: LifespanHook | Sequence[LifespanHook] | None = None,
        version: str | None = None,
        description: str | None = None,
        default_locale: str | None = None,
        openapi_tags: list[dict] | None = None,
        lifespan: Any | None = None,
        ws_heartbeat_interval: float | None = None,
        ws_heartbeat_manager: ConnectionManager | None = None,
        ws_heartbeat_frame_factory: Callable[[], WebsocketFrame] | None = None,
        **fastapi_kwargs: Any,
    ) -> None:
        self.settings = settings

        if on_startup is None:
            self._startup_hooks: tuple[LifespanHook] = tuple()
        else:
            self._startup_hooks: tuple[LifespanHook] = tuple(on_startup)
        if on_shutdown is None:
            self._shutdown_hooks: tuple[LifespanHook] = tuple()
        else:
            self._shutdown_hooks: tuple[LifespanHook] = tuple(on_shutdown)

        # 优先级链：kwargs 显式（仅 None 才走下一段）> Settings 默认 > 框架硬编码 fallback
        effective_version = self._pick(
            version, settings.api_version, "0.0.0"
        )
        effective_description = self._pick(
            description, settings.api_description, settings.app_name
        )
        effective_locale = self._pick(
            default_locale, settings.default_locale, "zh-CN"
        )
        # openapi_tags：None 是合法 FastAPI 默认值，无需 fallback
        effective_openapi_tags = openapi_tags
        # lifespan：kwargs 显式传 > 实例 self.lifespan
        effective_lifespan = lifespan if lifespan is not None else self.lifespan
        # WS 心跳：interval 显式 kwargs > Settings.ws_heartbeat_interval（0 = 关闭）
        self.ws_heartbeat_interval = self._pick(
            ws_heartbeat_interval, getattr(settings, "ws_heartbeat_interval", 0), 0
        )
        self.ws_heartbeat_manager = ws_heartbeat_manager
        self.ws_heartbeat_frame_factory = ws_heartbeat_frame_factory
        # 心跳任务：lifespan 启动后才有值，关闭时被取消（测试可观察）
        self.ws_heartbeat_task: asyncio.Task[None] | None = None
        # refresh token 清理任务：lifespan 启动后才有值，关闭时被取消（测试可观察）
        self.refresh_token_cleanup_task: asyncio.Task[None] | None = None

        self.app: FastAPIType = FastAPI(
            title=settings.app_name,
            version=effective_version,
            description=effective_description,
            openapi_tags=effective_openapi_tags,
            lifespan=effective_lifespan,
            **fastapi_kwargs,  # 透传 FastAPI 原生参数（docs_url / swagger_ui_init_oauth / ...）
        )
        # 注册本地化中间件（最外层），依据 Accept-Language 解析请求语言，
        # 使后续路由/异常处理器中的 t() 自动按客户端语言返回文案
        self.app.add_middleware(LocaleMiddleware, default_locale=effective_locale)
        # 暴露配置给路由/依赖（如 jwt_secret、refresh 时效）
        self.app.state.settings = settings
        # 注册全局异常处理器，统一异常响应为 {code, message, data}
        setup_exception_handlers(self.app)
        # 注册 CORS 中间件（默认放开，可由配置白名单覆盖）
        setup_cors(self.app, settings)
        # 注册请求 ID / 结构化日志中间件
        setup_request_id_logging(self.app)
        # 定制 OpenAPI 文档（标题/描述/版本 + JWT 安全方案）
        setup_openapi(self.app, settings)
        # 注册限流中间件（预留：受 ratelimit_enabled 控制，默认关闭）
        setup_ratelimit(self.app, settings)

        # 运行时动态路由注册表（命名 -> APIRouter）
        self.registry = RouterRegistry(self.app)

        # 文件管理（受 files_enabled 开关控制，默认关闭）
        self.files_event_hub: FilesEventHub | None = None
        if getattr(settings, "files_enabled", False):
            # 事件中心实例（WS 订阅与 REST 广播共用）
            self.files_event_hub = FilesEventHub()
            self.use_providers(FilesProvider(settings, hub=self.files_event_hub))
            self.register_ws_router(ws_events_router(self.files_event_hub))

        # 进程生命周期控制（受 lifecycle_enabled 开关控制，默认关闭）
        # 端点仅在开关为真时注册——关闭时返回 404，OpenAPI 也不显示
        if getattr(settings, "lifecycle_enabled", False):
            from app_framework.core.lifecycle import LifecycleProvider

            self.use_providers(LifecycleProvider())

        # 日志管理端点（受 log_enabled 开关控制，默认关闭）
        # 与落库开关 log_db_enabled 正交：这些端点会把日志暴露给任意登录用户
        if getattr(settings, "log_enabled", False):
            self.use_providers(LogsProvider())

    async def __call__(self, scope, receive, send) -> None:
        """作为 ASGI 应用被调用（uvicorn / TestClient 可直接使用封装对象）。"""
        await self.app(scope, receive, send)

    def register_router(
        self,
        router: APIRouter,
        *,
        prefix: str = "",
        tags: list[str] | None = None,
    ) -> None:
        """将一个 APIRouter 挂载到封装的 FastAPI 应用上。"""
        self.app.include_router(router, prefix=prefix, tags=tags or [])

    def use_providers(self, *providers: RouterProvider) -> None:
        """一次性挂载多个 ``RouterProvider``，等价于对每个 Provider 调用 ``register_router``。

        用法::

            app.use_providers(HealthProvider(), AuthProvider(), BookmarksProvider())

        内部实现：循环执行 ``self.register_router(p.router, prefix=p.prefix, tags=p.tags)``。
        引入该方法的目的仅是提供声明式、统一风格的入口，不改变任何挂载行为。
        """
        for p in providers:
            self.register_router(p.router, prefix=p.prefix, tags=list(p.tags))

    def register_ws_router(self, router: APIRouter, *, prefix: str = "") -> None:
        """将 WebSocket 路由（含 @router.websocket 端点）挂载到封装的 app。

        参数:
            router: 包含 WebSocket 端点的 APIRouter。
            prefix: 路由前缀。
        """
        self.app.include_router(router, prefix=prefix)

    @asynccontextmanager
    async def lifespan(self, _app: FastAPIType) -> AsyncGenerator[None]:
        # 日志最先装配：此刻 uvicorn 的 Config.__init__ 已跑完它自己的 dictConfig，
        # 本次调用是最后生效的一方；放在最前面才能覆盖到启动期的日志
        setup_logging(self.settings)
        # 启动：创建异步引擎并完成建表 / 默认管理员注入
        engine = create_engine(self.settings)
        await persistence_init.setup_persistence(engine, self.settings)
        self.engine = engine
        # 日志落库（受 log_db_enabled 控制，默认关闭）。先于 setup_logging 的
        # 第一次调用之后启动——handler 必须在装配日志前就绪。
        self.log_store: LogStore | None = None
        if self.settings.log_db_enabled:
            self.log_store = LogStore(self.settings)
            await self.log_store.start(engine)
            # 二次装配：这次带上落库 handler（setup_logging 幂等，不会重复输出）
            setup_logging(self.settings, extra_handler=self.log_store.handler)
        # WS 心跳（interval>0 且 manager/factory 齐备时才启动）
        self._start_ws_heartbeat()
        # refresh token 定期清理（保留天数为 0 时视为关闭，不启动）
        self._start_refresh_token_cleanup()

        for hook in self._startup_hooks:
            await hook(self)

        try:
            yield
        finally:
            for hook in reversed(self._shutdown_hooks):
                try:
                    await hook(self)
                except Exception as e:
                    logging.exception(f"shutdown 钩子 {hook.__name__} 执行异常 {e}, 继续关闭流程")

            # 关闭：先停心跳（停止向连接写数据），再冲日志、释放引擎连接池
            # 顺序不能反——engine.dispose() 先执行会丢掉最后一批日志
            await self._stop_ws_heartbeat()
            await self._stop_refresh_token_cleanup()
            if self.log_store is not None:
                await self.log_store.stop()
                self.log_store = None
            await engine.dispose()
            # 重启标记在 lifespan 末尾处理：确保 shutdown 钩子（含业务持久化冲刷）
            # 与资源释放全部完成后才替换进程映像。
            if getattr(_app.state, "restart_requested", False):
                from app_framework.core.lifecycle import _reexec

                _reexec()

    def request_shutdown(self) -> bool:
        """请求优雅关停（置 uvicorn ``should_exit``）。

        返回是否已通知到 uvicorn server；无 server（如测试 / 嵌入式 ASGI）
        返回 ``False`` 而不抛异常。业务侧（如 pymud ``#exit``）统一走此入口。
        """
        uvicorn_server = getattr(self.app.state, "uvicorn_server", None)
        if uvicorn_server is None:
            return False
        uvicorn_server.should_exit = True
        return True

    def _start_ws_heartbeat(self) -> None:
        """启动周期心跳任务（三条件齐备才开，缺一即视为关闭）。

        可 override：业务侧想改调度策略（如接入自有任务体系）重写此方法。
        """
        if (
            self.ws_heartbeat_interval <= 0
            or self.ws_heartbeat_manager is None
            or self.ws_heartbeat_frame_factory is None
        ):
            return
        sender = HeartbeatSender(
            self.ws_heartbeat_manager,
            self.ws_heartbeat_frame_factory,
            interval=self.ws_heartbeat_interval,
        )
        self.ws_heartbeat_task = asyncio.create_task(sender.run())

    async def _stop_ws_heartbeat(self) -> None:
        """取消心跳任务并等待其退出（幂等；任务引用保留供测试观察状态）。"""
        task = self.ws_heartbeat_task
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    def _start_refresh_token_cleanup(self) -> None:
        """启动 refresh token 定期清理任务（保留天数为 0 时视为关闭）。

        与 WS 心跳同一模式：asyncio.create_task + 关闭时 cancel。
        可 override：业务侧想改调度策略重写此方法。
        """
        retention_days = getattr(self.settings, "refresh_token_retention_days", 0)
        if retention_days <= 0:
            return
        interval = getattr(self.settings, "refresh_token_cleanup_interval_minutes", 60)
        cleaner = RefreshTokenCleaner(
            self.engine, interval_minutes=interval, retention_days=retention_days
        )
        self.refresh_token_cleanup_task = asyncio.create_task(cleaner.run())

    async def _stop_refresh_token_cleanup(self) -> None:
        """取消清理任务并等待其退出（幂等；任务引用保留供测试观察状态）。"""
        task = self.refresh_token_cleanup_task
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    def get_db_session(self) -> session_scope:
        return session_scope(self.engine)
    
