"""pymud 应用定义：继承 FrameworkApp，装配业务路由与 SPA 挂载。"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from app_framework.core import FrameworkApp
from pymud.i18n import register_python_language
from pymud.auth import PyMudAuthProvider
from pymud.providers import (
    PyMudProvider,
    SessionProvider,
    UserPrefsProvider,
    FontsProvider,
    SqliteProvider,
    StylesProvider,
    ExportProvider,
    StorageProvider,
)

from pymud.models import Settings, SessionContext
from pymud.paths import config_dir, fonts_dir, spa_dist_dir, userscripts_dir
from pymud.persistence import SessionSink, session_db_path, sessions_root
from pymud.persistence.app_db import upgrade_app_db
from pymud.persistence.broadcast import BroadcastHistorySink
from pymud.core.pymud import PyMudApp
from pymud.core.config_store import ConfigStore
from pymud.ws.downstream import MudFramePublisher
from pymud.ws.manager import MudWSManager

if TYPE_CHECKING:
    from pymud.mcp import McpService


logger = logging.getLogger(__name__)

# 默认（导入时）配置目录：兼容既有测试/调用方直接引用 _CONFIG_DIR。
# create_app 在运行时读取本变量，monkeypatch.setattr 仍然生效。
# 解析顺序由 pymud.paths 统一负责：APP_CONFIG_DIR > 源码树 config > 包内 _data/config。
_CONFIG_DIR = config_dir()


class PymudFastAPIApp(FrameworkApp):
    """pymud 的FastAPI管理应用：继承自 FrameworkApp 基类。

    在框架提供的能力之上，额外承担（§2.2）：
    - 持有 per-session 持久化文件目录（data_dir）
    """

    def __init__(
        self,
        settings: Settings,
        *,
        config_store: Optional[ConfigStore] = None,
        **fastapi_kwargs: Any,
    ) -> None:
        # WS 连接/订阅/发布统一由运行时管理器承担。
        # 必须在 super().__init__ 之前创建——框架心跳任务要求 manager 与
        # 帧工厂在 lifespan 启动时就绪（interval 走 Settings.ws_heartbeat_interval，
        # 由 config/{env}.yaml 的 fastapi.ws_heartbeat_interval 驱动）。
        broadcast_cfg = settings.broadcast
        self.broadcast_history = BroadcastHistorySink(
            retention_days=broadcast_cfg.history_retention_days
        )
        self.ws = MudWSManager(
            cache_ttl_seconds=broadcast_cfg.cache_ttl_seconds,
            pending_max_messages=broadcast_cfg.pending_max_messages,
            recent_max_messages=broadcast_cfg.recent_max_messages,
            history_recorder=self.broadcast_history.record,
            trusted_proxies=list(
                getattr(settings.fastapi, "trusted_proxies", []) or []
            ),
            jwt_secret=settings.fastapi.jwt_secret,
        )

        self.mcp: Optional["McpService"] = None

        # 1+2+3 构造模式：框架基类负责 1（显式核心参数）+ 2（Settings 驱动），
        # 业务侧只需原样透传 3（**fastapi_kwargs 打到 FastAPI(...)）
        super().__init__(
            settings.fastapi,
            ws_heartbeat_manager=self.ws,
            ws_heartbeat_frame_factory=MudFramePublisher.build_heartbeat,
            on_startup=[
                self._start_broadcast_history,
                self._start_refresh_loop,
                self._start_resource_sampler,
                self._start_mcp,
            ],
            on_shutdown=[
                self._stop_mcp,
                self._stop_broadcast_history,
                self._stop_refresh_loop,
                self._stop_resource_sampler,
                self._stop_ws,
                self._stop_memory,
            ],
            **fastapi_kwargs,
        )

        self.all_settings = settings
        # 配置读写中枢：持有生效配置、来源快照与落盘目标。
        # 落盘目标 = 启动时命中的用户配置文件；没有则落在启动目录的 pymud.yaml。
        # 直接构造应用（不经过 create_app）时退回「无来源、落在当前工作目录」。
        self.config_store = config_store or ConfigStore.build(
            settings, None, startup_dir=Path.cwd()
        )
        # 创建 PyMudApp， 管理所有原MUD对象
        # publisher 注入：core 层只认 core/ports.py 的 Protocol，
        # 由 app 层把 WS 实现装配进去——core 不再 import ws。
        self.pymud = PyMudApp(
            self,
            settings,
            publisher=self.ws,
            persistence_factory=self._build_session_persistence,
            client_setting_writer=self._persist_client_runtime_setting,
        )
        # 标准 MCP 接口：默认关闭；开启时才延迟导入可选依赖 mcp（extra = mcp），
        # 未安装时给出明确提示而不是在 import pymud.app 阶段就失败。
        if settings.mcp.enabled:
            try:
                from pymud.mcp import McpService
            except ImportError as exc:
                raise RuntimeError(
                    "已启用 mcp.enabled，但未安装可选依赖 mcp。"
                    "请执行 `uv sync --extra mcp` 或 "
                    "`pip install 'pymud[mcp]'` 后重启。"
                ) from exc
            self.mcp = McpService(self, settings.mcp, settings)

    def _persist_client_runtime_setting(self, key: str, value: Any) -> None:
        """把运行时客户端开关（如 ``client.verbatim``）落盘到用户配置。

        走配置读写中枢（校验 → 落盘 → 就地生效），因此重启后仍是用户点击后的
        状态；失败由调用方（core）兜住，只记日志、不回滚内存态。
        """
        self.config_store.write_values({f"client.{key}": value})

    def _build_session_persistence(self, context: SessionContext) -> Optional[SessionSink]:
        """为新建会话构造持久化端口（配置实时读取：改配置后下次建会话生效）。"""
        settings = self.all_settings
        cfg = settings.persistence
        if not cfg.enabled:
            return None
        root = sessions_root(settings.fastapi.files_root_dir, cfg.dir)
        db_path = session_db_path(root, context.name)
        return SessionSink(
            db_path=db_path,
            session_name=context.name,
            settings=cfg,
            password=context.password,
        )

    async def _start_broadcast_history(self, _app: "FrameworkApp") -> None:
        """启动钩子：升级 app.db 并启动广播历史落库/清理任务。"""
        await upgrade_app_db(self.engine)
        await self.broadcast_history.start(self.engine)

    async def _stop_broadcast_history(self, _app: "FrameworkApp") -> None:
        """关闭钩子：冲刷广播历史写入队列并停止清理任务。"""
        await self.broadcast_history.close()

    async def _start_refresh_loop(self, _app: "FrameworkApp") -> None:
        """启动状态刷新循环（lifespan 启动钩子）。"""
        self.pymud.load_plugins()
        self.pymud.start_refresh_loop()

    async def _stop_refresh_loop(self, _app: "FrameworkApp") -> None:
        """停止状态刷新循环（lifespan 关闭钩子）：先统一收尾全部会话，再停循环。"""
        await self.pymud.finalize_all_sessions()
        await self.pymud.stop_refresh_loop()

    async def _start_resource_sampler(self, _app: "FrameworkApp") -> None:
        """启动常驻进程资源采样（lifespan 启动钩子）。"""
        self.pymud.start_resource_sampler()

    async def _stop_resource_sampler(self, _app: "FrameworkApp") -> None:
        """停止常驻进程资源采样（lifespan 关闭钩子）。"""
        await self.pymud.stop_resource_sampler()

    async def _stop_ws(self, _app: "FrameworkApp") -> None:
        """关闭 WebSocket 出站发送任务（lifespan 关闭钩子）。"""
        await self.ws.aclose()

    async def _stop_memory(self, _app: "FrameworkApp") -> None:
        """停止进程级内存监控（lifespan 关闭钩子）。"""
        self.pymud.memory.stop()

    async def _start_mcp(self, _app: "FrameworkApp") -> None:
        """启动 MCP session manager（挂载子应用默认不执行自己的 lifespan）。"""
        if self.mcp is not None:
            await self.mcp.start()

    async def _stop_mcp(self, _app: "FrameworkApp") -> None:
        """关闭 MCP session manager（lifespan 关闭钩子）。"""
        if self.mcp is not None:
            await self.mcp.close()

    def register_default_routes(self) -> None:
        # 业务路由统一通过 RouterProvider 装配（启动期路由装配原语）
        # 必须在 FrameworkApp.__init__ 完成后调用
        #
        # 字体目录两处来源：默认字体随仓库/包内数据走，运行目录字体跟 files_root_dir
        # 走（可能不存在，由 mount 跳过）。
        default_fonts_dir = fonts_dir()
        local_fonts_dir = Path(self.settings.files_root_dir) / "fonts"
        self.use_providers(
            # 鉴权必须最先注册：其余 Provider 的端点全部依赖 get_current_user 守卫。
            # 分层约定：框架自带 Provider 收框架 Settings（self.settings），
            #           pymud 业务 Provider 收全量 Settings（self.all_settings）。
            PyMudAuthProvider(self.settings),
            UserPrefsProvider(),
            PyMudProvider(self, self.all_settings),
            SessionProvider(self, self.all_settings),
            FontsProvider(local_fonts_dir),
            SqliteProvider(self, self.all_settings),
            StylesProvider(),
            ExportProvider(self, self.all_settings),
            StorageProvider(self, self.all_settings),
            # 此处暂时仅挂载已开发完成的Provider，其他 Provider 先占坑（501 Not Implemented）
            # LifecycleProvider 不在此挂载——它由 FrameworkApp 依据
            # fastapi.lifecycle_enabled 自动挂载（见 config/default.yaml）
        )

        # 挂载静态资源：字体与帮助站点必须先于 SPA 的 "/" 挂载。
        # Starlette 按注册顺序匹配，先 mount("/") 会把后挂路径全部吃掉。
        # MCP 端点同理也必须早于 SPA。
        from starlette.routing import Route

        from pymud.help_site import mount_help
        from pymud.static_spa import mount_fonts, mount_spa

        if self.mcp is not None:
            # 精确路径注册（不是 mount：Starlette Mount 只匹配 /mcp/...，
            # 不带尾斜杠的 POST /mcp 会落到 SPA StaticFiles 得到 405）。
            self.app.router.routes.append(
                Route(
                    self.all_settings.mcp.path,
                    endpoint=self.mcp.asgi_app,
                    methods=None,
                    include_in_schema=False,
                )
            )

        mount_fonts(self, default_dir=default_fonts_dir, local_dir=local_fonts_dir)
        mount_help(self)
        mount_spa(self, spa_dist_dir())


def create_app(
    init_dir: Optional[str] = None, *, force_memory: bool = False
) -> PymudFastAPIApp:
    """基于环境配置构建 pymud 应用。

    :param init_dir: 启动目录（加载其中的用户配置文件并作为工作目录）。
    :param force_memory: ``-m/--memory`` 启动参数：强制本次启动开启内存监控，
        覆盖配置文件中的 ``memory.enabled``。
    """
    VALID_CONFIGS = ["pymud.yaml", "pymud.yml", "pymud.cfg", "pymud.json"]

    user_settings = None
    userscripts_root = None

    if init_dir is not None:
        os.chdir(init_dir)
        startup_path = Path(os.getcwd()).resolve()

        valid_files = [name for name in VALID_CONFIGS if (startup_path / name).is_file()]
        if len(valid_files) == 0:
            logger.warning(
                "未在启动目录 %s 下找到 pymud 配置文件（%s），将使用默认配置。",
                startup_path,
                ", ".join(VALID_CONFIGS),
            )
        elif len(valid_files) > 1:
            logger.warning(
                "在启动目录 %s 下找到多个 pymud 配置文件（%s），将使用第一个：%s。",
                startup_path,
                ", ".join(VALID_CONFIGS),
                valid_files[0],
            )
            user_settings = startup_path / valid_files[0]
            userscripts_root = startup_path

        else:
            logger.info(
                "在启动目录 %s 下找到 pymud 配置文件，即将从该文件加载配置: (%s)",
                startup_path,
                valid_files[0],
            )
            user_settings = startup_path / valid_files[0]
            userscripts_root = startup_path

    # default.yaml 必须按**项目根**定位，不能用相对 cwd 的路径：-s/--startup_dir 会先
    # chdir 到启动目录，那里没有 config/ 时 _read_file_to_dict 会静默返回 {}，
    # 于是 lifecycle_enabled / log_enabled 等开关全部退回框架默认 False ——
    # 端点根本没挂载（GET /api/v1/logs 404、POST restart 落到 StaticFiles 得 405）。
    default_yaml = _CONFIG_DIR / "default.yaml"
    if not default_yaml.is_file():
        logger.warning(
            "配置目录 %s 下未找到 default.yaml，将使用框架默认配置——"
            "lifecycle / logs / files 等开关会全部退回关闭状态。",
            _CONFIG_DIR,
        )
    settings, source = Settings.load_from_file_with_source(default_yaml, user_settings)

    if force_memory:
        # -m 强制开启本次启动的内存监控，忽略配置里的 memory.enabled
        settings.memory.enabled = True

    # 配置读写中枢：落盘目标 = 启动时命中的用户配置文件（格式跟随其后缀）；
    # 没有命中任何用户配置文件则落在**启动目录**的 pymud.yaml（按 yaml 规则写）。
    # 目标在进程内固定一次，不随写入而改变。
    config_store = ConfigStore.build(settings, source, startup_dir=Path.cwd())

    # files_root_dir 属于用户脚本管理的根目录
    # 当启动目录是一个有效的PyMUD配置目录时，使用启动目录（管理脚本的根目录）
    # 否则，使用默认的目录（源代码项目下的 userscripts 目录）
    
    if userscripts_root:
        settings.fastapi.files_root_dir = str(userscripts_root.resolve())
    else:
        settings.fastapi.files_root_dir = str(userscripts_dir().resolve())

    # db_url 同样跟着用户脚本管理根目录走，没有用户脚本时，放在 userscript 下
    settings.fastapi.db_url = f"sqlite+aiosqlite:///{str(settings.fastapi.files_root_dir)}/app.db"

    register_python_language()
    app = PymudFastAPIApp(settings, config_store=config_store)
    app.register_default_routes()

    # isdev = (os.getenv("ENV", "dev") == "dev")
    # if isdev:
    #     from app_framework.persistence.models import User
    #     try:
    #         from app_framework.auth.dependencies import get_current_user
    #     except Exception:
    #         from app_framework.auth.routers import get_current_user
    #     from datetime import datetime, timezone
        
    #     async def get_mock_user() -> User:
    #         mock_user = User(
    #             id=1,
    #             username="dev_admin",
    #             password_hash="mock_secret_hash",
    #             email="dev@crapex.cc",
    #             created_at=datetime.now(timezone.utc),
    #         )
    #         return mock_user

    #     logger.warning("当前为调试模式，即将mock用户登录")
    #     app.app.dependency_overrides[get_current_user] = get_mock_user

    return app
