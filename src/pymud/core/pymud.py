"""pymud 应用定义：继承 FrameworkApp，装配业务路由与 SPA 挂载。"""
from __future__ import annotations

import json
import logging
import os
import asyncio
from pathlib import Path
from typing import Any, Callable, Optional, TYPE_CHECKING, Dict
from datetime import datetime
from uuid import uuid4

from pymud.models.sessions import (
    SessionCreateModelBase,
    SessionState,
    SessionStateList,
)

from pymud.event import EventType, LazyMudEvent
from pymud.i18n import t
from pymud.models import Settings, SessionContext, MudServerSettings
from pymud.extras import DotDict
from pymud.extras.eventbus import EventBus
from pymud.core.modules import Plugins
from pymud.core.ports import AppEventPublisher, SessionPersistencePort
from pymud.core.helper import (
    AddressSelection,
    AddressSelectorError,
    Helper,
    address_error_message,
)
from pymud.core.session import Session
from pymud.core.objects import CodeBlock
from pymud.core.memory import MemoryMonitor
from pymud.core.resources import ResourceSample, ResourceSampler

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp

class PyMudApp:
    """
    pymud application：管理pymud所有对象的核心类型。
    """

    #: 无会话时的日志模式开关（``enter_pressed`` 会摸它；老客户端会置 True）
    showLog: bool = False

    def __init__(
        self,
        fastapi: PymudFastAPIApp,
        settings: Settings,
        *,
        publisher: AppEventPublisher,
        persistence_factory: Optional[Callable[[SessionContext], Optional[SessionPersistencePort]]] = None,
        client_setting_writer: Optional[Callable[[str, Any], None]] = None,
    ) -> None:
        """构造 MUD 核心对象。

        :param fastapi: FastAPI 侧应用容器——只用于少数与运行期生命周期相关
            的调用（如关停），**不用于**取 WS 实现。
        :param settings: 全量设置。
        :param publisher: 下行投递端口（``core/ports.py`` 的 Protocol）——
            会话状态、关闭确认等下行消息经它发给客户端。
        :param persistence_factory: 会话持久化端口工厂（app 层注入；
            缺省 = 所有会话不落库）。
        :param client_setting_writer: 运行时客户端开关的**落盘**端口（app 层注入；
            缺省 = 只改内存，重启后复位）。core 不关心配置怎么存。
        """
        self.fastapi = fastapi
        self.settings = settings    # 此处覆盖赋值，以确保类型变量可以传递
        self._publisher = publisher
        self._persistence_factory = persistence_factory
        self._client_setting_writer = client_setting_writer
        self.log = logging.getLogger(f"pymud.{self.__class__.__name__}")

        # 实现原PyMudApp中，与UI无关的业务部分
        self._plugins = DotDict()  # 增加 插件 字典
        self._globals = DotDict()  # 增加所有session使用的全局变量
        #: 应用级事件总线（进程内）：变量变化事实、条件命中都经它发布
        self._event_bus = EventBus()
        self._onTimerCallbacks = dict()
        self._refreshCallbacks: Dict[str, Callable] = dict()
        self._refresh_task: Optional[asyncio.Task] = None
        self.sessions : Dict[str, Session] = {}
        self.current_session = None

        self._background_tasks: set[asyncio.Task] = set()
        #: 等待前端答复的关闭确认：request_id → Future，结果为是否确认关闭。
        self._close_confirmations: dict[str, asyncio.Future] = {}
        #: 正在收尾的会话名（防止并发关闭重复执行销毁/持久化）。
        self._finalizing_sessions: set[str] = set()
        #: 是否已在执行退出流程（阻止重复 #exit 并发收尾）。
        self._exiting: bool = False

        # 状态窗口刷新是刷新循环的一个具名回调（§2.4）
        self.addRefreshCallback("session_status", self.refresh_session_status)
        # 概览刷新同属刷新循环（同 client.refresh_interval），只是没有 maker 门控
        self.addRefreshCallback("session_overview", self.refresh_session_overview)

        # 内存监控（进程级 tracemalloc）：脚本根目录用于把分配点归类为 [script]
        script_dirs = [Path.cwd()]
        files_root_dir = getattr(settings.fastapi, "files_root_dir", "")
        if files_root_dir:
            script_dirs.append(Path(files_root_dir))
        self.memory = MemoryMonitor(
            frames=settings.memory.frames,
            script_dirs=script_dirs,
        )
        if settings.memory.enabled:
            self.memory.start()

        # 常驻轻量资源采样（CPU% / RSS），由应用 lifespan 启停，不依赖刷新周期
        self.resources = ResourceSampler(publish=self._publish_resource_sample)

        self.load_plugins()

    def activate_session(self, name):
        """激活指定会话。"""
        if name in self.sessions:
            self.current_session = self.sessions[name]
        return

    def set_status(self, msg: str) -> None:
        """状态栏提示（无 UI 期：落 ``self._status`` + 记日志）。"""
        self._status = msg
        self.log.info("status: %s", msg)

    def create_background_task(self, coro):
            "创建后台任务。后台任务在应用退出前，必须全部等待其完成，用于清理和释放对象、资源。"
            loop = asyncio.get_running_loop()
            task = loop.create_task(coro)
            try:
                task.add_done_callback(self._background_tasks.discard)
                self._background_tasks.add(task)
            except Exception as e:
                logging.exception(t("pymud.create.background.task.error"), error=str(e))
    
            return task
    def create_task(self, coro, *args, name=None) -> asyncio.Task:
        loop = asyncio.get_running_loop()
        task = loop.create_task(coro)
        try:
            task.add_done_callback(self._background_tasks.discard)
            self._background_tasks.add(task)
        except Exception as e:
            logging.exception(t("pymud.create.task.error"), error=str(e))
        return task

    
    async def onSystemTimerTick(self):
        while True:
            await asyncio.sleep(1)
            asyncio.create_task(self.is_tmux_background())
            self.app.invalidate()

            # Create a copy of values to avoid RuntimeError when dict is modified during iteration
            for callback in list(self._onTimerCallbacks.values()):
                if callable(callback):
                    callback()

    async def _persistent_timer_tick(self):
        """持久化运行的定时器任务，确保即使发生错误也会重启"""
        while True:
            try:
                await self.onSystemTimerTick()
            except Exception as e:
                # 记录错误但继续运行
                self.log.exception(t("pymud.system.timer.tick.error"), error=str(e))
                # 短暂延迟后重启定时器
                await asyncio.sleep(0.5)

    def addTimerTickCallback(self, name, func):
        "注册一个系统定时器回调，每1s触发一次。指定name为回调函数关键字，func为回调函数。"
        if callable(func):
            self._onTimerCallbacks[name] = func

    def removeTimerTickCallback(self, name):
        "从系统定时器回调中移除一个回调函数。指定name为回调函数关键字。"
        if name in self._onTimerCallbacks.keys():
            self._onTimerCallbacks.pop(name)

    def getTempDir(self) -> Path:
        tempDir = Path(self.settings.fastapi.files_root_dir) / "tmp"
        if not tempDir.exists():
            tempDir.mkdir(parents=True, exist_ok=True)
        return tempDir

    def getTempFile(self, filename: str | None = None) -> Path:
        """获取临时文件路径；若指定 filename，则返回该文件的完整路径。"""
        temp_dir = self.getTempDir()
        if filename:
            return temp_dir / filename
        else:
            temp_filename = f"{datetime.now().isoformat().replace(':', '_')}.tmp"
            return temp_dir / temp_filename

    def addRefreshCallback(self, name, func):
        "注册一个刷新回调，按 client.refresh_interval（毫秒）周期触发。指定name为回调函数关键字，func为回调函数。"
        if callable(func):
            self._refreshCallbacks[name] = func

    def removeRefreshCallback(self, name):
        "从刷新回调中移除一个回调函数。指定name为回调函数关键字。"
        self._refreshCallbacks.pop(name, None)

    async def onRefreshTick(self):
        """刷新节拍：遍历已注册的刷新回调（单个回调异常不影响其余回调）。"""
        for callback in list(self._refreshCallbacks.values()):
            if callable(callback):
                try:
                    callback()
                except Exception as e:
                    self.log.exception(t("pymud.refresh.tick.error", error=str(e)))

    async def _persistent_refresh_tick(self):
        """刷新循环：按 client.refresh_interval 毫秒周期触发刷新回调；出错也不退出。"""
        while True:
            try:
                interval = self.settings.client.refresh_interval
                if interval <= 0:
                    # 关闭刷新推送：空转等待，不触发任何回调
                    await asyncio.sleep(1)
                    continue
                await asyncio.sleep(interval / 1000)
                await self.onRefreshTick()
            except Exception as e:
                # 记录错误但继续运行
                self.log.exception(t("pymud.refresh.tick.error", error=str(e)))
                # 短暂延迟后重启
                await asyncio.sleep(0.5)

    def start_refresh_loop(self) -> None:
        """启动刷新循环（幂等；必须在事件循环内调用）。"""
        # 启动插件
        try:
            for plugins in self._plugins.values():
                if isinstance(plugins, Plugins):
                    plugins.onAppInit(self)
            
        except Exception as e:
            self.log.error(t("plugins.start.error", error = repr(e)))
        
        if self._refresh_task is not None:
            return
        self._refresh_task = self.create_background_task(self._persistent_refresh_tick())

    async def finalize_all_sessions(self) -> None:
        """应用关停：对所有仍存在的会话统一走 ``_finalize_close`` 收尾。

        并行收尾以避免多会话时逐个等待断开超过 ``lifecycle_timeout``；
        单个会话失败不影响其余会话。
        """
        sessions = list(self.sessions.values())
        if not sessions:
            return
        results = await asyncio.gather(
            *(self._finalize_close(session) for session in sessions),
            return_exceptions=True,
        )
        for session, result in zip(sessions, results):
            if isinstance(result, BaseException):
                self.log.error(
                    "关闭会话收尾失败（会话 %s）：%r",
                    getattr(session, "name", "?"),
                    result,
                )

    async def close_all_persistence(self) -> None:
        """兼容旧入口：应用关停时统一收尾全部会话（含持久化冲刷）。"""
        await self.finalize_all_sessions()

    async def _publish_resource_sample(self, sample: ResourceSample) -> None:
        """把一次进程资源采样通过下行端口广播给全部前端。"""
        await self._publisher.publish_resource_usage(
            rss_bytes=sample.rss_bytes,
            cpu_percent=sample.cpu_percent,
            cpu_count=sample.cpu_count,
            sampled_at=sample.sampled_at,
        )

    def start_resource_sampler(self) -> None:
        """启动常驻进程资源采样（幂等；必须在事件循环内调用）。"""
        self.resources.start()

    async def stop_resource_sampler(self) -> None:
        """停止常驻进程资源采样（幂等）。"""
        await self.resources.stop()

    async def stop_refresh_loop(self) -> None:
        """停止刷新循环（幂等）。"""
        # 停止插件
        try:
            for plugins in self._plugins.values():
                if isinstance(plugins, Plugins):
                    plugins.onAppDestroy(self)
            
        except Exception as e:
            self.log.error(t("plugins.start.error", error = repr(e)))

        task = self._refresh_task
        self._refresh_task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    def refresh_session_status(self) -> None:
        """状态刷新：逐会话重算状态面板，内容变化时推送给该会话的订阅者。

        门控（§10.1）：
        - 没有配置任何状态生成器 → 跳过；
        - 没有订阅者 → 跳过；
        - 生成器抛异常 / 返回非法结构 → ``status_payload`` 内部记日志并返回 None，
          跳过该会话，不影响其余会话与循环。
        """
        for session in list(self.sessions.values()):
            try:
                if not session.has_status_generators:
                    continue
                if self._publisher.subscriber_count(session.name) == 0:
                    continue
                payload = session.status_update()
                if payload is None:
                    continue
                event = LazyMudEvent(
                    EventType.SESSION_DATA,
                    lambda payload=payload: json.dumps({"session.status": payload}),
                )
                self._publisher.publish_event(session.name, event)
            except Exception as e:
                self.log.exception(
                    t(
                        "pymud.session.status.refresh.error",
                        session=session.name,
                        error=str(e),
                    )
                )

    def refresh_session_overview(self) -> None:
        """概览刷新：逐会话重算概览，内容变化时推送给该会话的订阅者。

        门控与状态窗口的差异：
        - **没有 maker 门控**——默认值 ``{"ID", "CONNECTED"}`` 就是可推内容；
        - 没有订阅者 → 跳过；
        - maker 抛异常 / 返回非 dict → ``overview_payload`` 内部记日志并返回 None，
          跳过该会话，不影响其余会话与循环。
        """
        for session in list(self.sessions.values()):
            try:
                if self._publisher.subscriber_count(session.name) == 0:
                    continue
                payload = session.overview_update()
                if payload is None:
                    continue
                event = LazyMudEvent(
                    EventType.SESSION_DATA,
                    lambda payload=payload: json.dumps({"session.overview": payload}),
                )
                self._publisher.publish_event(session.name, event)
            except Exception as e:
                self.log.exception(
                    t(
                        "pymud.session.overview.refresh.error",
                        session=session.name,
                        error=str(e),
                    )
                )

    def _session_state(self) -> SessionStateList:
        """构造当前会话状态快照。

        ws 层不认识 core 的 ``Session`` 对象——下行帧只带状态快照，
        换算留在这里，依赖方向因此固定为 core → 端口 ← ws。
        """
        return SessionStateList.model_validate(
            [
                SessionState(
                    name=session.name,
                    connected=session.connected,
                    ignore=bool(getattr(session, "ignore", False)),
                )
                for session in self.sessions.values()
            ]
        )

    def publish_sessions_state(self) -> None:
        """异步广播当前会话状态快照（connected / ignore 变化后调用）。"""
        try:
            self.create_task(self._publisher.publish_sessions(self._session_state()))
        except RuntimeError:
            # 无运行中事件循环（纯单元构造）时忽略
            return

    _CLIENT_RUNTIME_SETTING_KEYS = frozenset({"verbatim"})

    def set_client_runtime_setting(self, key: str, value: Any) -> bool:
        """修改 L2 运行时全局客户端开关（白名单键 + 严格布尔值）。

        成功返回 True；未知键或类型非法返回 False 且不改动当前值。

        开关先写内存、再尝试落盘：落盘端口由 app 层注入（缺省不落盘）。
        **落盘失败不回滚内存态**——用户点击后的状态必须立刻可用，
        配置文件写不进去（如只读文件系统）只记日志。
        """
        if key not in self._CLIENT_RUNTIME_SETTING_KEYS:
            return False
        if not isinstance(value, bool):
            return False
        try:
            setattr(self.settings.client, key, value)
        except Exception:  # noqa: BLE001 - pydantic 校验失败保持原值
            return False

        writer = self._client_setting_writer
        if writer is not None:
            try:
                writer(key, value)
            except Exception:  # noqa: BLE001 - 落盘失败不影响内存态开关
                self.log.exception("运行时客户端开关落盘失败：client.%s", key)
        return True

    def create_session(self, context: SessionContext) -> "Session":
        if context.name not in self.sessions.keys():

            persistence = None
            if self._persistence_factory is not None:
                try:
                    persistence = self._persistence_factory(context)
                except Exception:  # noqa: BLE001 - 持久化初始化失败不阻断建会话
                    self.log.exception(
                        t("pymud.persistence.error.unknown")
                        + f" (session={context.name})"
                    )
                    persistence = None
            session = Session(
                self, context, publisher=self._publisher, persistence=persistence
            )
            self.sessions[context.name] = session

            for plugin in self._plugins.values():
                if isinstance(plugin, Plugins):
                    plugin.onSessionCreate(session)

        else:
            session = self.sessions[context.name]

        self.create_task(self._publisher.publish_sessions(self._session_state()))

        return session

    async def confirm_close(
        self, sessions: list[str], action: str = "close", timeout: float = 30.0
    ) -> bool:
        """请求前端确认关闭；首个答复生效，广播异常或超时则放行。"""
        request_id = uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self._close_confirmations[request_id] = future
        try:
            try:
                await self._publisher.publish_close_request(request_id, action, sessions)
            except Exception:
                self.log.exception("广播关闭确认请求失败，直接放行")
                return True
            try:
                return await asyncio.wait_for(future, timeout)
            except asyncio.TimeoutError:
                return True
        finally:
            self._close_confirmations.pop(request_id, None)

    def resolve_close_confirmation(self, request_id: str, confirmed: bool) -> bool:
        """唤醒关闭确认等待者；迟到、重复或已取消的答复忽略。"""
        future = self._close_confirmations.get(request_id)
        if future is None or future.done():
            return False
        future.set_result(confirmed)
        return True

    async def _shutdown_session_connection(self, session) -> None:
        """收尾前主动断开指定会话的 MUD 连接（有界等待，避免 10 秒轮询）。"""
        if not getattr(session, "connected", False):
            return

        if isinstance(session, Session):
            session.close_connection()
        else:
            # 测试替身可能只实现 disconnect()
            session.disconnect()

        loop = asyncio.get_running_loop()
        deadline = loop.time() + 1.0
        while getattr(session, "connected", False) and loop.time() < deadline:
            await asyncio.sleep(0.05)

        if getattr(session, "connected", False):
            callback = getattr(session, "onDisconnected", None)
            if callable(callback):
                try:
                    callback(None)
                except Exception:  # noqa: BLE001 - 强制收尾失败不阻断清理
                    self.log.exception(
                        "强制触发断开回调失败（会话 %s）",
                        getattr(session, "name", "?"),
                    )

    async def _finalize_close(self, session) -> None:
        """关闭会话的统一收尾路径（#close / REST DELETE / #exit / 应用关停共用）。"""
        name = getattr(session, "name", None)
        if name in self._finalizing_sessions:
            return
        self._finalizing_sessions.add(name)
        try:
            if isinstance(session, Session):
                # 收尾期由本方法统一保存变量，onDisconnected 不再重复触发自动保存
                session._closing = True

            try:
                await self._shutdown_session_connection(session)
            except Exception:  # noqa: BLE001 - 断开失败仍继续收尾
                self.log.exception("断开会话连接失败（会话 %s）", name)

            # 变量快照在插件销毁 / 清理之前落一次（按 client.var_autosave 门控）
            if isinstance(session, Session):
                try:
                    session.autosave_variables()
                    session._closing_saved = True
                except Exception:  # noqa: BLE001
                    self.log.exception("保存会话变量快照失败（会话 %s）", name)

            for plugin in list(self._plugins.values()):
                if isinstance(plugin, Plugins):
                    try:
                        plugin.onSessionDestroy(session)
                    except Exception:  # noqa: BLE001 - 插件异常不阻断收尾
                        self.log.exception(
                            "插件会话销毁回调失败（会话 %s，插件 %s）",
                            name,
                            getattr(plugin, "name", "?"),
                        )

            for method_name in ("closeLoggers", "clean", "destroy"):
                method = getattr(session, method_name, None)
                if callable(method):
                    try:
                        method()
                    except Exception:  # noqa: BLE001
                        self.log.exception(
                            "会话收尾步骤 %s 失败（会话 %s）", method_name, name
                        )
        finally:
            # 冲刷并关闭持久化端口（无论 var_autosave 与否都必须执行）
            close_persistence = getattr(session, "close_persistence", None)
            if callable(close_persistence):
                try:
                    await close_persistence()
                except Exception:  # noqa: BLE001
                    self.log.exception("关闭会话持久化失败（会话 %s）", name)

            self.sessions.pop(name, None)
            self._finalizing_sessions.discard(name)

            try:
                await self._publisher.publish_sessions(self._session_state())
            except Exception:  # noqa: BLE001 - 关停期广播失败不阻断
                self.log.exception("广播会话状态失败（会话 %s）", name)

            if len(self.sessions.keys()) > 0:
                new_sess = list(self.sessions.keys())[0]
                self.activate_session(new_sess)
            else:
                self.current_session = None

            import gc
            gc.collect()

    async def close_session_now(self, name: str) -> bool:
        """立即关闭指定会话（REST DELETE 用）：不弹确认，收尾与 WS #close 一致。

        :return: 会话存在并已完成关闭返回 True；会话不存在返回 False。
        """
        session = self.sessions.get(name)
        if session is None:
            return False
        await self._finalize_close(session)
        return True

    def close_session(self, name=None, prompt=True):
        "关闭当前会话。若当前会话处于连接状态，将弹出对话框以确认。"

        async def coroutine(session):
            if not session:
                return
            if session.connected and prompt:
                ok = await self.confirm_close([session.name], "close")
                if not ok:
                    session.warning(t("session.close.cancelled", session=session.name))
                    return
            await self._finalize_close(session)

        if name is None:
            session = self.current_session
        elif name in self.sessions.keys():
            session = self.sessions[name]
        else:
            session = None
            msg = t("pymud.session.not.exists", session = name)
            self.log.warning(msg)

            if self.current_session:
                self.current_session.warning(msg)

        asyncio.ensure_future(coroutine(session))  # type: ignore

    def act_exit(self):
        """退出应用：一次确认所有已连接会话，然后统一收尾全部会话并请求优雅关停。"""
        if self._exiting:
            return
        self._exiting = True

        async def coroutine():
            try:
                con_sessions = [
                    session.name
                    for session in list(self.sessions.values())
                    if getattr(session, "connected", False)
                ]

                if con_sessions:
                    ok = await self.confirm_close(con_sessions, "exit")
                    if not ok:
                        for ss_name in con_sessions:
                            session = self.sessions.get(ss_name)
                            if session is not None:
                                session.warning(
                                    t("session.exit.cancelled", session=ss_name)
                                )
                        self._exiting = False
                        return

                # 所有内存会话（含已断开但仍存在的）统一走 _finalize_close
                await self.finalize_all_sessions()

                request_shutdown = getattr(self.fastapi, "request_shutdown", None)
                if callable(request_shutdown):
                    request_shutdown()
                else:
                    # 兼容旧测试替身 / 外部调用方
                    legacy_shutdown = getattr(self.fastapi, "shutdown", None)
                    if callable(legacy_shutdown):
                        legacy_shutdown()
            except Exception:
                self.log.exception("退出应用收尾失败")
                self._exiting = False

        asyncio.ensure_future(coroutine())


    def create_session_from_config(self, group: str, name: str, addr: Optional[SessionCreateModelBase] = None) -> Optional["Session"]:
        """按预设配置创建会话。

        :param group: 预设组名（``Settings.sessions`` 的键）
        :param name: 预设的角色名（``Settings.sessions[group].chars`` 的键）
        :param addr: **地址参数**（出口地址 / 代理）。世界菜单点四级网络项建会话时
            必须带 —— 选中的 ``local_addr`` / ``proxy`` 就靠它落到会话上；
            缺省（None）时用默认值（``address_index=-1``、不指定地址、不走代理）。
        """
        sessions = self.settings.sessions
        if (group in sessions.keys()) and (name in sessions[group].chars.keys()):
            default_scripts = sessions[group].default_script
            if default_scripts is None:
                default_scripts = []
            elif isinstance(default_scripts, str):
                default_scripts = [default_scripts]
            username, password, scripts = sessions[group].chars[name]
            if scripts is None:
                scripts = []
            elif isinstance(scripts, str):
                scripts = [scripts]

            scripts = default_scripts + scripts
            server = sessions[group]
            client = self.settings.client
            address = addr or SessionCreateModelBase()
            context = SessionContext(
                name = name,
                username = username,
                password = password,
                scripts = scripts,
                server = server,
                terminal = self.settings.terminal,
                client = client,
                address = address
                )

            return self.create_session(context)

        return None


    def create_session_from_param(self, name: str, host: str, port: int, encoding: str, encoding_errors: str, address_index: int, local_addr: Optional[str], proxy: Optional[str]) -> Optional["Session"]:
        server = MudServerSettings(host = host, port = port, encoding = encoding, encoding_errors = encoding_errors)
        client = self.settings.client
        address = SessionCreateModelBase(address_index = address_index, local_addr = local_addr, proxy = proxy)
        context = SessionContext(
            name = name,
            server = server,
            terminal = self.settings.terminal,
            client = client,
            address = address
        )
        return self.create_session(context)

    # def _quickHandleSession(self, group, name, local_addr: Optional[str] = None, proxy: Optional[str] = None):
    #     """
    #     根据指定的组名和会话角色名，从Settings内容，创建一个会话
    #     """
    #     handled = False
    #     if name in self.sessions.keys():
    #         self.activate_session(name)
    #         handled = True

    #     else:
    #         site = Settings.sessions[group]
    #         if name in site["chars"].keys():
    #             host = site["host"]
    #             port = site["port"]
    #             encoding = site["encoding"]
    #             autologin = site["autologin"]
    #             default_script = site["default_script"]

    #             def_scripts = list()
    #             if isinstance(default_script, str):
    #                 def_scripts.extend(default_script.split(","))
    #             elif isinstance(default_script, (list, tuple)):
    #                 def_scripts.extend(default_script)

    #             charinfo = site["chars"][name]

    #             after_connect = autologin.format(charinfo[0], charinfo[1])
    #             sess_scripts = list()
    #             sess_scripts.extend(def_scripts)

    #             if len(charinfo) == 3:
    #                 session_script = charinfo[2]
    #                 if session_script:
    #                     if isinstance(session_script, str):
    #                         sess_scripts.extend(session_script.split(","))
    #                     elif isinstance(session_script, (list, tuple)):
    #                         sess_scripts.extend(session_script)

    #             self.create_session(
    #                 name, host, port, encoding, after_connect, sess_scripts, charinfo[0],
    #                 local_addr=local_addr,
    #                 proxy=proxy,
    #             )
    #             handled = True

    #     return handled

    def handle_session(self, *args, reporter=None):
        """
        嵌入命令 #session 的执行函数，创建一个远程连接会话。
        该函数不应该在代码中直接调用。

        使用:
            - #session {name} {host} {port} {encoding} [>>#IP-preset|@proxy-preset|ip-address|proxy-address}
            - 当不指定 Encoding: 时, 默认使用utf-8编码
            - 可以直接使用 #{名称} 切换会话和操作会话命令
            - 可以在参数最后增加以 >> 开头的IP预设或代理预设，来指定会话的本地IP地址或代理服务器，使用方法同 #connect 命令。唯一差异是，#session 命令创建的网络配置一定会被保存到会话配置中。
            - #session {group}.{name}
            - 相当于直接点击菜单{group}下的{name}菜单来创建会话. 当该会话已存在时，切换到该会话

        地址选择（>> 之后的部分）：
            - #0: 不指定出口（直连本机默认网络）
            - #N: 第 N 个本地 IP 预设（**从 1 开始**，预设列表与世界菜单看到的一致）
            - @proxy-preset: 代理预设（Settings.network.proxies 的键 = 显示名）
            - ip-address: 直接指定的出口 IP
            - proxy-address: 直接指定的代理地址（如 socks5://127.0.0.1:1080）
            选择串非法时报错并**放弃建会话**——不会静默连到默认出口。

        参数:
            :name: 会话名称
            :host: 服务器域名或IP地址
            :port: 端口号
            :encoding: 编码格式，不指定时默认为 utf8

            :group: 组名, 即配置文件中, sessions 字段下的某个关键字
            :name: 会话快捷名称, 上述 group 关键字下的 chars 字段中的某个关键字

        示例:
            ``#session {名称} {宿主机} {端口} {编码}``
                创建一个远程连接会话，使用指定编码格式连接到远程宿主机的指定端口并保存为 {名称} 。其中，编码可以省略，此时使用Settings.server["default_encoding"]的值，默认为utf8
            ``#session newstart mud.pkuxkx.net 8080 GBK``
                使用GBK编码连接到mud.pkuxkx.net的8080端口，并将该会话命名为newstart
            ``#session newstart mud.pkuxkx.net 8081``
                使用UTF8编码连接到mud.pkuxkx.net的8081端口，并将该会话命名为newstart
            ``#newstart``
                将名称为newstart的会话切换为当前会话
            ``#newstart give miui gold``
                使名称为newstart的会话执行give miui gold指令，但不切换到该会话

            ``#session pkuxkx.newstart``
                通过指定快捷配置创建会话，相当于点击 世界->pkuxkx->newstart 菜单创建会话。

            ``#session pkuxkx.newstart >>socks5://localhost:1080``
                使用socks5://localhost:1080作为代理服务器，以及快捷配置 pkuxkx.newstart 创建会话。

            ``#session newstart mud.pkuxkx.net 8081 >>#1``
                用第 1 个本地 IP 预设作为出口地址创建会话。

        相关命令:
            - #connect
            - #close
            - #exit

        :param reporter: 错误接收方（有会话时把错误报进终端）；缺省只记日志。
        """

        params = list(args)
        address = AddressSelection()

        # 地址选择：末段以 >> 开头的一段（#IP-preset | @proxy-preset | ip | proxy）。
        # 序号是 **1 基**（#1 = 第一个本地 IP 预设，#0 = 不指定出口）。
        if len(params) > 1 and params[-1].startswith(">>"):
            selector = params[-1][2:]
            params = params[:-1]
            try:
                address = Helper.parseAddressSelector(selector, self.settings.network)
            except AddressSelectorError as exc:
                # 选择串非法 → 报错并**放弃建会话**（不能静默连到默认出口）
                self._report_error(address_error_message("#session", exc), reporter)
                return

        if len(params) == 1:
            host_session = params[0]
            if "." in host_session:
                group, name = host_session.split(".", 1)
                session = self.create_session_from_config(group, name, SessionCreateModelBase(
                    address_index=address.address_index,
                    local_addr=address.local_addr,
                    proxy=address.proxy,
                ))
                if session is None:
                    self._report_error(t("session.command.error"), reporter)

            else:
                self._report_error(t("session.command.error"), reporter)

        elif len(params) >= 3:
            session_name = params[0]
            session_host = params[1]
            try:
                session_port = int(params[2])
            except ValueError:
                self._report_error(t("session.command.error"), reporter)
                return
            if len(params) == 4:
                session_encoding = params[3]
            else:
                session_encoding = self.settings.default.encoding

            session = self.create_session_from_param(
                session_name,
                session_host,
                session_port,
                session_encoding,
                self.settings.default.encoding_errors,
                address.address_index,
                address.local_addr,
                address.proxy,
            )
            if session is None:
                self._report_error(t("session.command.error"), reporter)

        else:
            self._report_error(t("session.command.error"), reporter)

    def _report_error(self, message: str, reporter=None) -> None:
        """把命令错误报给用户。

        有会话（``reporter``）就进终端——用户能看见自己敲的命令没生效；
        没有会话就只记日志（应用级命令也可能没有会话上下文）。
        """
        if reporter is not None:
            try:
                reporter.error(message)
                return
            except Exception:  # noqa: BLE001 - 报告失败不能连带崩掉命令
                logging.getLogger(__name__).exception("报告命令错误失败")
        logging.warning(message)

    def execute_command(
        self,
        text: str,
        session: Optional[str] = None,
        *,
        source: Optional[str] = None,
    ):
        """ 
        把命令交给指定会话；未知会话不产生异常。
        session 为目标会话名，缺省用当前会话。
        source 区分输入来源：仅 ``command_line``（命令行输入框回车）在
        ``client.verbatim`` 开启时原样透传；其它来源 / 脚本调用走正常解析。
        """
        cmd_line = text
        target = self.sessions.get(session)
        # target = session if session is not None else self.current_session
        # Settings 的分段字段（client 等）是 pydantic 实例字段，必须走实例取，
        # 类上取会 AttributeError；文案统一用框架的 t()（Settings.gettext 已不存在）
        client = self.settings.client
        verbatim_input = source == "command_line" and client.verbatim

        # 命令行 verbatim：先于全部系统命令判断，所有 # 命令与特殊符号原样发往服务器
        if verbatim_input and target is not None and cmd_line:
            target.last_command = cmd_line
            target.writeline(cmd_line)

        # #session、#exit命令不在意是否有会话
        elif cmd_line.startswith("#session"):
            cmd_tuple = cmd_line[1:].split()
            # reporter = 命令来自哪个会话：出错的提示要回到那个会话的终端
            self.handle_session(*cmd_tuple[1:], reporter=target)

        elif cmd_line == "#exit":
            self.act_exit()

        elif len(cmd_line) > 1 and cmd_line[1:] in self.sessions.keys():
            # 以#开头的会话名称，切换到该会话
            self.activate_session(cmd_line[1:])

        # 在会话下处理命令
        elif target:
            # 空白回车直接向服务器发送回车
            if len(cmd_line) == 0:
                target.writeline("")
            
            # 以noparser开头时，直接发送命令
            elif cmd_line.startswith(client.noparser):
                target.last_command = cmd_line[1:]
                target.writeline(cmd_line[1:])

            else:
                # 系统命令（默认#开头）不保存为上次命令
                if not cmd_line.startswith(client.appcmdflag):
                    target.last_command = cmd_line

                try:
                    cb = CodeBlock(cmd_line)
                    cb.execute(target)
                except Exception as e:  # noqa: BLE001 - 解析失败转告警 + 回退发送
                    # 必须传 str：InfoMessage.message 是 str 字段，传异常对象会被
                    # pydantic 拒绝（ValidationError），反而吞掉下面的回退发送。
                    target.warning(str(e))
                    try:
                        target.exec_command(cmd_line)
                    except Exception:  # noqa: BLE001 - 回退再失败也不能打断调用方（WS 连接）
                        self.log.exception("命令回退发送失败：%s", cmd_line)

        # 在LOG模式下处理命令，此时特殊支处理的仅 #close 命令，其他命令时，提示无会话
        elif self.showLog:
            if cmd_line == "#close":
                self.close_session(None, True)
            else:
                logging.warning(t("command.with.no.session"))
                #self.set_status(t("session.empty"))

        # 应该没有需要处理的了，仅提示无会话
        else:
            logging.warning(t("command.with.no.session"))
            #self.set_status(t("session.empty"))


    @property
    def globals(self):
        """
        全局变量，快捷点访问器
        用于替代get_globals与set_globals函数的调用
        """
        return self._globals

    @property
    def event_bus(self) -> EventBus:
        """应用级事件总线（只读）。

        进程内的事件分发通道：会话变量的变化事实（``VarChangedEvent``）与
        条件命中（``ConditionMatchedEvent``）都经它发布。
        """
        return self._event_bus

    def get_globals(self, name, default=None):
        """
        获取PYMUD全局变量

        :param name: 全局变量名称
        :param default: 当全局变量不存在时的返回值
        """
        if name in self._globals.keys():
            return self._globals[name]
        else:
            return default

    def set_globals(self, name, value):
        """
        设置PYMUD全局变量

        :param name: 全局变量名称
        :param value: 全局变量值。值可以为任何类型。
        """
        self._globals[name] = value

    def del_globals(self, name):
        """
        移除一个PYMUD全局变量
        移除全局变量是从字典中删除该变量，而不是将其设置为None

        :param name: 全局变量名称
        """
        if name in self._globals.keys():
            self._globals.pop(name)

    @property
    def plugins(self):
        "所有已加载的插件列表，快捷点访问器"
        return self._plugins

    #####################################
    # plugins 处理
    #####################################
    def load_plugins(self):
        "加载插件。将加载pymud包的plugins目录下插件，以及当前目录的plugins目录下插件"
        # 首先加载系统目录下的插件
        current_dir = os.path.dirname(__file__)
        plugins_dir = os.path.join(current_dir, "plugins")
        if os.path.exists(plugins_dir):
            for file in os.listdir(plugins_dir):
                if file.endswith(".py"):
                    try:
                        file_path = os.path.join(plugins_dir, file)
                        plugin = Plugins(file, file_path)
                        self._plugins[plugin.name] = plugin
                    except Exception as e:
                        self.log.exception(
                            t("plugins.file.load.error", file = file, ex = e)
                        )

        # 然后加载当前目录下的插件
        current_dir = os.path.abspath(".")
        plugins_dir = os.path.join(current_dir, "plugins")
        if os.path.exists(plugins_dir):
            for file in os.listdir(plugins_dir):
                if file.endswith(".py"):
                    try:
                        file_path = os.path.join(plugins_dir, file)
                        plugin = Plugins(file, file_path)
                        self._plugins[plugin.name] = plugin
                    except Exception as e:
                        self.log.exception(
                            t("plugins.file.load.error", file = file, ex = e)
                        )

    def reload_plugin(self, plugin: Plugins):
        "重新加载指定插件"
        for session in self.sessions.values():
            plugin.onSessionDestroy(session)

        plugin.reload()
        plugin.onAppInit(self)

        for session in self.sessions.values():
            plugin.onSessionCreate(session)

    def invalidate(self):
        # 为兼容性保留函数接口
        pass

