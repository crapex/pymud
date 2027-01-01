from __future__ import annotations

import mimetypes
from typing import TYPE_CHECKING, Callable, List, Dict, Union, Optional

import asyncio
import dataclasses
import datetime
import inspect
import logging
import math
import os
import re
import json
import sysconfig
import time
from collections import OrderedDict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Type, Union
from aiohttp import ClientSession, TCPConnector
from aiohttp_socks import ProxyConnector
from urllib.parse import urlparse, unquote
from contextlib import AsyncExitStack
import base64
from uuid import uuid4

from pymud.constants import MESSAGE_TEXT_MAX_BYTES
from pymud.models.trace import Trace, TraceHistory, TriggeredInfo

from pymud.core.decorators import exception
from pymud.extras import DotDict, RingBuffer
from pymud.extras.observable import ObservableDict, VarChangedEvent
from pymud.core.modules import ModuleInfo, Plugins
from pymud.core.logger import Logger
from pymud.core.registry import WatcherRegistry
from pymud.core.ports import SessionEventPublisher, SessionPersistencePort
from pymud.core.helper import AddressSelectorError, Helper, address_error_message
from pymud.i18n import t

if TYPE_CHECKING:
    # 只在类型层面引用 MUD 核心对象：core.pymud 运行时反向 import 本模块，
    # 这里必须走 TYPE_CHECKING，否则形成 core.session ↔ core.pymud 的导入环。
    from pymud.core.pymud import PyMudApp

from pymud.core import PLAIN_TEXT_REGX
from pymud.models import SessionContext, CompletionPredictorInput
from pymud.event import EventType, LazyMudEvent, MudEvent
from pymud.core.objects import (
    Alias,
    BaseObject,
    CodeBlock,
    CodeLine,
    Command,
    GMCPTrigger,
    SimpleAlias,
    SimpleTimer,
    SimpleTrigger,
    SimpleWatcher,
    Timer,
    Trigger,
    Watcher,
)
from pymud.core.protocol import AsyncSocks5MudClientProtocol, MudClientProtocol, Socks5Proxy

# 没窗口了，暂定默认宽度100
LINE_LENGTH = 120

logger = logging.getLogger("pymud.session")
logger_sys = logging.getLogger("pymud.Logger")


def _has_subscribers(publisher: Any, session_name: str) -> bool:
    """无订阅者短路：publisher 实现 subscriber_count 时才判断；简化替身视为有订阅者。"""
    counter = getattr(publisher, "subscriber_count", None)
    if callable(counter):
        return counter(session_name) > 0
    return True


def _emit_lazy_event(
    publisher: Any,
    session_name: str,
    event_type: EventType,
    raw_data_factory: Callable[[], str],
    *,
    seq: int = -1,
) -> None:
    """同步入队一条延迟序列化事件；无订阅者时连事件包装都不构造。"""
    if not _has_subscribers(publisher, session_name):
        return
    publisher.publish_event(
        session_name,
        LazyMudEvent(event_type, raw_data_factory, seq=seq),
    )


# --------------------------------------------------------------------------- #
# 状态面板（Status Panel v1）：layout/data 分离、增量推送与出参校验
# --------------------------------------------------------------------------- #

#: 状态面板协议版本（§5.2）：只随 layout 出现，描述布局契约版本。
STATUS_PROTOCOL_VERSION = 2

#: URL scheme 白名单（D10）：状态面板不得放宽，后端必须滤掉 javascript:/data:/file:。
_STATUS_ALLOWED_SCHEMES = {"http", "https"}

#: 允许声明 ``col`` 的可见 widget（§6.1 / §6.11）：break 与 spacer 不使用 col。
_STATUS_COL_TYPES = {"text", "progress", "link", "button", "list"}

#: panel 容器最大嵌套深度（§6.13 / §11.1）：超过则整份 layout 视为非法。
_STATUS_MAX_PANEL_DEPTH = 4


def _status_key(value: Any) -> str:
    """状态面板去重基线：稳定 JSON（键排序），结构等价即视为未变。"""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _status_thresholds_ok(item: dict[str, Any]) -> bool:
    """``thresholds`` 按 value 升序且严格递增、取值落在 [0,1)（§8.4 / §11.1）。"""
    thresholds = item.get("thresholds")
    if thresholds is None:
        return True
    if not isinstance(thresholds, list):
        return False
    last: Optional[float] = None
    for entry in thresholds:
        if not isinstance(entry, dict):
            return False
        value = entry.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        if not 0 <= value < 1:
            return False
        if last is not None and value <= last:
            return False
        last = value
    return True


def _status_link_ok(link: Any) -> bool:
    """链接对象是否合法：url 型的 scheme 必须是 http/https（D10）。

    ``url`` **只接受字面量**（§6.7）：绑定对象不是字面量 → 判为非法。
    """
    if not isinstance(link, dict):
        return False
    if link.get("kind") != "url":
        return True
    url = link.get("url")
    if not isinstance(url, str):
        return False
    scheme = url.split(":", 1)[0].lower() if ":" in url else ""
    return scheme in _STATUS_ALLOWED_SCHEMES


def _status_filter_links(layout: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """滤掉非法 URL 的链接（D10）：link/button 整条丢弃，其它类型只摘掉 link 字段。

    递归进 list 的子项模板（§6.9）：模板里的链接同样要过白名单。
    """
    kept: list[dict[str, Any]] = []
    for item in layout:
        typ = item.get("type")
        if typ == "list":
            kept.append({**item, "item": _status_filter_links(item.get("item") or [])})
            continue
        if typ == "panel":
            children = []
            for child in item.get("children") or []:
                if not isinstance(child, dict):
                    continue
                children.append({
                    **child,
                    "layout": _status_filter_links(child.get("layout") or []),
                })
            kept.append({**item, "children": children})
            continue
        link = item.get("link")
        if isinstance(link, dict) and not _status_link_ok(link):
            logger.warning("状态面板链接的 URL scheme 非法，已丢弃：%s", link.get("url"))
            if item.get("type") in ("link", "button"):
                continue
            item = {k: v for k, v in item.items() if k != "link"}
        kept.append(item)
    return kept


def _status_bind_ok(field: Any) -> bool:
    """是否为合法绑定对象：``{"$bind": "<key>"}``（恰好这一个键，§5.5）。"""
    if not isinstance(field, dict):
        return False
    key = field.get("$bind")
    if not isinstance(key, str) or not key:
        return False
    return all(k == "$bind" for k in field)


def _status_list_template_ok(template: Any) -> bool:
    """list 的子项模板是否合法（§6.9 / §11.1）。

    - 必须是非空数组；
    - 每项必须是 dict；
    - 模板内**不得**再出现 list（作用域只有一层，禁止嵌套）；
    - 模板内的 id 在模板内互不相同。
    """
    if not isinstance(template, list) or not template:
        return False
    ids: set[str] = set()
    for entry in template:
        if not isinstance(entry, dict):
            return False
        if entry.get("type") in ("list", "panel"):
            return False
        entry_id = entry.get("id")
        if entry_id is not None:
            if not isinstance(entry_id, str) or entry_id in ids:
                return False
            ids.add(entry_id)
    return True


def _status_col_ok(col: Any) -> bool:
    """``col`` 是否合法（§6.11）：1-based 正整数的静态值（不支持绑定，bool 不算整数）。"""
    if isinstance(col, bool) or not isinstance(col, int):
        return False
    return col >= 1


def _status_strip_col(item: dict[str, Any], reason: str) -> dict[str, Any]:
    """剔除非法 ``col``：widget 本身保留（照常参与渲染），只丢掉对齐锚点。"""
    logger.warning("状态面板 widget 的 col 非法（%s），已剔除该字段：%r", reason, item.get("col"))
    return {k: v for k, v in item.items() if k != "col"}


def _status_filter_cols(layout: list[dict[str, Any]], in_template: bool = False) -> list[dict[str, Any]]:
    """按 §6.11 / §11.1 剔除非法 ``col``。

    - 顶层：只有可见 widget（text / progress / link / button / list）能声明 ``col``，
      且必须是 1-based 正整数；
    - list 子项模板内：**禁止**声明 ``col``（模板渲染多份，列位无意义）。

    非法只丢 ``col`` 字段，**不作废整份 layout** —— 语义是"该 widget 不参与对齐"，
    不是"整块面板不更新"。

    后端不做 widget ``type`` 白名单（未知类型由前端留占位标记，§12.7），因此未知类型上的
    ``col`` 也会被剔除；新增 widget 类型时需同步 ``_STATUS_COL_TYPES``。
    """
    kept: list[dict[str, Any]] = []
    for item in layout:
        new_item = item
        if "col" in item:
            if in_template:
                new_item = _status_strip_col(item, "list 子项模板内禁止声明 col")
            elif item.get("type") not in _STATUS_COL_TYPES:
                new_item = _status_strip_col(item, f"{item.get('type')} 不支持 col")
            elif not _status_col_ok(item["col"]):
                new_item = _status_strip_col(item, "col 必须是 1-based 正整数")
        if item.get("type") == "list":
            new_item = {**new_item, "item": _status_filter_cols(item.get("item") or [], in_template=True)}
        if item.get("type") == "panel":
            children = []
            for child in item.get("children") or []:
                if not isinstance(child, dict):
                    continue
                children.append({
                    **child,
                    "layout": _status_filter_cols(child.get("layout") or [], in_template=False),
                })
            new_item = {**new_item, "children": children}
        kept.append(new_item)
    return kept


def _status_validate_items(layout: Any, *, depth: int) -> bool:
    """递归校验一份 layout（顶层或 panel 子栏，§6 / §11.1）。

    id 唯一性按作用域分别判定（§6.1）：顶层 layout、每个 panel 子栏 layout、
    list 子项模板各自内部唯一（跨作用域可同名）。
    """
    if not isinstance(layout, list):
        return False
    ids: set[str] = set()
    for item in layout:
        if not isinstance(item, dict):
            return False
        item_id = item.get("id")
        if item_id is not None:
            if not isinstance(item_id, str) or item_id in ids:
                return False
            ids.add(item_id)
        if not _status_thresholds_ok(item):
            return False
        typ = item.get("type")
        if typ == "list":
            if not _status_bind_ok(item.get("items")):
                return False
            if not _status_list_template_ok(item.get("item")):
                return False
        elif typ == "panel":
            if depth >= _STATUS_MAX_PANEL_DEPTH:
                return False
            children = item.get("children")
            if not isinstance(children, list) or not children:
                return False
            child_ids: set[str] = set()
            for child in children:
                if not isinstance(child, dict):
                    return False
                child_id = child.get("id")
                if child_id is not None:
                    if not isinstance(child_id, str) or not child_id or child_id in child_ids:
                        return False
                    child_ids.add(child_id)
                if not _status_validate_items(child.get("layout"), depth=depth + 1):
                    return False
    return True


def _status_validate_layout(layout: Any) -> Optional[list[dict[str, Any]]]:
    """校验 layout（§6 + §11.1）；不合法返回 None（调用方保留旧值、跳过本次推送）。

    id 唯一性按**两套作用域**分别判定（§6.1）：
    - 顶层 layout 的 id 互不相同（panel 子栏 / list 模板各有独立作用域）；
    - list 子项模板内的 id 只需在模板内唯一（同一模板会渲染多份）。
    """
    if not isinstance(layout, list):
        return None
    if not _status_validate_items(layout, depth=0):
        return None
    return _status_filter_cols(_status_filter_links(layout))


class HttpClient:
    def __init__(self, session: Session):
        self.session = session
        self._exit_stack = AsyncExitStack()
        self._client_session : ClientSession | None = None

    async def start(self):
        if self.session.context.address.proxy:
            conn = ProxyConnector.from_url(self.session.context.address.proxy)
        elif self.session.context.address.local_addr:
            conn = TCPConnector(local_addr=(self.session.context.address.local_addr, 0))
        else:
            conn = None

        self._client_session = await self._exit_stack.enter_async_context(ClientSession(connector=conn))

    async def close(self):
        if self._client_session:
            await self._client_session.close()

    async def retrieveWebpage(self, url: str):
        if not self._client_session:
            raise RuntimeError("Client session not initialized")
        async with self._client_session.get(url, headers = {"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache", "Pragma": "no-cache"}) as response:
            if response.status == 200:
                content = await response.text()
                return content
            else:
                self.session.warning(t("session.webpage.fetch_failed", url=url, status=response.status))
            
            return None

    async def retrieveWebImage(self, url: str):
        if not self._client_session:
            raise RuntimeError("Client session not initialized")
        async with self._client_session.get(url, headers = {"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache", "Pragma": "no-cache"}) as response:
            parsed_url = urlparse(url)
            filename = os.path.basename(unquote(parsed_url.path))
            if response.status == 200:
                content = await response.read()
                return content, filename
            else:
                self.session.warning(t("session.webimage.fetch_failed", url=url, status=response.status))

            return None, filename

    def imageToBase64(self, image_bytes: bytes, image_name: str) -> str:
        # 获取文件MIME类型
        mime_type, encoding = mimetypes.guess_type(image_name)
        # 默认为PNG格式如果无法识别min
        if not mime_type or not mime_type.startswith('image/'):
            mime_type = 'image/png'

        if not encoding:
            encoding = 'utf-8'
        # 添加MIME类型前缀
        
        img_data = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode(encoding)}"
        return img_data

class Session:
    """
    会话管理主对象，每一个角色的所有处理实现均在该类中实现。

    **Session对象由PyMudApp对象进行创建和管理，不需要手动创建。**

    :param app: 对应的PyMudApp对象
    :param context: 本会话关联的上下文
    :param loop: asyncio的消息循环队列
    :param kwargs: 关键字参数清单，当前支持的关键字 **scripts** : 需加载的脚本清单

    """

    _sys_commands = (
        "help",
        "exit",
        "close",
        "connect",  # 连接到服务器
        "disconnect",  # 从服务器断开连接
        "info",  # 输出蓝色info
        "warning",  # 输出黄色warning
        "error",  # 输出红色error
        "clear",  # 清除屏幕
        "test",  # 测试输出信息
        "wait",  # 等待指定毫秒数，与zmud使用相同
        "timer",  # 定时器
        "variable",  # 变量
        "alias",  # 别名
        "trigger",  # 触发器
        "watcher",  # 条件订阅
        "global",  # PyMUD跨session全局变量
        "command",  # 命令
        "task",  # 任务
        "modules",  # 模块清单
        "load",  # 加载模块
        "reload",  # 重新加载模块
        "unload",  # 卸载模块
        "reset",  # 复位并卸载所有脚本，清除所有内容（含变量?）
        "ignore",  # 忽略所有触发器
        "save",  # 将动态运行信息保存到磁盘
        "gmcp",  # GMCP协议信息
        "num",  # 重复多次指令
        "repeat",  # 重复上一行输入的指令
        "replace",  # 替代显示的行
        "gag",  # 不显示对应行
        "message",  # 用弹出式对话框显示消息
        "plugins",  # 插件
        "py",  # 直接执行python语句
        "all",  # 所有会话执行
        "log",  # 记录处置
        "memory",  # 内存使用情况
        "persist",  # 会话持久化开关
    )

    _commands_alias = {
        "ali": "alias",
        "cmd": "command",
        "ti": "timer",
        "tri": "trigger",
        "wri": "watcher",
        "var": "variable",
        "rep": "repeat",
        "con": "connect",
        "dis": "disconnect",
        "wa": "wait",
        "mess": "message",
        "action": "trigger",
        "cls": "clear",
        "mods": "modules",
        "ig": "ignore",
        "t+": "ignore",
        "t-": "ignore",
        "show": "test",
        "echo": "test",
        "mem": "memory",
    }

    def __init__(
        self,
        application: PyMudApp,
        context: SessionContext,
        loop = None,
        *,
        publisher: SessionEventPublisher,
        persistence: Optional[SessionPersistencePort] = None,
        **kwargs,
    ):
        """构造会话。

        :param application: MUD 核心对象（``PyMudApp``）——会话通过它访问
            其它会话与全局状态；**不是** FastAPI 应用容器。
        :param context: 会话上下文（名称 / 服务器 / 客户端设置）。
        :param loop: 事件循环；缺省取当前运行中的循环。
        :param publisher: 下行投递端口（``core/ports.py`` 的 Protocol）——
            会话事件经它发给客户端。实现由 app 层注入，会话本身不认识 WS。
        :param persistence: 会话持久化端口（可缺省；缺省 = 不落库）。
        """
        self.pyversion = sysconfig.get_python_version()
        self.loop = loop or asyncio.get_running_loop()
        self.syslog = logging.getLogger("pymud.Session")

        self.application = application
        self._publisher = publisher
        self._persistence = persistence
        self._var_change_sub = None
        self.context = context
        self.name = context.name

        self._transport = None
        self._protocol = None
        self._state = "INITIALIZED"
        self._eof = False
        self._uid = 0
        self._ignore = False
        self._closing = False
        self._closing_saved = False
        self._events = dict()
        self._events["connected"] = None
        self._events["disconnected"] = None

        self._auto_script = context.scripts

        self._cmds_handler = dict()  # 支持的命令的处理函数字典
        for cmd in self._sys_commands:
            handler = getattr(self, f"handle_{cmd}", None)
            self._cmds_handler[cmd] = handler

        self.seperator = context.client.seperator
        self.newline   = context.server.newline
        self.encoding  = context.server.encoding
        self.newline_cli = context.terminal.newline

        self.last_command = ""

        # 重启续接：持久化启用时按库内最大 seq 恢复单调递增；未启用保持旧起点 1
        trace_index_restore = (
            persistence.max_seq() if persistence is not None else 1
        )
        self._traces = TraceHistory(context.terminal.buffer_lines, index_restore=trace_index_restore, publisher=self.publishTrace)

        # 扩展调用字典，用于支持脚本/插件注册的扩展功能
        self._exhandlers : dict[str, Callable[..., Any] | None] = dict()
        self._exhandlers["completion"] = None            # 补全预测函数（属性）
        self._exhandlers["overview"] = None              # 创建概览窗口的函数（属性）
        self._exhandlers["status_layout"] = None         # 创建状态面板布局的函数（属性）
        self._exhandlers["status_data"] = None           # 创建状态面板数据的函数（属性）

        # 状态面板去重基线（§5.3）：已推送的 layout / data 内容指纹
        self._status_layout_sent: Optional[str] = None
        self._status_data_sent: Optional[str] = None

        self._overview_sent: Optional[str] = None  # 概览去重基线（上次已发内容的 JSON）

        self.display_line = ""

        self._activetime = time.time()

        self.initialize()

        self._loggers = dict()
        self.log = self.getLogger(self.name)

        self.host = context.server.host
        self.port = context.server.port
        self.encoding = context.server.encoding
        # 会话的**有效**网络配置：默认取会话自带的地址参数
        # （#session 建会话时选的出口地址就在这儿），#connect >>… 会覆盖它。
        # 这两个属性必须**始终存在**——自动重连直接读它们（见 reconnect）。
        self.local_address = context.address.local_addr
        self.proxy = context.address.proxy

        self._modules: OrderedDict[str, ModuleInfo] = OrderedDict()

        # 将变量加载和脚本加载调整到会话创建时刻（所有持久化统一在 SQLite）
        if context.client.var_autoload and self._persistence is not None:
            persistence_file = self._persistence_file_name()
            try:
                loaded = self._persistence.load_variables()
            except Exception as e:
                self.warning(t("var.autoload.fail", file = persistence_file, ex= e))
                loaded = {}
            if loaded:
                with self._variables.quiet():
                    self._variables.update(loaded)
                self.info(t("var.autoload.success", file = persistence_file))

        if self._auto_script:
            self.info(t("auto.load.scripts", scripts = self._auto_script))
            self.load_module(self._auto_script)

        if context.client.auto_connect:
            self.open(self.context.address.local_addr, self.context.address.proxy)

        self.setVariable("id", context.username)

        # 变量变更日志订阅放在构造末尾：构造期的 id / 脚本初始化写入不进日志
        self._subscribe_persistence_changes()

    def findModuleByFilePath(self, filepath: str) -> Optional[ModuleInfo]:
        """从相对路径文件名推断模块对象（相对路径是相对于沙箱根目录的路径，含前导 /）。"""
        for module in self._modules.values():
            if module.relativeFilename == filepath:
                return module
        return None

    def _persistence_file_name(self) -> str:
        """当前会话数据库文件名（用于 #save / 自动加载等用户可见提示）。"""
        persistence = getattr(self, "_persistence", None)
        if persistence is not None:
            name = getattr(persistence, "db_name", None)
            if name:
                return str(name)
            db_path = getattr(persistence, "db_path", None)
            if db_path:
                return Path(str(db_path)).name
        return f"{self.name}.db"

    def publishTrace(self, trace: Trace) -> None:
        """把 Trace 翻译成延迟序列化事件，并同步入队给该会话的订阅连接。"""
        persistence = getattr(self, "_persistence", None)
        if persistence is not None:
            try:
                persistence.record_trace(trace)
            except Exception:  # noqa: BLE001 - 持久化异常不得影响 WS 实时广播
                logger.exception("持久化记录 Trace 失败（会话 %s，seq=%s）", self.name, trace.seq)
        _emit_lazy_event(
            self._publisher,
            self.name,
            EventType.SESSION_TEXT,
            lambda: trace.payload.model_dump_json(),
            seq=trace.seq,
        )

    def _subscribe_persistence_changes(self) -> None:
        """订阅应用级事件总线的变量变化事件（供变更日志落库）。"""
        persistence = getattr(self, "_persistence", None)
        if persistence is None or getattr(self, "_var_change_sub", None) is not None:
            return
        bus = getattr(self.application, "event_bus", None)
        if bus is None:
            return
        try:
            self._var_change_sub = bus.subscribe(VarChangedEvent, self._on_var_changed)
        except Exception as exc:  # noqa: BLE001 - 订阅失败不影响会话运行
            logger.warning("订阅变量变化事件失败（会话 %s）：%r", self.name, exc)

    def _on_var_changed(self, event: VarChangedEvent) -> None:
        if event.scope != self.name:
            return
        # 系统变量（%line / %raw / %copy）不落变量变更日志：%line/%raw 逐行刷新会
        # 淹没日志，%copy 是前端剪贴板内容，可能与敏感文本有关。
        if event.key in ("%line", "%raw", "%copy"):
            return
        persistence = getattr(self, "_persistence", None)
        if persistence is not None:
            persistence.record_var_change(event)

    def _exportable_variables(self) -> dict:
        """可持久化的变量视图：排除 ``_`` 开头与 ``%line`` / ``%raw`` / ``%copy``。"""
        saved = dict(self._variables)
        for key in list(saved.keys()):
            if key.startswith("_"):
                saved.pop(key)
        saved.pop("%line", None)
        saved.pop("%raw", None)
        saved.pop("%copy", None)
        return saved

    def autosave_variables(self) -> bool:
        """自动保存变量快照（仅 SQLite）：受 ``client.var_autosave`` 控制。

        供断线、会话关闭、应用关停等自动路径复用；显式 ``#save`` 不走这里。
        失败只记日志，不阻断收尾流程。

        :return: 是否已成功提交变量快照写入
        """
        if not self.context.client.var_autosave:
            return False
        persistence = getattr(self, "_persistence", None)
        if persistence is None:
            return False
        try:
            return bool(
                persistence.snapshot_variables(self._exportable_variables())
            )
        except Exception:  # noqa: BLE001 - 关停期尽力而为
            logger.exception("自动保存变量快照失败（会话 %s）", self.name)
            return False

    async def close_persistence(self) -> None:
        """会话销毁 / 应用关停：按需写最后一次变量快照并冲刷关闭持久化端口。

        变量快照是否写入由 ``client.var_autosave`` 决定；队列冲刷与端口关闭
        始终执行（trace / 变更日志不因 var_autosave 关闭而丢失）。
        """
        persistence = getattr(self, "_persistence", None)
        if persistence is None:
            return
        if not getattr(self, "_closing_saved", False):
            self.autosave_variables()
        try:
            await persistence.close()
        except Exception:  # noqa: BLE001
            logger.exception("关闭持久化端口失败（会话 %s）", self.name)

    def publishSessionData(self, key: str, payload: Any) -> None:
        """把结构化会话数据推给该会话的订阅连接。

        SESSION_DATA 不进 TraceHistory、不占 seq、不进终端 —— 只做实时数据传递。
        """
        _emit_lazy_event(
            self._publisher,
            self.name,
            EventType.SESSION_DATA,
            lambda key=key, payload=payload: json.dumps({key: payload}),
        )

    def publishSessionView(self, payload: dict) -> None:
        """推一次性视图内容：进终端，但不进 TraceHistory、不占 seq、不被补发重放。

        与 _publishSessionData 的区别：SESSION_DATA 只做状态传递（不进终端），
        SESSION_VIEW 专供「要按前端终端宽度特殊排版、但不该进历史也不该重放」
        的内容（如 help 主题表）。前端负责排版，后端不排版（后端不知道列数）。
        """
        _emit_lazy_event(
            self._publisher,
            self.name,
            EventType.SESSION_VIEW,
            lambda payload=payload: json.dumps(payload, ensure_ascii=False),
        )

    def backfill_events(self, since_seq: int) -> tuple[list[MudEvent], int, int]:
        """按 since_seq 计算订阅补发范围。

        返回 (events, missing_before, to_seq)：

        - since_seq < 0（未持有数据）：全量，missing = 0
        - since_seq < n2（落后于历史最旧）：全量，missing = n2 - since_seq - 1
        - n2 <= since_seq <= n3：只补 since_seq 之后的部分，missing = 0
        - since_seq > n3（纪元重置）：全量，missing = 0
        """
        rng = self._traces.seq_range
        if rng is None:  # 历史为空：无从补起
            return [], 0, since_seq
        n2, n3 = rng
        if since_seq > n3:  # 纪元重置（后端重启 / 会话重建）：全量且不报缺口
            traces, missing = list(self._traces), 0
        elif since_seq < n2:  # 缺口（或全量：since_seq == -1）
            traces = list(self._traces)
            missing = 0 if since_seq < 0 else n2 - since_seq - 1
        else:  # n2 <= since_seq <= n3
            traces, missing = self._traces.traces_since(since_seq), 0
        events = [
            MudEvent(EventType.SESSION_TEXT, t.payload.model_dump_json(), seq=t.seq)
            for t in traces
        ]
        return events, missing, n3

    def __del__(self):
        self.clean()
        self.closeLoggers()
        # 兜底：即使没走 destroy() 也要退订总线，否则会话会被总线引用住
        try:
            self.destroy()
        except Exception:
            pass
        del self._triggers
        del self._aliases
        del self._commands
        del self._timers
        del self._gmcp
        del self._variables

    def initialize(self):
        "初始化Session有关对象。 **无需脚本调用。**"
        self._line_buffer = bytearray()

        self._triggers = DotDict()
        self._aliases = DotDict()
        self._commands = DotDict()
        self._timers = DotDict()
        self._gmcp = DotDict()
        self._watchers = DotDict()

        # 变量容器：键只允许字符串；真实变化会产出事件（VarChangedEvent），
        # 并同步驱动条件注册表求值。
        self._variables = ObservableDict(
            self.application.event_bus,
            scope=self.name,
        )

        # 条件注册表：每个会话一份——天然隔离、latch 分区、随会话销毁消失。
        self._watcher_registry = WatcherRegistry(
            self.application.event_bus,
            scope=self.name,
        )
        self._watcher_registry.attach(self._variables)
        self._variables.bind(registry=self._watcher_registry)

        self._tasks = set()

        # 命令历史：RingBuffer 定容 FIFO（满了自动覆盖最旧的，取代旧的 list + pop(0)）。
        self._command_history: RingBuffer[str] = RingBuffer[str](
            capacity=max(9, self.context.client.history_records)
        )

    def open(self, local_addr: Optional[str] = None, proxy: Optional[str] = None):
        "创建到远程服务器的连接，同步方式。通过调用异步connect方法实现。"
        self.create_task(self.connect(local_addr, proxy))

    async def connect(self, local_addr: Optional[str] = None, proxy: Optional[str] = None):
        "创建到远程服务器的连接，异步非阻塞方式。"

        def _protocol_factory():
            return MudClientProtocol(
                self,
                self.context,
                onDisconnected=self.onDisconnected
            )

        def _proxy_protocol_factory(proxy_addr: str):
            return AsyncSocks5MudClientProtocol(
                self,
                self.context,
                target_host=self.host,
                target_port=self.port,
                proxy=proxy_addr,
                socks5_timeout=3,
                onDisconnected=self.onDisconnected
            )

        try:
            if proxy:
                sock5proxy = Socks5Proxy(proxy)
                await self.loop.create_connection(
                    lambda: _proxy_protocol_factory(proxy),
                    sock5proxy.proxy_host,
                    sock5proxy.proxy_port,
                )
            elif local_addr:
                transport, protocol = await self.loop.create_connection(
                    _protocol_factory, self.host, self.port, local_addr = (local_addr, 0)
                )

                self._transport = transport
                self._protocol = protocol
                self._state = "RUNNING"

                self.onConnected()
            else:
                transport, protocol = await self.loop.create_connection(
                    _protocol_factory, self.host, self.port
                )

                self._transport = transport
                self._protocol = protocol
                self._state = "RUNNING"

                self.onConnected()

        except Exception as ex:
            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.error(t("session.connect.failed", time = now, ex = ex))
            self._state = "EXCEPTION"

            if self.context.client.auto_reconnect:
                wait = self.context.client.reconnect_wait
                self.create_task(self.reconnect(wait))

    async def reconnect(self, timeout: float = 15):
        """
        重新连接到远程服务器，异步非阻塞方式。该方法在 `self.context.client.'auto_reconnect']` 设置为真时，断开后自动调用

        :param timeout: 重连之前的等待时间，默认15s，可由 `self.context.client.'reconnect_wait']` 设置所覆盖
        """
        self.info(t("session.auto.reconnect", timeout = timeout))
        await asyncio.sleep(timeout)
        await self.create_task(self.connect(self.local_address, self.proxy))

    def onConnected(self):
        "当连接到服务器之后执行的操作。包括打印连接时间，执行自定义事件(若设置)等。"
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # 连接事件只进 Trace（回放用），不进终端文本；测试假会话可能没有 _traces。
        traces = getattr(self, "_traces", None)
        if traces is not None:
            traces.appendConnectionOpened(
                local_addr = getattr(self, "local_address", None),
                proxy = getattr(self, "proxy", None),
            )
        self.info(t("session.connected", time = now))

        autologin = self.context.server.autologin
        autologin = autologin.format(self.context.username, self.context.password)
        self.writeline(autologin)

        event_connected = self._events["connected"]
        if callable(event_connected):
            event_connected(self)

        # 恢复所有被置为enabled的定时器。只需要重新设置enabled属性即可。
        for timer in self._timers.values():
            timer.enabled = timer.enabled

        _emit_lazy_event(
            self._publisher,
            self.name,
            EventType.SESSION_DATA,
            lambda: json.dumps({"session.connected": True}),
        )

    def disconnect(self):
        "断开到服务器的连接（发送 EOF，等待对端/协议回调）。"
        if self.connected:
            self.write_eof()

    def close_connection(self) -> None:
        """主动关闭到服务器的传输连接（会话收尾用，避免长时间等待 EOF 回显）。"""
        protocol = getattr(self, "_protocol", None)
        closer = getattr(protocol, "close", None)
        if callable(closer):
            try:
                closer()
            except Exception:  # noqa: BLE001 - 收尾期关闭失败不阻断后续清理
                logger.exception("关闭协议连接失败（会话 %s）", self.name)
        transport = getattr(self, "_transport", None)
        if transport is not None:
            try:
                if not transport.is_closing():
                    transport.close()
            except Exception:  # noqa: BLE001
                logger.exception("关闭传输连接失败（会话 %s）", self.name)

    def onDisconnected(self, protocol):
        "当从服务器连接断开时执行的操作。包括保存变量(若设置)、打印断开时间、执行自定义事件(若设置)等。"
        # 断开时自动保存变量数据（会话收尾流程中由统一收尾保存，避免重复）
        saved = False
        if (
            self.context.client.var_autosave
            and not getattr(self, "_closing", False)
        ):
            autosave = getattr(self, "autosave_variables", None)
            if callable(autosave):
                saved = bool(autosave())

        self.clean()
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        traces = getattr(self, "_traces", None)
        if traces is not None:
            traces.appendConnectionClosed(reason = None, clean = True)
        self.info(t("session.disconnected", time = now))
        if saved:
            self.info(t("variables.autosaved", file = self._persistence_file_name()))

        event_disconnected = self._events["disconnected"]
        if callable(event_disconnected):
            event_disconnected(self)

        if self.context.client.auto_reconnect:
            wait = self.context.client.reconnect_wait
            self.create_task(self.reconnect(wait))

        _emit_lazy_event(
            self._publisher,
            self.name,
            EventType.SESSION_DATA,
            lambda: json.dumps({"session.connected": False}),
        )

    @property
    def connected(self) -> bool:
        "只读属性，返回服务器端的连接状态"
        if self._protocol:
            con = self._protocol._connected
        else:
            con = False

        return con

    @property
    def ignore(self) -> bool:
        """当前会话是否处于全局忽略触发器状态（#ignore / 状态栏开关）。"""
        return self._ignore

    def set_ignore(self, enabled: bool) -> None:
        """设置全局忽略触发器状态；变化时广播会话状态快照（不写命令历史）。"""
        value = bool(enabled)
        if value == self._ignore:
            return
        self._ignore = value
        publish = getattr(self.application, "publish_sessions_state", None)
        if callable(publish):
            publish()

    @property
    def duration(self) -> float:
        "只读属性，返回服务器端连接的时间，以秒为单位"
        dura = 0
        if self._protocol and self._protocol._connected:
            dura = self._protocol.duration

        return dura

    @property
    def idletime(self) -> float:
        "只读属性，返回当前会话空闲时间（即最后一次向服务器写入数据到现在的时间），以秒为单位。当服务器未连接时，返回-1"
        idle = -1
        if self._protocol and self._protocol._connected:
            idle = time.time() - self._activetime

        return idle

    @property
    def has_status_generators(self) -> bool:
        """本会话是否配置了状态面板生成器（layout / data 任一）。

        刷新循环以此为门控：没有任何生成器的会话不参与重算（§10.1）。
        真正产出载荷还需 layout 生成器（见 ``status_payload``）。
        """
        return callable(self._exhandlers.get("status_layout", None)) or callable(
            self._exhandlers.get("status_data", None)
        )

    @property
    def overview_maker(self) -> Callable[[], Dict[str, Any]]:
        """
        可读写属性，会话概览（会话列表表格）的内容生成器，应为一个返回 dict 的不带额外参数的方法

        返回的 dict 会 ``update`` 到默认值 ``{"ID": ..., "CONNECTED": ...}`` 上——
        同名键以本函数的返回值为准。未配置时照常推送默认值（与状态面板相反）。

        示例:
            .. code:: python

                self.session.overview_maker = lambda: {"HP": "98/100"}
        """

        overview = self._exhandlers.get("overview", None)
        if callable(overview):
            return overview

        return lambda: {}

    @property
    def completion_predictor(self) -> Callable[[str], CompletionPredictorInput]:
        completion = self._exhandlers.get("completion", None)
        if callable(completion):
            return completion

        return lambda: []


    def setOverview(self, overview: Callable[[], Dict[str, Any]]):
        """
        设置会话概览内容生成器。

        :param overview: 返回 dict 的不带额外参数的方法
        """
        if callable(overview):
            self._exhandlers["overview"] = overview

    def setCompletionPredictor(self, predictor: Callable[[str], CompletionPredictorInput]):
        """
        设置会话命令补全预测函数。

        :param predictor: 接收当前输入字符串，返回补全结果的函数。

            返回形态可以是 ``CompletionResult``（候选 + 行为策略，推荐），
            也可以是简写的 ``list[str]`` / ``list[dict]`` / ``list[CompletionItem]``。

            约束：**同步函数**、**必须是快速纯函数**（不得做重计算或阻塞 IO）、
            只拿到**整行输入**（拿不到光标位置，判断命令语义靠首词）。

            ``CompletionResult`` 的三个策略字段是三态（``None`` = 未指定），
            优先级链：预测函数显式值 > ``Settings.client.frontend.completion`` > 兜底。
        """
        if callable(predictor):
            self._exhandlers["completion"] = predictor

    def setStatusLayout(self, layout_maker: Callable[[], list[dict[str, Any]]]):
        """
        设置会话状态面板布局生成器。

        :param layout_maker: 返回 Layout（widget 数组）的函数；结构变化时才推送（§5.3）
        """
        if callable(layout_maker):
            self._exhandlers["status_layout"] = layout_maker

    def setStatusData(self, data_maker: Callable[[], dict[str, Any]]):
        """
        设置会话状态面板数据生成器。

        :param data_maker: 返回 Data（扁平 slot 表）的函数；每次刷新都可能变化（§5.3）
        """
        if callable(data_maker):
            self._exhandlers["status_data"] = data_maker

    def getHttpClient(self) -> HttpClient:
        """
        获取一个HttpClient的ClientSession对象，用于异步HTTP请求。

        :return: aiohttp的ClientSession对象
        """
        return HttpClient(self)

    def broadcast(self, panel: str, text_message: str, img_data: Union[List | str] = ""):
        """
        向所有已连接的 web 端广播消息，显示在指定的面板上（与会话订阅解耦）。

        :param panel: 目标面板 id；后端不校验其是否存在（L2 由前端兜底创建）
        :param text_message: 面板里显示的文本
        :param img_data: 已由 retrieveWebImage 转好的 base64 data URL（str 或 list[str]）
        """

        data = {
            "session": self.name,
            "timestamp": datetime.datetime.now().isoformat(),
            "panel": panel,
            "text": text_message, 
            "img": img_data
            }

        event = LazyMudEvent(
            EventType.APP_MESSAGE,
            lambda data=data: json.dumps(data, ensure_ascii=False),
        )
        # 无任何连接时由 MudWSManager 入离线缓冲，首个连接建立时补发；端口为同步入队
        self._publisher.publish_app_message(self.name, event)

    @property
    def event_connected(self):
        """
        可读写属性，自定义的会话连接事件，应为一个带一个额外参数 Session 的方法

        示例:
            .. code:: Python

                from pymud import IConfig
                class MyConfig(IConfig):
                    def __init__(self, session, *args, **kwargs):
                        super().__init__(session, *args, **kwargs)

                        self.session.event_connected = self.onSessionConnected

                    def __unload__(self):
                        super().__unload__()

                    def onSessionConnected(self, session):
                        session.info("Connected!")
        """
        return self._events["connected"]

    @event_connected.setter
    def event_connected(self, event):
        self._events["connected"] = event

    @property
    def event_disconnected(self):
        """
        可读写属性，自定义的会话断开事件，应为一个带一个参数 Session 的方法

        使用方法同 event_connected
        """
        return self._events["disconnected"]

    @event_disconnected.setter
    def event_disconnected(self, event):
        self._events["disconnected"] = event

    def getLogger(
        self, name: str, mode="a", encoding="utf-8", encoding_errors="ignore", raw=False
    ) -> Logger:
        """
        获取或创建**本会话**的记录器（同名 Logger 在不同会话之间互相独立）。

        名称等于会话名的记录器是默认会话日志，只作为 ``trace_enabled`` 运行时开关，
        不接受 mode/raw 参数，也不会写入 ``logger_logs`` 表；其它名称是命名 Logger，
        日志写入本会话 SQLite 库的 ``logger_logs`` 表。

        :param name: 记录器名称
        :param mode: 命名记录器模式 ``a`` 追加 / ``w`` 覆写默认流 / ``n`` 新建批次
        :param encoding: 保留参数（SQLite 固定 UTF-8，不再生效）
        :param encoding_errors: 保留参数（不再生效）
        :param raw: 是否保留 ANSI 标记（仅命名记录器有效）
        :return: 本会话的记录器对象
        """
        if name in self._loggers:
            logger = self._loggers[name]
            if isinstance(logger, Logger) and not logger.is_trace_switch:
                logger.mode = mode
                logger.raw = raw
            return logger

        logger = Logger(
            name,
            mode,
            encoding,
            encoding_errors,
            raw,
            sink=getattr(self, "_persistence", None),
            trace_switch=(name == self.name),
        )
        self._loggers[name] = logger
        return logger

    def closeLoggers(self):
        "关闭并移除本会话的全部记录器（不影响其它会话）"
        for logger in list(self._loggers.values()):
            if isinstance(logger, Logger):
                try:
                    logger.close()
                except Exception:  # noqa: BLE001 - 关闭期兜底
                    logger_sys.exception("关闭记录器失败（会话 %s）", self.name)
        self._loggers.clear()

    @property
    def modules(self) -> OrderedDict:
        """
        只读属性，返回本会话加载的所有模块，类型为顺序字典 OrderedDict

        在字典中，关键字为模块名，值为模块本身与配置对象的二级字典，包含两个关键字， module 与 config

        如，存在一个名为 my.py的模块文件，则加载后，session.modules['my'] 可以访问该模块有关信息。其中:

        - `session.modules['my']['module']` 访问模块对象
        - `session.modules['my']['config']` 访问该该模块文件中的IConfig对象的实例（若有定义）
        """
        return self._modules

    @property
    def plugins(self) -> DotDict:
        """
        只读属性，为PYMUD插件的辅助点访问器

        如，存在一个名为myplugin.py的插件文件并已正常加载，该文件中定义了 PLUGIN_NAME 为 "myplugin"，则可以通过本属性及插件名访问该插件

        .. code:: Python

            plugin = session.plugins.myplugin  # plugin为 Plugin类型的对象实例
        """
        return self.application.plugins

    @property
    def vars(self):
        """
        本会话内变量的辅助点访问器，可以通过vars+变量名快速访问该变量值

        类型为 ``ObservableDict``（``DotDict`` 的子类）：键只允许字符串，
        且任何**真实变化**都会产出事件（``VarChangedEvent``）——供条件订阅者
        判断「这次变化是否满足要求」。

        .. code:: Python

            # 以下两个获取变量值的方法等价
            exp = session.vars.exp
            exp = session.getVariable('exp')

            # 以下两个为变量赋值的方法等价
            session.vars.exp = 10000
            session.setVariable('exp', 10000)
        """
        return self._variables

    @property
    def watcher_registry(self) -> WatcherRegistry:
        """
        本会话的条件注册表（只读）。

        每个会话一份：条件只看本会话的变量，天然隔离；latch（去抖记忆）也
        按会话分区；随会话销毁整体消失，无需额外清理。
        """
        return self._watcher_registry

    def watch(
        self,
        condition: Any,
        handler: Optional[Callable[..., Any]] = None,
        *,
        id: Optional[str] = None,
        group: str = "",
        enabled: bool = True,
        policy: Any = None,
        code: Optional[str] = None,
        oneShot: bool = False,
    ) -> Watcher:
        """
        程序化订阅一个条件（非装饰器写法）。

        条件成立时调用 ``handler(id, event)``，其中 ``event`` 是
        ``ConditionMatchedEvent``。

        ``handler`` **可以省略** —— 只等不回调的用法（``await watcher``）
        不需要回调函数。

        也可以改用 ``code`` 形态：``code`` 是一段命令代码（``CodeBlock``），
        条件成立时直接执行它，不走回调函数。

        ``handler`` 与 ``code`` **互斥** —— 同时给出会抛 ``ValueError``
        （不静默失效）。

        :param condition: 条件对象（见 ``pymud.extras.conditions``）
        :param handler: 命中回调；省略则只有等待者，没有回调
        :param id: 唯一标识；不指定时自动生成
        :param group: 分组名
        :param enabled: 是否启用
        :param policy: 触发策略；不指定时按条件族自动选
        :param code: 命中时执行的命令代码（CodeBlock）；与 handler 互斥
        :param oneShot: 只生效一次 —— 命中（或被等待消费）后自动**完全注销**
        :return: 创建的 ``Watcher`` 对象（可 ``reset()`` 反注册，也可 ``await``）

        **oneShot 的典型用法是「一次性等待」，一般不需要回调函数**：

        .. code:: Python

            from pymud.extras.conditions import Below

            # 一次性等待：条件成立后订阅自动消失，不必 try-finally
            event = await session.watch(Below("hp", 30), oneShot = True)

        使用限制：

        - 只适合「一次性等待 / 一次性订阅」，**不要**用它做长期订阅；
        - 同时给 ``handler`` / ``code`` 时，回调在命中时执行**一次**，
          随后订阅自动注销；协程回调的函数体可能在注销**之后**才运行 →
          回调里不要再 ``await`` 本订阅；
        - 等待时条件**已经成立**（快照路径）同样会注销；
        - ``enabled = False`` 期间不求值 → 不命中 → **不会**注销。

        示例:
            .. code:: Python

                from pymud.extras.conditions import Below

                session.watch(Below("hp", 30), lambda id, event: session.info("血量低了"))

                # 只等不回调
                w = session.watch(Below("hp", 30))
                await w

                # code 形态：条件成立即执行命令
                session.watch(Below("hp", 30), code = "use huaidan")
        """
        if handler is not None and code is not None:
            raise ValueError(
                "session.watch(): handler 与 code 互斥 —— "
                "回调形态（handler）与命令形态（code）二选一"
            )

        kwargs: dict[str, Any] = {
            "id": id,
            "group": group,
            "enabled": enabled,
            "policy": policy,
            "oneShot": oneShot,
        }

        if handler is not None:
            kwargs["onSuccess"] = handler

        # code 形态固化在 Simple 变体上（与 SimpleTrigger / SimpleAlias 同规则）：
        # 给了 code 就构造 SimpleWatcher，不给就是普通 Watcher。
        if code is not None:
            return SimpleWatcher(self, condition, code, **kwargs)

        return Watcher(self, condition, **kwargs)

    @property
    def globals(self):
        """
        全局变量的辅助点访问器，可以通过globals+变量名快速访问该变量值

        全局变量与会话变量的区别在于，全局变量在所有会话之间是共享和统一的

        .. code:: Python

            # 以下两个获取全局变量值的方法等价
            hooked = session.globals.hooked
            hooked = session.getGlobal('hooked')

            # 以下两个为全局变量赋值的方法等价
            session.globals.hooked = True
            session.setGlobal('hooked', True)
        """
        return self.application.globals

    @property
    def tris(self):
        """
        本会话的触发器的辅助点访问器，可以通过tris+触发器id快速访问触发器

        .. code:: Python

            session.tris.mytri.enabled = False
        """
        return self._triggers

    @property
    def alis(self):
        """
        本会话的别名辅助点访问器，可以通过alis+别名id快速访问别名

        .. code:: Python

            session.alis.myali.enabled = False
        """
        return self._aliases

    @property
    def cmds(self):
        """
        本会话的命令辅助点访问器，可以通过cmds+命令id快速访问命令

        .. code:: Python

            session.cmds.mycmd.enabled = False
        """
        return self._commands

    @property
    def timers(self):
        """
        本会话的定时器辅助点访问器，可以通过timers+定时器id快速访问定时器

        .. code:: Python

            session.timers.mytimer.enabled = False
        """
        return self._timers

    @property
    def gmcp(self):
        "本会话的GMCP辅助访问器"
        return self._gmcp

    @property
    def wris(self):
        """
        本会话的条件订阅（watcher）辅助点访问器，可以通过wris+订阅id快速访问

        .. code:: Python

            session.wris.mywatcher.enabled = False

            # 装饰器定义的订阅也能直接 await
            await session.wris.mywatcher
        """
        return self._watchers

    def invalidate(self):
        "仅当本会话为前台时，刷新窗口显示。当前为保留兼容性遗留接口"
        if self == self.application.current_session:
            self.application.invalidate()

    def status_payload(self) -> Optional[Dict[str, Any]]:
        """状态面板当前快照（§5.2）：``{"version":1,"layout":[...],"data":{...}}``。

        - 没有 layout 生成器 → 返回 None（完全不推 ``session.status``，不推空壳）；
        - 生成器抛异常或返回非法结构 → 记日志并返回 None（保留上一份有效值，跳过本次推送）；
        - ``version`` 只随 layout 出现；``data`` 每次都出现（无数据时是 ``{}``）。
        """
        layout_maker = self._exhandlers.get("status_layout", None)
        data_maker = self._exhandlers.get("status_data", None)
        if not callable(layout_maker):
            return None

        try:
            raw_layout = layout_maker()
        except Exception as e:
            logger.exception("会话 %s 的 status_layout 生成器执行失败: %s", self.name, e)
            return None
        layout = _status_validate_layout(raw_layout)
        if layout is None:
            logger.error(
                "会话 %s 的 status_layout 生成器返回非法结构，跳过本次推送", self.name
            )
            return None

        data: Dict[str, Any] = {}
        if callable(data_maker):
            try:
                raw_data = data_maker()
            except Exception as e:
                logger.exception("会话 %s 的 status_data 生成器执行失败: %s", self.name, e)
                return None
            if not isinstance(raw_data, dict):
                logger.error(
                    "会话 %s 的 status_data 生成器返回非 dict，跳过本次推送", self.name
                )
                return None
            data = raw_data

        return {"version": STATUS_PROTOCOL_VERSION, "layout": layout, "data": data}

    def status_update(self) -> Optional[Dict[str, Any]]:
        """状态面板增量载荷（§5.3）。

        layout 变化（首次 / 布局变了）→ 带 ``version`` + ``layout`` + ``data``；
        layout 未变 → 只带 ``data``；两者都没变 → 返回 None（内容无变化不推送，§10.1）。
        """
        snapshot = self.status_payload()
        if snapshot is None:
            return None
        layout = snapshot["layout"]
        data = snapshot["data"]
        layout_key = _status_key(layout)
        data_key = _status_key(data)
        if layout_key == self._status_layout_sent and data_key == self._status_data_sent:
            return None
        payload: Dict[str, Any] = {}
        if layout_key != self._status_layout_sent:
            payload["version"] = snapshot["version"]
            payload["layout"] = layout
        payload["data"] = data
        self._status_layout_sent = layout_key
        self._status_data_sent = data_key
        return payload

    def status_backfill(self) -> Optional[Dict[str, Any]]:
        """订阅补发用的状态快照：完整 layout + data，并标记为"已发送"。

        补发过的内容不必紧接着再广播一次——刷新循环据此跳过重复推送（§5.3）。
        """
        snapshot = self.status_payload()
        if snapshot is None:
            return None
        self._status_layout_sent = _status_key(snapshot["layout"])
        self._status_data_sent = _status_key(snapshot["data"])
        return snapshot

    def overview_payload(self) -> Optional[Dict[str, Any]]:
        """概览当前快照：默认值 + ``overview_maker`` 合并结果。

        与状态窗口相反：**没有 maker 也返回内容**（默认 ``{"ID", "CONNECTED"}``）。
        maker 抛异常或返回非 dict → 记日志并返回 None（本次不推送，不打断刷新循环）。
        """
        payload: Dict[str, Any] = {"ID": self.vars.get("id"), "CONNECTED": self.connected}
        overview = self._exhandlers.get("overview", None)
        if callable(overview):
            try:
                extra = overview()
            except Exception as e:
                logger.exception(
                    "会话 %s 的 overview_maker 执行失败: %s", self.name, e
                )
                return None
            if not isinstance(extra, dict):
                logger.error(
                    "会话 %s 的 overview_maker 返回非 dict（%s），跳过本次概览推送",
                    self.name,
                    type(extra).__name__,
                )
                return None
            payload.update(extra)
        return payload

    def overview_update(self) -> Optional[Dict[str, Any]]:
        """概览增量判定：与上次已发内容逐字相同返回 None，否则返回整份快照并更新基线。"""
        snapshot = self.overview_payload()
        if snapshot is None:
            return None
        key = json.dumps(snapshot, sort_keys=True, ensure_ascii=False, default=str)
        if key == self._overview_sent:
            return None
        self._overview_sent = key
        return snapshot

    def overview_backfill(self) -> Optional[Dict[str, Any]]:
        """订阅补发用的概览快照：返回整份内容并标记为"已发送"，避免紧接着再广播一次重复的。"""
        snapshot = self.overview_payload()
        if snapshot is None:
            return None
        self._overview_sent = json.dumps(
            snapshot, sort_keys=True, ensure_ascii=False, default=str
        )
        return snapshot

    def getPlainText(self, rawText: str, trim_newline=False) -> str:
        """
        将带有VT100或者MXP转义字符的字符串转换为正常字符串（删除所有转义）。 **脚本中无需调用。**

        :param rawText: 原始文本对象
        :param trim_newline: 返回值是否删除末尾的回车符和换行符

        :return: 经处理后的纯文本字符串

        """
        plainText = PLAIN_TEXT_REGX.sub("", rawText)
        if trim_newline:
            plainText = plainText.rstrip("\n").rstrip("\r")

        return plainText


    def writetobuffer(self, data: str, newline=False):
        """
        此函数已弃用，当前数据显示改为前后端通信，留在此处只是暂时兼容未改动的内容

        :param data: 写入的数据, 应为 str 类型
        :param newline: 是否额外增加换行符
        """

        pass


    def onServerEOF(self) -> None:
        """
        由协议对象调用，处理收到远程 eof 数据，即远程断开连接。 **脚本中无需调用。**
        """
        self._eof = True
        if self.connected and self._transport:
            self._transport.write_eof()
        self._state = "DISCONNECTED"
        self.syslog.info(f"服务器断开连接! {self._protocol.__repr__}")

    def onServerGMCP(self, name, value) -> None:
        """
        由协议对象调用，处理收到远程 GMCP 数据。 **脚本中无需调用。**

        :param name: 收到的GMCP数据的 name
        :param value: 收到的GMCP数据的 value。 该数据值类型为 字符串形式使用json读取后的结果

        **注** 当未通过GMCPTrigger对某个name的GMCP数据进行处理时，会通过session.info将该GMCP数据打印出来以供调试。
        当已有GMCPTrigger处理该name的GMCP数据时，则不会再打印此信息。
        """

        # 全部加入Trace，前端是否显示由配置进行控制
        self._traces.appendServerGMCP(name, value)

        if name in self._gmcp.keys():
            gmcp = self._gmcp[name]
            if isinstance(gmcp, GMCPTrigger) and gmcp.enabled:
                gmcp(value)
     

    def onServerMSDP(self, data: Mapping[str, Any]) -> None:
        """
        由协议对象调用，处理收到的一条 MSDP 子协商。 **脚本中无需调用。**

        :param data: 一条子协商的**全部** VAR/VAL 组合对象（键为变量名，值为文本 / 数组 / 表）

        整包记录成一条 ``server_msdp`` Trace（一条命令 = 一个事件 = 一条 Trace），
        前端把该组合对象转成 JSON 后整块显示。空组合对象不产生记录。
        """

        if not data:
            return
        self._traces.appendServerMSDP(data)

    def onServerMSSP(self, data: Mapping[str, Any]) -> None:
        """
        由协议对象调用，处理收到的一条 MSSP 子协商（服务器状态）。 **脚本中无需调用。**

        :param data: 一条子协商的**全部**状态项组合对象（键为状态名，值为文本）

        整包记录成一条 ``server_mssp`` Trace（一条子协商 = 一个事件 = 一条 Trace）。
        空组合对象不产生记录。
        """

        if not data:
            return
        self._traces.appendServerMSSP(data)

    def onServerData(self, data: str) -> None:
        """
        改版后的服务器数据处理函数，替代 session.go_ahead
        触发器的响应在该函数中进行处理。
        """
    
        raw_line = data
        tri_line = self.getPlainText(data, trim_newline=True)

        # 全局变量%line
        self.setVariable("%line", tri_line)
        # 全局变量%raw
        self.setVariable("%raw", raw_line.rstrip("\n").rstrip("\r"))

        # 此处修改，为了处理#replace和#gag命令
        # 将显示行数据暂存到session的display_line中，可以由trigger改变显示内容
        self.display_line = raw_line

        triggered: list[TriggeredInfo] = []

        if not self._ignore:
            # 修改实现，形成列表时即排除非使能状态触发器，加快响应速度

            all_tris = sorted([
                tri
                for tri in self._triggers.values()
                if isinstance(tri, Trigger) and tri.enabled
            ], key = lambda tri: tri.priority)

            for tri in all_tris:
                if tri.raw:
                    state = tri.match(raw_line, docallback=True)
                else:
                    state = tri.match(tri_line, docallback=True)

                if state and state.result == Trigger.SUCCESS:
                    # 记录被触发的对象（id / 捕获组 / 分组 / 模式快照），随 server_text 载荷下发
                    triggered.append(TriggeredInfo(
                        id = tri.id,
                        wildcards = list(state.wildcards),
                        group = str(tri.group),
                        patterns = str(tri.patterns),
                    ))

                    if tri.oneShot:  # 仅执行一次的trigger，匹配成功后，删除该Trigger（从触发器列表中移除）
                        self._triggers.pop(tri.id)

                    if (
                        not tri.keepEval
                    ):  # 非持续匹配的trigger，匹配成功后停止检测后续Trigger
                        break
                    else:
                        pass

        # 链接段解析（D5/D10/D14）：只做 MXP 链接子集 + URL 自动识别；
        # segments 为权威，display 由 segments 拼回。无链接时 segments=None。
        from pymud.core.links import parse_link_segments
        segments = parse_link_segments(self.display_line)
        if segments is not None:
            self._traces.appendServerText(raw_line, None, segments, triggered)
        else:
            self._traces.appendServerText(raw_line, self.display_line, None, triggered)


    def set_exception(self, ex: Exception):
        """
        由协议对象调用，处理异常。 **脚本中无需调用。**

        :param ex: 异常对象
        """
        self.error(
            t(
                "server.connection.fail",
                timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                ex = ex,
            )
        )

    def create_task(self, coro, *args, name: Optional[str] = None) -> asyncio.Task:
        """
        创建一个任务，并将其加入到会话的任务管理队列中。

        加入会话管理的任务，在任务完成（结束或中止）后，会自动从管理队列中移除。

        :param coro: 一个async定义的协程对象或者其他可等待对象
        :param name: 任务的名称定义，可选项。该属性仅在3.10及以后的Python版本中支持

        示例:
            .. code:: Python

                from pymud import IConfig
                class MyConfig(IConfig):
                    def __init__(self, session, *args, **kwargs):
                        super().__init__(session, *args, **kwargs)

                        self.session.create_task(self.async_example())

                    def __unload__(self):
                        super().__unload__()

                    async def async_example(self):
                        await asyncio.sleep(1)
                        self.session.info("show a message after 1 second")
        """
        if asyncio.iscoroutine(coro):
            if self.pyversion in ["3.7", "3.8", "3.9"]:
                task = self.loop.create_task(coro)
            else:
                task = self.loop.create_task(coro, name=name)
        else:
            # 非协程的**可等待对象**（如 ``await trigger`` 的 Trigger 对象）——
            # loop.create_task 只收协程，这里用 ensure_future 包成 Task。
            task = asyncio.ensure_future(coro, loop=self.loop)
            if name is not None and hasattr(task, "set_name"):
                task.set_name(name)

        task.add_done_callback(self._tasks.discard)
        self._tasks.add(task)

        return task

    def remove_task(self, task: asyncio.Task, msg=None):
        """
        清除一个受本会话管理的任务。若任务未完成，则取消该任务。

        由于加入会话管理的任务，在任务完成后会自动从管理队列中移除，因此该方法主要用来取消未完成的任务。

        :param task: 由本会话管理的一个 asyncio.Task 对象
        :param msg: 本意是用来反馈 task.cancel() 时的消息，但为了保持兼容低版本Python环境，该参数并未使用。
        """

        result = True
        try:
            result = task.cancel()
            self._tasks.discard(task)

        except asyncio.CancelledError:
            pass

        return result

    def clean_finished_tasks(self):
        # 清理已经完成的任务。
        # 自PyMUD 0.19.2post2版之后，清理完成任务在该任务完成时刻自动调用，因此本函数不再使用，保留的目的是为了向前兼容。

        self._tasks = set([t for t in self._tasks if not t.done()])

    @property
    def commandHistory(self) -> RingBuffer[str]:
        """返回发送到服务器的命令历史。

        容器是定容 FIFO（``RingBuffer[str]``）：正序为旧→新，``reversed()`` 为新→旧。
        保留条数由 ``self.context.client.history_records`` 决定。满了自动覆盖最旧的。
        本函数返回全部返回，具体是否弹出和显示，由路由器和前端负责。
        """
        return self._command_history

    def record_command(self, cmd: str):
        """
        记录一条命令到会话的命令历史中。 **脚本中无需调用。**
        :param cmd: 要记录的命令
        """
        if not cmd:
            return
        
        if self._command_history and self._command_history[-1] == cmd:
            return

        self._command_history.append(cmd)

    def write(self, data) -> None:
        """
        向服务器写入数据（RAW格式字节数组/字节串）。 **一般不应在脚本中直接调用。**

        数据交由协议对象发送，由协议层负责MCCP3压缩等线路级处理
        （MCCP3启用时，服务器只能解开压缩流，命令必须随之压缩）。

        :param data: 向传输中写入的数据, 应为 bytes, bytearray, memoryview 类型
        """
        protocol = getattr(self, "_protocol", None)
        writer = getattr(protocol, "write", None)
        if callable(writer):
            writer(data)
            return

        if self._transport and not self._transport.is_closing():
            self._transport.write(data)

    def writeline(self, line: str) -> None:
        """
        向服务器中写入一行，用于向服务器写入不经别名或命令解析时的数据。将自动在行尾添加换行符。

        - 如果line中包含分隔符（由Settings.client.seperator指定，默认为半角分号;）的多个命令，将逐行依次写入。
        - 当 Settings.cleint["echo_input"] 为真时，向服务器写入的内容同时在本地缓冲中回显。

        :param line: 字符串行内容

        示例:
            .. code:: Python

                session.writeline("open door")
        """
        if self.seperator in line:
            lines = line.split(self.seperator)
            for ln in lines:
                self._traces.appendClientInput(ln)

                cmd = ln + self.newline
                self.write(
                    cmd.encode(self.encoding, self.context.server.encoding_errors)
                )

        else:
            self._traces.appendClientInput(line)

            cmd = line + self.newline
            self.write(cmd.encode(self.encoding, self.context.server.encoding_errors))

        self._activetime = time.time()

    async def waitfor(self, line: str, awaitable, wait_time=0.05) -> None:
        """
        调用writline向服务器中写入一行后，等待到可等待对象再返回。

        :param line: 使用writeline写入的行
        :param awaitable: 等待的可等待对象
        :param wait_time: 写入行前等待的延时，单位为s。默认0.05

        由于异步的消息循环机制，如果在写入命令之后再创建可等待对象，则有可能服务器响应在可等待对象的创建之前
        此时使用await就无法等待到可等待对象的响应，会导致任务出错。
        一种解决方式是先创建可等待对象，然后写入命令，然后再等待可等待对象，但这种情况下需要写入三行代码，书写麻烦
        因此该函数是用于简化此类使用时的写法。

        示例:
            await session.waitfor('a_cmd', self.create_task(a_tri.triggered()))
            done, pending = await session.waitfor('a_cmd', asyncio.wait([self.create_task(a_tri.triggered()), self.create_task(b_tri.triggered())], return_when = 'FIRST_COMPLETED'))
        """
        await asyncio.sleep(wait_time)
        self.writeline(line)
        return await awaitable

    async def wait_triggers(
        self,
        line: str,
        group: Optional[str] = None,
        inc_subgroup: bool = False,
        tri_list: Optional[List[Trigger]] = None,
        tri_id_list: Optional[List[str]] = None,
        timeout: Optional[float] = 10,
        return_when="FIRST_COMPLETED",
        wait_time=0.05,
    ):
        """
        调用writline向服务器中写入一行后，等待指定触发器响应后返回结果。

        :param line: 使用writeline写入的行
        :param group: 触发对象组名（可选，三选一，优先级： 组名 > 列表 > ID列表）
        :param inc_subgroup: 是否包含子组（默认False）
        :param tri_list: 等待的触发对象列表（可选，三选一，优先级： 组名 > 列表 > ID列表）
        :param tri_id_list: 等待的触发对象ID列表（可选，三选一，优先级： 组名 > 列表 > ID列表）
        :param timeout: 等待的超时时间，单位为s，默认为10s。设置为None时，即没有超时，会一直等待
        :param return_when: 等待的触发对象返回方式
        :param wait_time: 写入行前等待的延时，单位为s。默认0.05

        :return: 成功触发的触发器数量、id列表、值列表

        """
        awts = []
        if group:
            for tri in self._triggers.values():
                if inc_subgroup and tri.group.startswith(group):
                    awts.append(self.create_task(tri.triggered()))

                elif tri.group == group:
                    awts.append(self.create_task(tri.triggered()))

        elif tri_list:
            for tri in tri_list:
                awts.append(self.create_task(tri.triggered()))

        elif tri_id_list:
            for tri_id in tri_id_list:
                if tri_id in self._triggers.keys():
                    awts.append(self.create_task(self._triggers[tri_id].triggered()))

        await asyncio.sleep(wait_time)
        self.writeline(line)
        done, pending = await asyncio.wait(
            awts, timeout=timeout, return_when=return_when
        )

        for task in pending:
            self.remove_task(task)

        done = list(done)
        done_ids = []
        done_values = []
        if len(done) > 0:
            for task in done:
                state = task.result()
                done_ids.append(state.id)
                done_values.append(state)

        return len(done_ids), done_ids, done_values

    def exec(self, cmd: str, name=None, *args, **kwargs):
        r"""
        在名称为name的会话中使用exec_command执行MUD命令。当不指定name时，在当前会话中执行。

        - exec 与 writeline 都会向服务器写入数据。其差异在于，exec执行的内容，会先经过Alias处理和Command处理，实际向远程发送内容与cmd可以不一致。
        - exec 在内部通过调用 exec_command 实现， exec 可以实现与 exec_command 完全相同的功能
        - exec 是后来增加的函数，因此保留 exec_command 的目的是为了脚本的向前兼容

        :param cmd: 要执行的命令
        :param name: 要执行命令的会话的名称，当不指定时，在当前会话执行。
        :param args: 保留兼容与扩展性所需，脚本中调用时无需指定
        :param kwargs: 保留兼容与扩展性所需，脚本中调用时无需指定

        示例:
            .. code:: Python

                session.addAlias(SimpleAlias(self.session, r"^cb\s(\S+)\s(\S+)", "#3 get %1 from jinnang;#wa 250;combine gem;#wa 250;pack gem", id = "ali_combine"))
                session.exec("cb j1a")
        """
        name = name or self.name
        if name in self.application.sessions.keys():
            session = self.application.sessions[name]
            session.exec_command(cmd, *args, **kwargs)
        else:
            self.error(t("msg_no_specified_session", session=name))

    async def exec_async(self, cmd: str, name=None, *args, **kwargs):
        """
        exec的异步形式。在名称为name的会话中使用exec_command_async执行MUD命令。当不指定name时，在当前会话中执行。

        - exec_async 在内部通过调用 exec_command_async 实现， exec_async 可以实现与 exec_command_async 完全相同的功能
        - exec_async 是后来增加的函数，因此保留 exec_command_async 的目的是为了脚本的向前兼容
        - 异步调用时，该函数要等待对应的代码执行完毕后才会返回。可以用于确保命令执行完毕。
        """
        name = name or self.name
        if name in self.application.sessions.keys():
            session = self.application.sessions[name]
            return await session.exec_command_async(cmd, *args, **kwargs)
        else:
            self.error(t("msg_no_specified_session", session=name))

    def exec_code(self, cl: CodeLine, *args, **kwargs):
        """
        执行解析为CodeLine形式的MUD命令（必定为单个命令）。一般情况下，脚本中不应调用该方法，而应使用exec/exec_command。

        这是命令执行的最核心执行函数，所有真实调用的起源（同步调用情况下）

        :param cl: CodeLine形式的执行代码
        :param args: 保留兼容与扩展性所需
        :param kwargs: 保留兼容与扩展性所需
        """
        if cl.length == 0:
            self.writeline("")

        elif (len(cl.code) >= 2) and (cl.code[0] == "#"):
            ## handle # command codes
            cmd = cl.code[1]
            if cmd == "session":
                # reporter = 当前会话：#session 的错误提示回到本会话终端
                self.application.handle_session(*cl.code[2:], reporter=self)

            elif cmd.isnumeric():
                times = 0
                try:
                    times = int(cmd)
                except ValueError:
                    pass

                if times > 0:
                    self.create_task(self.handle_num(times, code=cl, *args, **kwargs))
                else:
                    self.warning(t("num.positive"))

            elif cmd in self.application.sessions.keys():
                name = cmd
                if cl.length == 2:
                    self.application.activate_session(name)
                elif cl.length > 2:
                    sess_cmd = " ".join(cl.code[2:])
                    session = self.application.sessions[name]
                    if len(sess_cmd) == 0:
                        session.writeline("")
                    else:
                        try:
                            cb = CodeBlock(
                                sess_cmd,
                                var_eval=session.context.client.var_eval,
                            )
                            cb.execute(session, *args, **kwargs)
                        except Exception:
                            session.exec_command(sess_cmd)

            else:
                if cmd in self._commands_alias.keys():
                    cmd = self._commands_alias[cmd]

                handler = self._cmds_handler.get(cmd, None)
                if handler and callable(handler):
                    if inspect.iscoroutinefunction(handler):
                        self.create_task(handler(code=cl, *args, **kwargs))
                    else:
                        handler(code=cl, *args, **kwargs)
                else:
                    self.warning(
                        t("cmd.not.recognized", command=cl.commandText)
                    )

        else:
            cmdtext, code = cl.expand(self, *args, **kwargs)
            self.exec_text(cmdtext)

    async def exec_code_async(self, cl: CodeLine, *args, **kwargs):
        """
        该方法为exec_code的异步形式实现。一般情况下，脚本中不应调用该方法，而应使用 exec_command_async。

        这是命令执行的最核心执行函数，所有真实调用的起源（异步调用情况下）。

        异步调用时，该函数要等待对应的代码执行完毕后才会返回。可以用于确保命令执行完毕。

        :param cl: CodeLine形式的执行代码
        :param args: 保留兼容与扩展性所需
        :param kwargs: 保留兼容与扩展性所需
        """

        if cl.length == 0:
            self.writeline("")

        elif (len(cl.code) >= 2) and (cl.code[0] == "#"):
            ## handle # command codes
            cmd = cl.code[1]
            if cmd == "session":
                # reporter = 当前会话：#session 的错误提示回到本会话终端
                self.application.handle_session(*cl.code[2:], reporter=self)

            elif cmd.isnumeric():
                times = 0
                try:
                    times = int(cmd)
                except ValueError:
                    pass

                if times > 0:
                    await self.handle_num(times, code=cl, *args, **kwargs)
                else:
                    self.warning(t("num.positive"))

            elif cmd in self.application.sessions.keys():
                name = cmd
                sess_cmd = " ".join(cl.code[2:])
                session = self.application.sessions[name]
                if len(sess_cmd) == 0:
                    session.writeline("")
                else:
                    try:
                        cb = CodeBlock(
                            sess_cmd,
                            var_eval=session.context.client.var_eval,
                        )
                        return await cb.async_execute(session, *args, **kwargs)
                    except Exception:
                        return await session.exec_command_async(sess_cmd)

            else:
                if cmd in self._commands_alias.keys():
                    cmd = self._commands_alias[cmd]

                handler = self._cmds_handler.get(cmd, None)
                if handler and callable(handler):
                    if inspect.iscoroutinefunction(handler):
                        await self.create_task(handler(code=cl, *args, **kwargs))
                    else:
                        handler(code=cl, *args, **kwargs)
                else:
                    self.warning(
                        t("cmd.not.recognized", command=cl.commandText)
                    )

        else:
            cmdtext, code = cl.expand(self, *args, **kwargs)
            return await self.exec_text_async(cmdtext)

    def exec_text(self, cmdtext: str):
        """
        执行文本形式的MUD命令。必定为单个命令，且确定不是#开头的，同时不进行参数替代

        一般情况下，脚本中不应调用该方法，而应使用 exec/exec_command。

        :param cmdtext: 纯文本命令
        """
        keepEval = True
        notHandle = True

        # fix bugs, commands filter for enabled and sorted for priority
        avai_cmds = [
            cmd
            for cmd in self._commands.values()
            if isinstance(cmd, Command) and cmd.enabled
        ]
        avai_cmds.sort(key=lambda cmd: cmd.priority)

        for command in self._commands.values():
            state = command.match(cmdtext)
            if state and state.result == Command.SUCCESS:
                notHandle = False
                # 命令的任务名称采用命令id，以便于后续查错
                self.create_task(
                    command.execute(cmdtext), name="task-{0}".format(command.id)
                )

                if not command.keepEval:
                    keepEval = False
                    break

        # 若持续匹配，再判断是否是别名
        if keepEval:
            # fix bugs, aliases filter for enabled and sorted for priority, and add oneShot, keepEval judge
            avai_alis = [
                ali
                for ali in self._aliases.values()
                if isinstance(ali, Alias) and ali.enabled
            ]
            avai_alis.sort(key=lambda ali: ali.priority)

            for alias in avai_alis:
                state = alias.match(cmdtext)
                if state and state.result == Alias.SUCCESS:
                    notHandle = False
                    if alias.oneShot:
                        self.delAlias(alias.id)

                    if not alias.keepEval:
                        break

        # 都前面都未被处理，则直接发送
        if notHandle:
            self.writeline(cmdtext)

    async def exec_text_async(self, cmdtext: str):
        """
        该方法为 exec_text 的异步形式实现。一般情况下，脚本中不应调用该方法，而应使用 exec_async/exec_command_async。

        异步调用时，该函数要等待对应的代码执行完毕后才会返回。可以用于确保命令执行完毕。
        """
        result = None
        keepEval = True
        notHandle = True

        # fix bugs, commands filter for enabled and sorted for priority
        avai_cmds = [
            cmd
            for cmd in self._commands.values()
            if isinstance(cmd, Command) and cmd.enabled
        ]
        avai_cmds.sort(key=lambda cmd: cmd.priority)

        for command in avai_cmds:
            state = command.match(cmdtext)
            if state and state.result == Command.SUCCESS:
                # 命令的任务名称采用命令id，以便于后续查错
                result = await self.create_task(
                    command.execute(cmdtext), name="task-{0}".format(command.id)
                )
                notHandle = False
                if not command.keepEval:
                    keepEval = False
                    break

        # 再判断是否是别名
        if keepEval:
            # fix bugs, aliases filter for enabled and sorted for priority, and add oneShot, keepEval judge
            avai_alis = [
                ali
                for ali in self._aliases.values()
                if isinstance(ali, Alias) and ali.enabled
            ]
            avai_alis.sort(key=lambda ali: ali.priority)

            for alias in avai_alis:
                state = alias.match(cmdtext)
                if state and state.result == Alias.SUCCESS:
                    notHandle = False
                    if alias.oneShot:
                        self.delAlias(alias.id)

                    if not alias.keepEval:
                        break

        # 若均为处理则是普通命令，直接发送
        if notHandle:
            self.writeline(cmdtext)

        return result

    def exec_command(self, line: str, *args, **kwargs) -> None:
        """
        在当前会话中执行MUD命令。多个命令可以用分隔符隔开。

        - 此函数中，多个命令是一次性发送到服务器的，并未进行等待确认上一条命令执行完毕。
        - 若要等待每一个命令执行完毕后再进行下一个命令，则应使用本函数的异步形式 exec_command_async
        - 本函数和writeline的区别在于，本函数会先进行Command和Alias解析，若不是再使用writeline发送
        - 当line不包含Command和Alias时，等同于writeline
        - 本函数使用方法与 exec 相同，差异在于不能指定会话名
        - exec 是后来增加的函数，因此保留 exec_command 的目的是为了脚本的向前兼容

        :param line: 需指定的内容
        :param args: 保留兼容性与扩展性需要
        :param kwargs: 保留兼容性与扩展性需要
        """

        ## 以下为函数执行本体
        var_eval = self.context.client.var_eval
        has_var = bool(var_eval) and var_eval in line
        if ("#" not in line) and ("%" not in line) and not has_var:
            cmds = line.split(self.seperator)
            for cmd in cmds:
                self.exec_text(cmd)

        else:
            cb = CodeBlock(line, var_eval=var_eval)
            cb.execute(self)

    def exec_command_after(self, wait: float, line: str):
        """
        延时一段时间之后，执行命令exec_command

        :param wait: float, 延时等待时间，单位为秒。
        :param line: str, 延时等待结束后执行的内容
        """

        async def delay_task():
            await asyncio.sleep(wait)
            self.exec_command(line)

        self.create_task(delay_task())

    async def exec_command_async(self, line: str, *args, **kwargs):
        """
        exec_command 的异步形式。在当前会话中执行MUD命令。多个命令可以用分隔符隔开。

        - 异步时，多个命令是逐个发送到服务器的，每一命令都等待确认上一条命令执行完毕，且多命令之间会插入一定时间等待
        - 多个命令之间的间隔等待时间由 self.context.client."interval"] 指定，单位为 ms
        - 本函数使用方法与 exec_async 相同，差异在于不能指定会话名
        - exec_async 是后来增加的函数，因此保留 exec_command_async 的目的是为了脚本的向前兼容
        """

        ## 以下为函数执行本体
        result = None
        var_eval = self.context.client.var_eval
        has_var = bool(var_eval) and var_eval in line
        if ("#" not in line) and ("%" not in line) and not has_var:
            cmds = line.split(self.seperator)
            for cmd in cmds:
                result = await self.exec_text_async(cmd)
                if self.context.client.interval > 0:
                    await asyncio.sleep(self.context.client.interval / 1000.0)
        else:
            cb = CodeBlock(line, var_eval=var_eval)
            result = await cb.async_execute(self)

        return result

    def write_eof(self) -> None:
        """
        向服务器发送 eof 信息，即与服务器断开连接。 **脚本中无需调用。**

        若要在脚本中控制断开与服务器的连接，请使用 session.disconnect()
        """
        if self._transport:
            self._transport.write_eof()

    def getUniqueNumber(self):
        """
        获取本session中的唯一数值。该方法用来为各类对象生成随机不重复ID

        :return: 返回为整数，返回结果在本会话中唯一。
        """
        self._uid += 1
        return self._uid

    def getUniqueID(self, prefix):
        """
        根据唯一编号获取本session中的唯一名称, 格式为: prefix_uid

        :param prefix: 为唯一数值增加的前缀
        :return: 形式为 prefix_uid 的唯一标识
        """
        return "{0}_{1}".format(prefix, self.getUniqueNumber())

    def enableGroup(
        self,
        group: str,
        enabled=True,
        subgroup=True,
        types: Union[Type, Union[Tuple, List]] = (
            Alias,
            Trigger,
            Command,
            Timer,
            GMCPTrigger,
            Watcher,
        ),
    ):
        """
        使能或禁用Group中所有对象, 返回组内各对象个数。

        :param group: 组名，即各对象的 group 属性的值
        :param enabled: 使能/禁用开关。为True时表示使能， False为禁用
        :param subgroup: 是否对子组同时生效，默认为True。子组是指名称在父组名之后的用.xxx命名的组。例如, 组 group1.group2 是 group1 的子组。
        :param types: 要使能的对象类型，默认为 (Alias, Trigger, Command, Timer, GMCPTrigger, Watcher)。
            可以指定为单个类型，也可以指定为类型列表或元组。
            若指定为单个类型，则只使能该类型的对象。
            若指定为类型列表或元组，则使能该类型列表或元组中的所有类型的对象。
        :return: 6个整数的列表，依次表示改组内操作的 别名，触发器，命令，定时器，GMCP，条件订阅 的个数
        """
        counts = [0, 0, 0, 0, 0, 0]
        if (Alias == types) or (isinstance(types, (list, tuple)) and (Alias in types)):
            for ali in self._aliases.values():
                if isinstance(ali, Alias) and (
                    (ali.group == group)
                    or (subgroup and ali.group.startswith(group + "."))
                ):
                    ali.enabled = enabled
                    counts[0] += 1

        if (Trigger == types) or (
            isinstance(types, (list, tuple)) and (Trigger in types)
        ):
            for tri in self._triggers.values():
                if isinstance(tri, Trigger) and (
                    (tri.group == group)
                    or (subgroup and tri.group.startswith(group + "."))
                ):
                    tri.enabled = enabled
                    counts[1] += 1

        if (Command == types) or (
            isinstance(types, (list, tuple)) and (Command in types)
        ):
            for cmd in self._commands.values():
                if isinstance(cmd, Command) and (
                    (cmd.group == group)
                    or (subgroup and cmd.group.startswith(group + "."))
                ):
                    cmd.enabled = enabled
                    counts[2] += 1

        if (Timer == types) or (isinstance(types, (list, tuple)) and (Timer in types)):
            for tmr in self._timers.values():
                if isinstance(tmr, Timer) and (
                    (tmr.group == group)
                    or (subgroup and tmr.group.startswith(group + "."))
                ):
                    tmr.enabled = enabled
                    counts[3] += 1

        if (GMCPTrigger == types) or (
            isinstance(types, (list, tuple)) and (GMCPTrigger in types)
        ):
            for gmcp in self._gmcp.values():
                if isinstance(gmcp, GMCPTrigger) and (
                    (gmcp.group == group)
                    or (subgroup and gmcp.group.startswith(group + "."))
                ):
                    gmcp.enabled = enabled
                    counts[4] += 1

        if (Watcher == types) or (
            isinstance(types, (list, tuple)) and (Watcher in types)
        ):
            for wri in self._watchers.values():
                if isinstance(wri, Watcher) and (
                    (wri.group == group)
                    or (subgroup and wri.group.startswith(group + "."))
                ):
                    # Watcher 的 enabled setter 会同步注册表：停用后不求值、不更新 latch
                    wri.enabled = enabled
                    counts[5] += 1

        return counts

    def deleteGroup(
        self,
        group: str,
        subgroup=True,
        types: Union[Type, Union[Tuple, List]] = (
            Alias,
            Trigger,
            Command,
            Timer,
            GMCPTrigger,
            Watcher,
        ),
    ):
        """
        删除Group中所有对象, 返回组内各对象个数。

        :param group: 组名，即各对象的 group 属性的值
        :param subgroup: 是否对子组同时生效，默认为True。子组是指名称在父组名之后的用.xxx命名的组。例如, 组 group1.group2 是 group1 的子组。
        :param types: 要删除的对象类型，默认为 (Alias, Trigger, Command, Timer, GMCPTrigger, Watcher)。
            可以指定为单个类型，也可以指定为类型列表或元组。
            若指定为单个类型，则只删除该类型的对象。
            若指定为类型列表或元组，则删除该类型列表或元组中的所有类型的对象。
        :return: 6个整数的列表，依次表示改组内操作的 别名，触发器，命令，定时器，GMCP，条件订阅 的个数
        """
        counts = [0, 0, 0, 0, 0, 0]
        if (Alias == types) or (isinstance(types, (list, tuple)) and (Alias in types)):
            ali_ids = [
                ali.id
                for ali in self._aliases.values()
                if isinstance(ali, Alias)
                and (
                    (ali.group == group)
                    or (subgroup and ali.group.startswith(group + "."))
                )
            ]
            self.delAliases(ali_ids)
            counts[0] = len(ali_ids)

        if (Trigger == types) or (
            isinstance(types, (list, tuple)) and (Trigger in types)
        ):
            tri_ids = [
                tri.id
                for tri in self._triggers.values()
                if isinstance(tri, Trigger)
                and (
                    (tri.group == group)
                    or (subgroup and tri.group.startswith(group + "."))
                )
            ]
            self.delTriggers(tri_ids)
            counts[1] = len(tri_ids)

        if (Command == types) or (
            isinstance(types, (list, tuple)) and (Command in types)
        ):
            cmd_ids = [
                cmd.id
                for cmd in self._commands.values()
                if isinstance(cmd, Command)
                and (
                    (cmd.group == group)
                    or (subgroup and cmd.group.startswith(group + "."))
                )
            ]
            self.delCommands(cmd_ids)
            counts[2] = len(cmd_ids)

        if (Timer == types) or (isinstance(types, (list, tuple)) and (Timer in types)):
            tmr_ids = [
                tmr.id
                for tmr in self._timers.values()
                if isinstance(tmr, Timer)
                and (
                    (tmr.group == group)
                    or (subgroup and tmr.group.startswith(group + "."))
                )
            ]
            self.delTimers(tmr_ids)
            counts[3] = len(tmr_ids)

        if (GMCPTrigger == types) or (
            isinstance(types, (list, tuple)) and (GMCPTrigger in types)
        ):
            gmcp_ids = [
                gmcp.id
                for gmcp in self._gmcp.values()
                if isinstance(gmcp, GMCPTrigger)
                and (
                    (gmcp.group == group)
                    or (subgroup and gmcp.group.startswith(group + "."))
                )
            ]
            self.delGMCPs(gmcp_ids)
            counts[4] = len(gmcp_ids)

        if (Watcher == types) or (
            isinstance(types, (list, tuple)) and (Watcher in types)
        ):
            wri_ids = [
                wri.id
                for wri in self._watchers.values()
                if isinstance(wri, Watcher)
                and (
                    (wri.group == group)
                    or (subgroup and wri.group.startswith(group + "."))
                )
            ]
            self.delWatchers(wri_ids)
            counts[5] = len(wri_ids)

        return counts

    def _addObjects(
        self,
        objs: Union[Union[List[BaseObject], Tuple[BaseObject]], Dict[str, BaseObject]],
    ):
        if isinstance(objs, list) or isinstance(objs, tuple):
            for item in objs:
                self._addObject(item)

        elif isinstance(objs, dict):
            for key, item in objs.items():
                if isinstance(item, BaseObject):
                    if key != item.id:
                        self.warning(
                            t(
                                "id.not.consistent",
                                obj=item,
                                # 实参名不能用 key：t() 的第一个形参就叫 key，
                                # 传同名实参会触发 "got multiple values for argument 'key'"
                                dict_key=key,
                                id=item.id,
                            )
                        )

                    self._addObject(item)

    def _addObject(self, obj: BaseObject):
        if isinstance(obj, Alias):
            self._aliases[obj.id] = obj
        elif isinstance(obj, Command):
            self._commands[obj.id] = obj
        elif isinstance(obj, Trigger):
            self._triggers[obj.id] = obj
        elif isinstance(obj, Timer):
            self._timers[obj.id] = obj
        elif isinstance(obj, GMCPTrigger):
            self._gmcp[obj.id] = obj
        elif isinstance(obj, Watcher):
            self._watchers[obj.id] = obj

    def addObject(self, obj: BaseObject):
        """
        向会话中增加单个对象，可直接添加 Alias, Trigger, GMCPTrigger, Command, Timer 或它们的子类
        目前，已无需在脚本中调用该函数，对象创建时，将自动添加到会话。

        :param obj: 特定对象本身，可以为 Alias, Trigger, GMCPTrigger, Command, Timer 或其子类

        """
        self._addObject(obj)

    def addObjects(
        self,
        objs: Union[Union[List[BaseObject], Tuple[BaseObject]], Dict[str, BaseObject]],
    ):
        """
        向会话中增加多个对象，可直接添加 Alias, Trigger, GMCPTrigger, Command, Timer 或它们的子类的元组、列表或者字典(保持兼容性)
        目前，已无需在脚本中调用该函数，对象创建时，将自动添加到会话。

        :param objs: 多个特定对象组成的元组、列表或者字典，可以为 Alias, Trigger, GMCPTrigger, Command, Timer 或其子类

        """
        self._addObjects(objs)

    def _delObject(self, id, cls: type):
        if cls == Alias:
            obj = self._aliases.pop(id, None)
            if isinstance(obj, BaseObject):
                obj.reset()
                # 结束等待中的协程（await 别名 / 触发器时对象没了 → 抛异常）
                obj.unload()
        elif cls == Command:
            cmd = self._commands.pop(id, None)
            if isinstance(cmd, Command):
                cmd.reset()
                cmd.unload()
                cmd.__unload__()

        elif cls == Trigger:
            obj = self._triggers.pop(id, None)
            if isinstance(obj, BaseObject):
                obj.reset()
                # 结束等待中的协程（await tri 时对象没了 → 抛异常）
                obj.unload()
        elif cls == Timer:
            timer = self._timers.pop(id, None)
            if isinstance(timer, Timer):
                timer.enabled = False
        elif cls == GMCPTrigger:
            obj = self._gmcp.pop(id, None)
            if isinstance(obj, BaseObject):
                obj.reset()
        elif cls == Watcher:
            obj = self._watchers.pop(id, None)
            if isinstance(obj, Watcher):
                # 反注册条件 + 退订应用级总线（不退订会话会被总线引用住）
                obj.reset()

    def _delObjects(self, ids: Iterable, cls: type):
        "删除多个指定元素"
        # 快照后再删：删除过程会改动会话清单（Watcher.reset() 会把自己移出
        # _watchers），边遍历边删会抛「dictionary changed size during iteration」
        for id in list(ids):
            self._delObject(id, cls)

    def delObject(self, obj):
        """
        从会话中移除一个对象，可直接删除 Alias, Trigger, GMCPTrigger, Command, Timer 或它们的子类本身

        ** 注 ** 现在 delObject 和 delObjects 使用结果相同，都可以清除单个对象、对个对象的list, tuple或dict, 可以有效防止代码写错

        :param obj: 要删除的多个特定对象组成的元组、列表或者字典，可以为 Alias, Trigger, GMCPTrigger, Command, Timer 或其子类

        示例:
            .. code:: Python

                from pymud import IConfig
                class MyConfig(IConfig):
                    def __init__(self, session, *args, **kwargs):
                        super().__init__(session, *args, **kwargs)
                        self.ali = SimpleAlias(session, r'^gta$', 'get all', id = 'my_ali1')

                    def __unload__(self):
                        # 以下三种方式均可以删除该别名
                        session.delObject(self.ali)
                        session.delAlias(self.ali)
                        session.delAlias("my_ali1")

                        # 还需调用父类unload函数，确保装饰器对象可正常卸载
                        super().__unload__()

        """
        if isinstance(obj, BaseObject):
            obj.reset()

        if isinstance(obj, Alias):
            obj.unload()
            self._aliases.pop(obj.id, None)
        elif isinstance(obj, Command):
            obj.reset()
            obj.unload()
            obj.__unload__()
            self._commands.pop(obj.id, None)
        elif isinstance(obj, Trigger):
            obj.unload()
            self._triggers.pop(obj.id, None)
        elif isinstance(obj, Timer):
            obj.enabled = False
            self._timers.pop(obj.id, None)
        elif isinstance(obj, GMCPTrigger):
            self._gmcp.pop(obj.id, None)
        elif isinstance(obj, Watcher):
            self._watchers.pop(obj.id, None)

        elif isinstance(obj, (list, tuple, dict)):
            self.delObjects(obj)

    def delObjects(self, objs: Union[Union[Union[list, tuple], dict], BaseObject]):
        """
        从会话中移除一组对象，可直接删除多个 Alias, Trigger, GMCPTrigger, Command, Timer

        ** 注 ** 现在 delObject 和 delObjects 使用结果相同，都可以清除单个对象、对个对象的list, tuple或dict, 可以有效防止代码写错

        :param objs: 要删除的一组对象的元组、列表或者字典(保持兼容性)，其中对象可以为 Alias, Trigger, GMCPTrigger, Command, Timer 或它们的子类

        示例:

        .. code:: Python

            from pymud import IConfig
            class MyConfig(IConfig):
                def __init__(self, session, *args, **kwargs):
                    super().__init__(session, *args, **kwargs)
                    self.session = session

                    self.objs = [
                        SimpleAlias(session, r'^gta$', 'get all;xixi'),
                        SimpleTrigger(session, r'^[> ]*你嘻嘻地笑了起来.+', 'haha'),
                        SimpleTimer(session, 'xixi', timeout = 10)
                    ]


                def __unload__(self):
                    "卸载本模块时，删除所有本模块添加的对象"
                    self.session.delObjects(self.objs)
                    # 需调用父类卸载，以确保装饰器对象被正常卸载
                    super().__unload__()

        """
        if isinstance(objs, list) or isinstance(objs, tuple):
            for item in list(objs):
                self.delObject(item)

        elif isinstance(objs, dict):
            # 快照后再删：删除过程会改动会话清单（Watcher.reset() 会把自己移出
            # _watchers），边遍历边删会抛「dictionary changed size during iteration」
            for key, item in list(objs.items()):
                self.delObject(item)

        elif isinstance(objs, BaseObject):
            self.delObject(objs)

    def addAliases(self, alis):
        """
        向会话中增加多个别名。该函数当前已无需在脚本中使用。

        :param alis: 多个别名的字典。字典 key 应为每个别名的 id。

        """
        self._addObjects(alis)

    def addCommands(self, cmds):
        """
        向会话中增加多个命令。使用方法与 addAliases 类似。该函数当前已无需在脚本中使用。

        :param cmds: 多个命令的字典。字典 key 应为每个命令的 id。
        """
        self._addObjects(cmds)

    def addTriggers(self, tris):
        """
        向会话中增加多个触发器。使用方法与 addAliases 类似。该函数当前已无需在脚本中使用。

        :param tris: 多个触发器的字典。字典 key 应为每个触发器的 id。
        """
        self._addObjects(tris)

    def addGMCPs(self, gmcps):
        """
        向会话中增加多个GMCPTrigger。使用方法与 addAliases 类似。该函数当前已无需在脚本中使用。

        :param gmcps: 多个GMCPTrigger的字典。字典 key 应为每个GMCPTrigger的 id。
        """
        self._addObjects(gmcps)

    def addTimers(self, tis):
        """
        向会话中增加多个定时器。使用方法与 addAliases 类似。该函数当前已无需在脚本中使用。

        :param tis: 多个定时器的字典。字典 key 应为每个定时器的 id。
        """
        self._addObjects(tis)

    def addAlias(self, ali):
        """
        向会话中增加一个别名。该函数当前已无需在脚本中使用。

        :param ali: 要增加的别名对象，应为 Alias 类型或其子类
        """
        self._addObject(ali)

    def addCommand(self, cmd):
        """
        向会话中增加一个命令。该函数当前已无需在脚本中使用。

        :param cmd: 要增加的命令对象，应为 Command 类型或其子类
        """
        self._addObject(cmd)

    def addTrigger(self, tri: Trigger):
        """
        向会话中增加一个触发器。该函数当前已无需在脚本中使用。

        :param tri: 要增加的触发器对象，应为 Trigger 类型或其子类
        """
        self._addObject(tri)

    def addTimer(self, ti: Timer):
        """
        向会话中增加一个定时器。该函数当前已无需在脚本中使用。

        :param ti: 要增加的定时器对象，应为 Timer 类型或其子类
        """
        self._addObject(ti)

    def addGMCP(self, gmcp: GMCPTrigger):
        """
        向会话中增加一个GMCP触发器。该函数当前已无需在脚本中使用。

        :param gmcp: 要增加的GMCP触发器对象，应为 GMCPTrigger 类型或其子类
        """

        self._addObject(gmcp)

    def delAlias(self, ali):
        """
        从会话中移除一个别名，可接受 Alias 对象或其 id

        :param ali: 要删除的别名指代，可以为别名 id 或者别名自身

        示例:
            .. code:: Python

                from pymud import IConfig
                class MyConfig(IConfig):
                    def __init__(self, session, *args, **kwargs):
                        super().__init__(session, *args, **kwargs)

                        self.ali = Alias(session, "s", "south", id = "my_ali1")

                    def __unload__(self):
                        # 以下两行语句均可以删除该别名
                        session.delAlias("my_ali1")
                        session.delAlias(ali)
                        # 调用父类卸载以确保装饰器对象可正常卸载
                        super().__unload__()
        """
        if isinstance(ali, Alias):
            self._delObject(ali.id, Alias)
        elif isinstance(ali, str) and (ali in self._aliases.keys()):
            self._delObject(ali, Alias)

    def delAliases(self, ali_es: Iterable):
        """
        从会话中移除一组别名，可接受 Alias 对象或其 id 的迭代器

        :param ali_es: 要删除的一组别名指代，可以为别名 id 或者别名自身的列表

        示例:
            .. code:: Python

                from pymud import IConfig
                class MyConfig(IConfig):
                    def __init__(self, session, *args, **kwargs):
                        super().__init__(session, *args, **kwargs)
                        self._aliases = dict()

                        self._aliases["my_ali1"] = Alias(session, "s", "south", id = "my_ali1")
                        self._aliases["my_ali2"] = Alias(session, "n", "north", id = "my_ali2")

                    def __unload__(self):
                        # 以下两行语句均可以删除两个别名
                        session.delAliases(self._aliases)
                        session.delAliases(self._aliases.keys())

                        # 调用父类卸载以确保装饰器对象正常卸载
                        super().__unload__()

        """
        for ali in ali_es:
            self.delAlias(ali)

    def delCommand(self, cmd):
        """
        从会话中移除一个命令，可接受 Command 对象或其 id。使用方法与 delAlias 类似

        :param cmd: 要删除的命令指代，可以为命令id或者命令自身
        """
        if isinstance(cmd, Command):
            cmd.reset()
            cmd.__unload__()
            self._delObject(cmd.id, Command)
        elif isinstance(cmd, str) and (cmd in self._commands.keys()):
            self._commands[cmd].reset()
            self._delObject(cmd, Command)

    def delCommands(self, cmd_s: Iterable):
        """
        从会话中移除一组命令，可接受可接受 Command 对象或其 id 的迭代器。使用方法与 delAliases 类似

        :param cmd_s: 要删除的命令指代，可以为命令 id 或者命令自身的列表
        """
        for cmd in cmd_s:
            self.delCommand(cmd)

    def delTrigger(self, tri):
        """
        从会话中移除一个触发器，可接受 Trigger 对象或其的id。使用方法与 delAlias 类似

        :param tri: 要删除的触发器指代，可以为触发器 id 或者触发器自身
        """

        if isinstance(tri, Trigger):
            self._delObject(tri.id, Trigger)
        elif isinstance(tri, str) and (tri in self._triggers.keys()):
            self._delObject(tri, Trigger)

    def delTriggers(self, tri_s: Iterable):
        """
        从会话中移除一组触发器，可接受可接受 Trigger 对象或其 id 的迭代器。使用方法与 delAliases 类似

        :param tri_s: 要删除的触发器指代，可以为触发器 id 或者触发器自身的列表
        """
        for tri in tri_s:
            self.delTrigger(tri)

    def delTimer(self, ti):
        """
        从会话中移除一个定时器，可接受 Timer 对象或其的id。使用方法与 delAlias 类似

        :param ti: 要删除的定时器指代，可以为定时器 id 或者定时器自身
        """

        if isinstance(ti, Timer):
            ti.enabled = False
            self._delObject(ti.id, Timer)
        elif isinstance(ti, str) and (ti in self._timers.keys()):
            self._timers[ti].enabled = False
            self._delObject(ti, Timer)

    def delTimers(self, ti_s: Iterable):
        """
        从会话中移除一组定时器，可接受可接受 Timer 对象或其 id 的迭代器。使用方法与 delAliases 类似

        :param ti_s: 要删除的定时器指代，可以为定时器 id 或者定时器自身的列表
        """
        for ti in ti_s:
            self.delTimer(ti)

    def delGMCP(self, gmcp):
        """
        从会话中移除一个GMCP触发器，可接受 GMCPTrigger 对象或其的id。使用方法与 delAlias 类似

        :param gmcp: 要删除的GMCP触发器指代，可以为GMCP触发器 id 或者GMCP触发器自身
        """
        if isinstance(gmcp, GMCPTrigger):
            self._delObject(gmcp.id, GMCPTrigger)
        elif isinstance(gmcp, str) and (gmcp in self._gmcp.keys()):
            self._delObject(gmcp, GMCPTrigger)

    def delGMCPs(self, gmcp_s: Iterable):
        """
        从会话中移除一组GMCP触发器，可接受可接受 GMCPTrigger 对象或其 id 的迭代器。使用方法与 delAliases 类似

        :param gmcp_s: 要删除的GMCP触发器指代，可以为 id 或者GMCP触发器自身的列表
        """
        for gmcp in gmcp_s:
            self.delGMCP(gmcp)

    def delWatcher(self, wri):
        """
        从会话中移除一个条件订阅，可接受 Watcher 对象或其 id。使用方法与 delAlias 类似

        :param wri: 要删除的条件订阅指代，可以为 Watcher 的 id 或者 Watcher 自身
        """
        if isinstance(wri, Watcher):
            self._delObject(wri.id, Watcher)
        elif isinstance(wri, str) and (wri in self._watchers.keys()):
            self._delObject(wri, Watcher)

    def removeWatcherEntry(self, watcher_id: str) -> None:
        """
        仅从会话的条件订阅清单中移除条目（**不**反注册条件、**不**退订总线）。

        由 ``Watcher.reset()`` 反向调用 —— 条件注销与清单移除必须同时发生，
        否则会话里会留下「已反注册却仍被 ``#watcher`` 列出」的僵尸条目。

        幂等：重复调用不会报错，也不会误删别的对象。

        :param watcher_id: 要移出清单的条件订阅 id
        """
        self._watchers.pop(watcher_id, None)

    def delWatchers(self, wri_s: Iterable):
        """
        从会话中移除一组条件订阅，可接受 Watcher 对象或其 id 的迭代器。使用方法与 delAliases 类似

        :param wri_s: 要删除的条件订阅指代，可以为 id 或者 Watcher 自身的列表
        """
        # 快照后再删：删除过程会改动会话清单（Watcher.reset() 会把自己移出
        # _watchers），边遍历边删会抛「dictionary changed size during iteration」
        for wri in list(wri_s):
            self.delWatcher(wri)

    def replace(self, newstr: str):
        """
        将当前行内容显示替换为newstr。该方法仅在用于触发器的同步处置中才能正确相应

        :param newstr: 替换后的内容
        """
        if len(newstr) > 0:
            newstr += self.context.terminal.newline
        self.display_line = newstr

    ## ###################
    ## 变量 Variables 处理
    ## ###################
    def delVariable(self, name: str):
        """
        删除一个变量。删除变量是从session管理的变量列表中移除关键字，而不是设置为 None

        :param name: 变量名
        """
        assert isinstance(name, str), t("object.shall.be.string", name="name")
        if name in self._variables.keys():
            self._variables.pop(name)

    def setVariable(self, name: str, value: Any):
        """
        设置一个变量的值。可以使用vars快捷点访问器实现同样效果。

        :param name: 变量名。变量名必须为一个字符串
        :param value: 变量的值。变量值可以为任意 Python 类型。但为了要保存变量数据到硬盘，建议使用可序列化类型。

        示例:
            .. code:: Python

                # 以下两种方式等价
                session.setVariable("myvar1", "the value")
                session.vars.myvar1 = "the value"
        """
        assert isinstance(name, str), t("object.shall.be.string", name="name")
        self._variables[name] = value

    def getVariable(self, name: str, default=None):
        """
        获取一个变量的值。可以使用vars快捷点访问器实现类似效果，但vars访问时，默认值总为None。

        :param name: 变量名。变量名必须为一个字符串
        :param default: 当会话中不存在该变量时，返回的值。默认为 None。
        :return: 变量的值，或者 default

        示例:
            .. code:: Python

                # 以下两种方式等价
                myvar = session.getVariable("myvar1", None)
                myvar = session.vars.myvar1
        """
        """获取一个变量的值. 当name指定的变量不存在时，返回default"""
        assert isinstance(name, str), t("object.shall.be.string", name="name")
        # return self._variables.get(name, default)

        # name在variables的keys中时，直接返回其值，否则尝试进一步处理
        if name in self._variables.keys():
            return self._variables[name]

        match = re.match(r"([^\[\]]*)", name)
        if not match:
            # self.error(f"变量表达式: {name} 存在错误!")
            return default

        root = match.group(1)

        if root not in self._variables.keys():
            # self.error(f"会话中不存在名为 {root} 的变量!")
            return default

        current = self._variables[root]

        tokens = re.findall(r"\[[^\]]+\]", name)

        for token in tokens:
            key_or_index = token[1:-1]
            if isinstance(current, dict):
                if key_or_index in current.keys():
                    current = current[key_or_index]
                else:
                    current = default
                    break

            elif isinstance(current, tuple) or isinstance(current, list):
                try:
                    index = int(key_or_index)
                    current = current[index]

                except IndexError or ValueError:
                    current = default
                    break

        return current

    def setVariables(
        self, names: Union[List[str], Tuple[str]], values: Union[list, tuple]
    ):
        """
        同时设置一组变量的值。要注意，变量名称和值的数量要相同。当不相同时，抛出异常。

        :param names: 所有变量名的元组或列表
        :param values: 所有变量对应值的元祖或列表

        示例:
            .. code:: Python

                hp_key   = ("qi", "jing", "neili", "jingli")
                hp_value = [1000, 800, 1100, 1050]

                session.setVariables(hp_key, hp_value)
        """
        assert isinstance(names, tuple) or isinstance(names, list), t(
            "object.shall.be.list.or.tuple", name="names"
        )
        assert isinstance(values, tuple) or isinstance(values, list), t(
            "object.shall.be.list.or.tuple", name="values"
        )
        assert (len(names) > 0) and (len(values) > 0) and (len(names) == len(values)), (
            t("invalid.names.or.values")
        )
        for index in range(0, len(names)):
            name = names[index]
            value = values[index]
            self.setVariable(name, value)

    def getVariables(self, names: Union[List[str], Tuple[str]]):
        """
        同时获取一组变量的值。

        :param names: 所有变量名的元组或列表
        :return: 返回所有变量值的元组。可在获取值时直接解包。

        示例:
            .. code:: Python

                qi, jing, neili, jingli = session.getVariables(["qi", "jing", "neili", "jingli"])
        """
        assert isinstance(names, tuple) or isinstance(names, list), t(
            "object.shall.be.list.or.tuple", name="names"
        )
        assert len(names) > 0, t("object.is.null", name="names")
        values = list()
        for name in names:
            value = self.getVariable(name)
            values.append(value)

        return tuple(values)

    def updateVariables(self, kvdict: Dict[str, Any]):
        """
        使用字典更新一组变量的值。若变量不存在将自动添加。

        :param kvdict: 变量/值的字典

        示例:
            .. code:: Python

                newvars = {"qi": 1000, "jing": 800, "neili": 1100, "jingli": 1050}
                session.updateVariables(newvars)
        """

        self._variables.update(kvdict)

    ## ###################
    ## 全局变量 Globals 处理
    ## ###################
    def delGlobal(self, name: str):
        """
        删除一个全局变量，使用方式与会话变量variable相同

        :param name: 全局变量的名称
        """
        assert isinstance(name, str), t("object.shall.be.string", name="name")
        self.application.del_globals(name)

    def setGlobal(self, name: str, value):
        """
        设置一个全局变量的值，使用方式与会话变量variable相同

        :param name: 全局变量的名称
        :param value: 全局变量的值
        """
        assert isinstance(name, str), t("object.shall.be.string", name="name")
        self.application.set_globals(name, value)

    def getGlobal(self, name: str, default=None):
        """
        获取一个全局变量的值，使用方式与会话变量variable相同

        :param name: 全局变量的名称
        :param default: 当全局变量不存在时的返回值
        :return: 全局变量的值，或者 default
        """

        assert isinstance(name, str), t("object.shall.be.string", name="name")
        return self.application.get_globals(name, default)

    ## ###################
    ## 各类命令处理函数
    ## ###################
    def _print_all_help(self):
        """列出所有可用的 help 主题。

        只推数据（kind=help 的一次性视图内容），排版交给前端：后端不知道每个客户端的
        终端宽度，硬编码 LINE_LENGTH 排出来的表格在窄窗口里会错位。
        """
        aliases = set(Session._commands_alias.keys())
        names = {"session", *aliases, *Session._sys_commands}
        # 每个子项挂命令型链接（链接协议 D2 挂载点 A）：点击回发 #help <name>。
        # name 本身不含 #（见 handle_help：topic 键入时忽略 # 号），前缀在这里补。
        # 排版仍在前端：后端只推数据，link 是内容属性、不改变通道语义。
        topics = [
            {
                "name": n,
                "alias": n in aliases,
                "link": {"kind": "command", "command": f"#help {n}"},
            }
            for n in sorted(names)
        ]
        self.publishSessionView({"kind": "help", "topics": topics})

    def handle_help(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #help 的执行函数，在当前会话中现实帮助信息。
        当不带参数时, #help会列出所有可用的帮助主题。
        带参数显示该系统命令的帮助。参数中不需要#号。
        该函数不应该在代码中直接调用。

        使用:
            - #help {topic}
            - 当不指定 topic: 列出所有可用的帮助主题。
            - 当指定 topic: 列出指定topic的帮助内容。该帮助类容由调用的函数的docstring确定。

        参数:
            :topic: 主题，支持所有的系统命令。在键入主题时，请忽略命令中的#号

        示例:
            - ``#help``
                在当前会话中显示所有帮助主题。其中，绿色显示的命令为其他命令的别名。
                注意，在没有当前会话时，命令不生效。
            - ``#help help``
                显示 #help 有关的帮助（即本帮助）
            - ``#help session``
                显示 #session 命令有关的帮助
        """
        if code.length == 2:
            self._print_all_help()

        elif len(code.code) == 3:
            # topic = args[0]
            topic = code.code[-1].lower()

            if topic in ("session",):
                command = getattr(self.application, f"handle_{topic}", None)
                docstring = command.__doc__
            elif topic in self._commands_alias.keys():
                command = self._commands_alias[topic]
                docstring = self._cmds_handler[command].__doc__
            elif topic in self._sys_commands:
                docstring = self._cmds_handler[topic].__doc__
            else:
                docstring = t("topic.not.found", topic=topic)

            # 只推语义数据（topic 名 + docstring），排版交给前端：
            # 前端按本地终端列数画框线，后端硬编码 LINE_LENGTH 在窄窗口会错位。
            # 通道：SESSION_VIEW —— 进终端，但不进 TraceHistory、不占 seq、不被补发重放。
            self.publishSessionView(
                {"kind": "help_topic", "title": topic, "docstring": docstring}
            )

    def handle_exit(self, code: Optional[CodeLine] = None, *args, **kwargs):
        """
        嵌入命令 #exit 的执行函数，退出 `PyMudApp` 应用。
        该函数不应该在代码中直接调用。

        *注：当应用中存在还处于连接状态的会话时，#exit 会一次弹出对话框，确认是否关闭全部这些会话*

        相关命令:
            - #close
            - #session
        """

        self.application.act_exit()

    def handle_close(self, code: Optional[CodeLine] = None, *args, **kwargs):
        """
        嵌入命令 #close 的执行函数，关闭当前会话/指定会话，并将当前会话从 `PyMudApp` 的会话列表中移除。
        该函数不应该在代码中直接调用。

        使用:
            - #close [-f|--force] [session_name]
            - 当未指定 -f|--force 时，若会话处于连接状态，会弹出对话框确认是否关闭。
            - 当指定 -f|--force 时，即使会话处于连接状态，也不弹出对话框确认是否关闭。
            - 当不指定会话名称 [session_name] 时，关闭当前会话，指定时，关闭指定名称的会话。

        相关命令:
            - #exit
            - #session
        """
        if code:
            param = list(code.code)

            if "-f" in param:
                prompt = False
                param.remove("-f")  # type: ignore
            elif "--force" in param:
                prompt = False
                param.remove("--force")  # type: ignore
            else:
                prompt = True

            if len(param) >= 3:
                session_name = param[2]
            else:
                session_name = self.name
            # self.application.close_session()

            self.application.close_session(session_name, prompt)

    async def handle_wait(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #wait / #wa 的执行函数，异步延时等待指定时间，用于多个命令间的延时等待。
        该函数不应该在代码中直接调用。

        使用:
            - #wa {ms}

        参数:
            - ms: 等待时间（毫秒）

        示例:
            - ``eat liang;#wa 300;drink jiudai``
                吃干粮，延时300毫秒后，执行喝酒袋

        相关命令:
            - #gag
            - #replace
        """

        if len(code.code) < 3:
            raise ValueError("Missing wait time")
        wait_time = code.code[2]
        if wait_time.isnumeric():
            msec = float(wait_time) / 1000.0
            await asyncio.sleep(msec)

    def handle_connect(self, code: Optional[CodeLine] = None, *args, **kwargs):
        """
        嵌入命令 #connect / #con 的执行函数，连接到远程服务器（仅当远程服务器未连接时有效）。
        当服务器处于连接状态时，该命令会显示出服务器已连接的时间。
        该函数不应该在代码中直接调用。

        使用方法:
            - #con [[>>|>>>]#IP-preset|@proxy-preset|ip-address|proxy-address]

                - >>: 直接使用指定配置连接到远程服务器，并使用该配置覆盖当前会话的网络配置。
                - >>>: 直接使用指定配置连接到远程服务器，但该配置不会覆盖当前会话的网络配置。
                - #IP-preset: 配置文件中保存的IP地址预设或自动获取的IP地址列表序号(从1开始)，用于直接连接到指定IP地址的远程服务器。
                - #0: 指定#0时，跳过所有IP或代理预设，直接使用本机的默认网络来连接到远程服务器。
                - @proxy-preset: 配置文件中保存的socks5代理服务器预设，用于通过代理服务器连接到远程服务器。
                - ip-address: 直接指定的IP地址，用于直接连接到指定IP地址的远程服务器。
                - proxy-address: 直接指定的socks5代理服务器地址，用于通过代理服务器连接到远程服务器。
        
        使用示例
            - #con 使用保存的网络配置连接到远程服务器（仅当远程服务器未连接时有效）。
            - #con >>0 直接使用本机的默认网络来连接到远程服务器，并使用该配置覆盖当前会话的网络配置。
            - #con >>#1 使用第1个IP地址作为本地地址来连接到远程服务器，并使用该配置覆盖当前会话的网络配置。
            - #con >>>#2 使用第2个IP地址作为本地地址来连接到远程服务器，该配置不会覆盖当前会话的网络配置。
            - #con >>@proxy1 使用配置文件中指定的proxy1作为socks5代理服务器来连接到远程服务器，并使用该配置覆盖当前会话的网络配置。
            - #con >>>@proxy1 使用配置文件中指定的proxy1作为socks5代理服务器来连接到远程服务器，该配置不会覆盖当前会话的网络配置。
            - #con >>192.168.1.100 直接使用192.168.1.100作为本地地址来连接到远程服务器，并使用该配置覆盖当前会话的网络配置。
            - #con >>>192.168.1.100 直接使用192.168.1.100作为本地地址和远程地址来连接到远程服务器，该配置不会覆盖当前会话的网络配置。
            - #con >>socks5://localhost:1080 使用socks5代理服务器localhost:1080来连接到远程服务器，并使用该配置覆盖当前会话的网络配置。
            - #con >>>socks5://localhost:1080 使用socks5代理服务器localhost:1080来连接到远程服务器，但该配置不会覆盖当前会话的网络配置。

        相关命令:
            - #disconnect
            - #close
            - #exit
        """

        if not self.connected:
            # 不带参数，表示使用原设定参数进行访问
            if len(code.code) == 2:
                self.open(self.context.address.local_addr, self.context.address.proxy)

            elif len(code.code) == 3:
                param = code.code[2]
                if param.startswith(">>>"):
                    store = False
                    param = param[3:]

                elif param.startswith(">>"):
                    store = True
                    param = param[2:]

                else:
                    self.error(t("connection.param.invalid"))
                    return

                # 地址选择（与 #session 共用一套解析）：
                #   #0 = 不指定出口；#N = 第 N 个本地 IP 预设（1 基）；
                #   @预设 = 代理预设；裸 IP / 代理地址 = 直写。
                try:
                    selection = Helper.parseAddressSelector(param, self.application.settings.network)
                except AddressSelectorError as exc:
                    self.error(address_error_message("#connect", exc))
                    return

                if selection.local_addr:
                    if store:
                        self.local_address = selection.local_addr
                        self.proxy = None
                    self.open(local_addr=selection.local_addr)

                elif selection.proxy:
                    if store:
                        self.proxy = selection.proxy
                        self.local_address = None
                    self.open(proxy=selection.proxy)

                else:
                    # #0：跳过所有预设，直连本机默认网络
                    if store:
                        self.local_address = None
                        self.proxy = None
                    self.open()

            else:
                # 不应该有更多参数。
                pass

        else:
            duration = 0
            if self._protocol:
                duration = self._protocol.duration
            hour = duration // 3600
            min = (duration - 3600 * hour) // 60
            sec = duration % 60
            time_msg = ""
            if hour > 0:
                time_msg += f"{hour} {t('Hour')}"
            if min > 0:
                time_msg += f"{min} {t('Minute')}"
            time_msg += f"{math.ceil(sec)} {t('Second')}"

            self.info(t("connection.duration", time=time_msg))

    def handle_disconnect(self, code: Optional[CodeLine] = None, *args, **kwargs):
        """
        嵌入命令 #disconnect / #dis 的执行函数，断开到远程服务器的连接（仅当远程服务器已连接时有效）。
        该函数不应该在代码中直接调用。

        相关命令:
            - #connect
            - #close
        """

        self.disconnect()

    def buildVarPayload(self, vars: DotDict, title: str) -> dict:
        """把变量集翻译成 ``kind=var_list`` 的结构化载荷（后端不排版）。

        标题居中 / 列槽排布 / 折行全在前端按本地终端列数做 —— 后端不知道列数。
        不可序列化对象（函数、生成器、dataclass 实例…）一律以 repr 字符串出现，
        保证载荷可 JSON 序列化。

        每个 var 有两个 key 字段，口径不同不能混用：

        - ``name`` = ``repr(key)``：显示用，保持原始类型形态
          （int 123 与 str "123" 可区分），非字符串 key 也不会像原 ``key.rjust`` 那样崩；
        - ``key`` = ``str(key)``：**裸 key**，只给前端算列宽用。
          旧后端 ``KEY_WIDTH = getMaxLength(vars.keys())`` 按 key **本身** 的宽度算，
          前端若按 ``repr(key)`` 算会宽 2 列 → 列位整体偏移 → 超宽值与后面的变量重叠。

        dict 子项同理：``key`` = ``repr(子键)``（显示），``raw_key`` = ``str(子键)``
        （算 ``max_len`` 用，对齐旧后端 ``getMaxLength(value.keys())``）。
        """
        simple: List[dict] = []
        complex_: List[dict] = []

        for k, v in vars.items():
            if k in ("%line", "%raw", "%copy"):
                continue

            # 分组按类型判定，与值长度无关（函数不是 Iterable → simple 组）
            if dataclasses.is_dataclass(v) or (
                isinstance(v, Iterable) and not isinstance(v, str)
            ):
                entry: dict = {
                    "name": repr(k),
                    "key": str(k),
                    "repr": repr(v),
                    "complex": True,
                }
                # 只有 dict / list 给子项；嵌套结构不递归展开（子项 repr 即整体）
                if isinstance(v, dict):
                    entry["items"] = [
                        {"key": repr(sk), "raw_key": str(sk), "repr": repr(sv)}
                        for sk, sv in v.items()
                    ]
                elif isinstance(v, list):
                    entry["items"] = [repr(x) for x in v]
                complex_.append(entry)
            else:
                simple.append(
                    {
                        "name": repr(k),
                        "key": str(k),
                        "repr": repr(v),
                        "complex": False,
                    }
                )

        # name 就是 repr(key)：对字符串 key 与原 sorted(key) 等价，
        # 且混合类型 key（int/str/tuple）不会像 sorted(key) 那样抛 TypeError。
        simple.sort(key=lambda e: e["name"])
        complex_.sort(key=lambda e: e["name"])
        return {"kind": "var_list", "title": title, "vars": simple + complex_}

    def handle_variable(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #variable / #var 的执行函数，操作会话变量。
        该命令可以不带参数、带一个参数、两个参数。
        该函数不应该在代码中直接调用。

        使用:
            - #var: 列出本会话所有变量
            - #var {name}: 列出本会话中名称为{name}的变量的值
            - #var prefix*: 列出本会话中名称以prefix开头的所有变量的值
            - #var *suffix: 列出本会话中名称以suffix结尾的所有变量的值
            - #var {name} {value}: 将本会话中名称为{name}的变量设置值为{value}，若不存在则创建

        参数:
            :name: 变量名称
            :value: 变量值。注意: 该值赋值后为str类型!

        相关命令:
            - #global
        """

        new_cmd_text, new_code = code.expand(self, *args, **kwargs)
        args = new_code[2:]

        # args = code.code[2:]

        if len(args) == 0:
            self.publishSessionView(
                self.buildVarPayload(
                    self._variables, f"  VARIABLE LIST IN SESSION {self.name}  "
                )
            )

        elif len(args) == 1:
            if args[0].endswith("*"):
                filter_vars = DotDict()
                for key in self._variables.keys():
                    if key.startswith(args[0][:-1]):
                        filter_vars[key] = self._variables[key]

                self.publishSessionView(
                    self.buildVarPayload(
                        filter_vars,
                        f" VARIABLES START WITH [{args[0][:-1]}] IN SESSION {self.name} ",
                    )
                )

            elif args[0].startswith("*"):
                filter_vars = DotDict()
                for key in self._variables.keys():
                    if key.endswith(args[0][1:]):
                        filter_vars[key] = self._variables[key]

                self.publishSessionView(
                    self.buildVarPayload(
                        filter_vars,
                        f" VARIABLES END WITH [{args[0][1:]}] IN SESSION {self.name} ",
                    )
                )

            else:  # if args[0] in self._variables.keys():
                obj = self.getVariable(args[0])
                var_dict = DotDict({args[0]: obj})
                self.publishSessionView(
                    self.buildVarPayload(
                        var_dict, f" VARIABLE [{args[0]}] IN SESSION {self.name} "
                    )
                )


        elif len(args) == 2:
            val = None
            try:
                val = eval(args[1])
            except Exception:
                val = args[1]

            self.setVariable(args[0], val)
            self.info(
                t(
                    "object.value.setted",
                    type=t("variable"),
                    name=args[0],
                    value=val.__repr__(),
                )
            )

    def handle_global(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #global 的执行函数，操作全局变量（跨会话共享）。
        该命令可以不带参数、带一个参数、两个参数。
        该函数不应该在代码中直接调用。

        使用:
            - #global: 列出所有全局变量
            - #global {name}: 列出中名称为{name}的全局变量的值
            - #global {name} {value}: 将名称为{name}的全局变量设置值为{value}，若不存在则创建

        参数:
            :name: 变量名称
            :value: 变量值。注意: 该值赋值后为str类型!

        相关命令:
            - #variable
        """

        new_cmd_text, new_code = code.expand(self, *args, **kwargs)
        args = new_code[2:]
        # args = code.code[2:]

        if len(args) == 0:
            self.publishSessionView(
                self.buildVarPayload(self.application.globals, " GLOBAL VARIABLES LIST ")
            )

        elif len(args) == 1:
            var = args[0]
            if var in self.application.globals.keys():
                # self.info("{0:>20} = {1:<22}".format(var, self.application.get_globals(var).__repr__()), "全局变量")

                var_dict = DotDict({var: self.application.get_globals(var)})
                self.publishSessionView(
                    self.buildVarPayload(var_dict, f" GLOBAL VARIABLE [{var}] ")
                )
            else:
                self.warning(
                    t(
                        "global.object.not.found", var = var
                    )
                )

        elif len(args) == 2:
            val = None
            try:
                val = eval(args[1])
            except Exception:
                val = args[1]
            self.application.set_globals(args[0], val)
            self.info(
                t(
                    "global.object.value.setted", 
                    name = args[0],
                    value = val.__repr__(),
                )
            )

    @exception
    def _handle_objs(self, type: Type, objs: dict, *args):
        if len(args) <= 1:
            if len(args) == 0:
                display_objs = objs
                title = f"  {type.__name__.upper()} LIST IN SESSION {self.name}  "
            else:
                arg = args[0]
                if arg.startswith(">"):
                    arg = arg[1:]
                    title = f"  {type.__name__.upper()} LIST IN GROUP <{arg.upper()}> AND ITS SUBGROUPS IN SESSION {self.name}  "
                    display_objs = {
                        obj.id: obj
                        for obj in objs.values()
                        if (obj.group == arg) or obj.group.startswith(f"{arg}.")
                    }
                elif arg.startswith("="):
                    arg = arg[1:]
                    title = f"  {type.__name__.upper()} LIST IN GROUP <{arg.upper()}> IN SESSION {self.name}  "
                    display_objs = {
                        obj.id: obj for obj in objs.values() if (obj.group == arg)
                    }
                else:
                    title = f"  {type.__name__.upper()} LIST OF ID <{arg.upper()}> IN SESSION {self.name}  "
                    display_objs = {
                        obj.id: obj for obj in objs.values() if (obj.id == arg)
                    }

            # 只推语义数据（title + repr 列表），排版交给前端：
            # 前端按本地终端列数居中画框线，后端硬编码 LINE_LENGTH 在窄窗口会错位。
            # 通道：SESSION_VIEW —— 进终端，但不进 TraceHistory、不占 seq、不被补发重放。
            self.publishSessionView(
                {
                    "kind": "obj_list",
                    "title": title,
                    "items": [
                        repr(display_objs[id]) for id in sorted(display_objs.keys())
                    ],
                }
            )

        elif len(args) == 2:
            if args[0].startswith(">"):
                group = args[0][1:]
                if args[1] == "on":
                    cnt = self.enableGroup(group, True, True, type)
                    cnt_total = sum(cnt)
                    self.info(
                        t(
                            "group.objects.enabled", group = group, count = cnt_total, type = type.__name__
                        )
                    )
                elif args[1] == "off":
                    cnt = self.enableGroup(group, False, True, type)
                    cnt_total = sum(cnt)
                    self.info(
                        t(
                            "group.objects.disabled",
                            group = group,
                            count = cnt_total,
                            type = type.__name__,
                        )
                    )
                elif args[1] == "del":
                    cnt = self.deleteGroup(group, True, type)
                    cnt_total = sum(cnt)
                    self.info(
                        t(
                            "group.objects.deleted", group = group, count = cnt_total, type = type.__name__
                        )
                    )

            elif args[0].startswith("="):
                group = args[0][1:]
                if args[1] == "on":
                    cnt = self.enableGroup(group, True, False, type)
                    cnt_total = sum(cnt)
                    self.info(
                        t(
                            "group.objects.enabled", group = group, count = cnt_total, type = type.__name__
                        )
                    )
                elif args[1] == "off":
                    cnt = self.enableGroup(group, False, False, type)
                    cnt_total = sum(cnt)
                    self.info(
                        t(
                            "group.objects.disabled",
                            group = group,
                            count = cnt_total,
                            type = type.__name__,
                        )
                    )
                elif args[1] == "del":
                    cnt = self.deleteGroup(group, False, type)
                    cnt_total = sum(cnt)
                    self.info(
                        t(
                            "group.objects.deleted", group = group, count = cnt_total, type = type.__name__
                        )
                    )

            elif args[0] in objs.keys():
                obj = objs[args[0]]
                if args[1] == "on":
                    obj.enabled = True
                    self.info(t("object.enabled", obj = obj.__repr__()))
                elif args[1] == "off":
                    obj.enabled = False
                    self.info(t("object.disabled", obj = obj.__repr__()))
                elif args[1] == "del":
                    if hasattr(obj, "__unload__"):
                        obj.__unload__()
                    if hasattr(obj, "unload"):
                        obj.unload()
                    obj.enabled = False
                    # 幂等移除：Watcher.unload() 已经把条目移出清单了，
                    # 这里再 pop 一次不能抛 KeyError。
                    objs.pop(args[0], None)
                    self.info(t("object.deleted", obj = obj.__repr__()))
                else:
                    self.error(
                        t("invalid.param", type = type.__name__.lower())
                    )

            else:
                if type == Watcher:
                    # 条件订阅需要条件对象，无法从「模式 + 代码」构造 → 明确报错，不静默
                    self.error(t("watcher.create.unsupported"))
                    return

                pattern, code = args[0], args[1]
                if (len(pattern) >= 2) and (pattern[0] == "{") and (pattern[-1] == "}"):
                    pattern = pattern[1:-1]

                if type == Alias:
                    ali = SimpleAlias(self, pattern, code)
                    self.addAlias(ali)
                    self.info(
                        t("alias.created", id = ali.id, repr = ali.__repr__())
                    )
                elif type == Trigger:
                    tri = SimpleTrigger(self, pattern, code)
                    self.addTrigger(tri)
                    self.info(
                        t("trigger.created", id = tri.id, repr = tri.__repr__())
                    )
                elif type == Timer:
                    if pattern.isnumeric():
                        timeout = float(pattern)
                        if timeout > 0:
                            ti = SimpleTimer(self, code, timeout=timeout)
                            self.addTimer(ti)
                            self.info(
                                t(
                                    "timer.created", id = ti.id, repr = ti.__repr__()
                                )
                            )

    def handle_watcher(self, code: CodeLine, *args, **kwargs):
        r"""
        嵌入命令 #watcher / #wri 的执行函数，操作条件订阅。该命令可以不带参数、带一个参数或者两个参数。
        该函数不应该在代码中直接调用。

        使用:
            - #wri: 显示本会话所有条件订阅
            - #wri {wri_id}: 显示本会话中id为{wri_id}的条件订阅信息
            - #wri {wri_id} {on/off/del}: 使能/禁用/删除本会话中id为{wri_id}的条件订阅
            - #wri [>=]{groupname}: 显示本会话中组名为{groupname}（当为=时）及其子组（当为>时）的所有条件订阅
            - #wri [>=]{groupname} {on/off/del}: 使能/禁用/删除本会话中组名为groupname（当为=时）及其子组（当为>时）的所有条件订阅

        注意:
            - 条件订阅**不支持从命令行创建**：它需要条件对象而非「模式 + 代码」。
              请在脚本里用 ``@watcher(...)`` 装饰器或 ``session.watch(condition, handler)``。

        相关命令:
            - #alias
            - #trigger
            - #timer
        """
        self._handle_objs(Watcher, self._watchers, *code.code[2:])

    def handle_alias(self, code: CodeLine, *args, **kwargs):
        r"""
        嵌入命令 #alias / #ali 的执行函数，操作别名。该命令可以不带参数、带一个参数或者两个参数。
        该函数不应该在代码中直接调用。

        使用:
            - #ali: 显示本会话所有别名
            - #ali {ali_id}: 显示本会话中id为{ali_id}的别名信息
            - #ali {ali_id} {on/off/del}: 使能/禁用/删除本会话中id为{ali_id}的别名
            - #ali {pattern} {code}: 创建一个新别名，匹配为{pattern}，匹配时执行{code}
            - #ali [>=]{groupname}: 显示本会话中组名为{groupname}（当为=时）及其子组（当为>时）的所有别名
            - #ali [>=]{groupname} {on/off/del}: 使能/禁用/删除本会话中组名为groupname（当为=时）及其子组（当为>时）的所有别名
            - 别名的code中，可以使用%line代表行，%1~%9代表捕获信息

        参数:
            :ali_id:  别名Alias的id
            :>/=:     二者选择其一，标记第二个参数为组名，且指定是否包含子组。当为=时，表示仅指定组，当为>时，表示指定组及其子组。
            :groupname: 组名，即 alias 的 group 属性
            :on:      使能
            :off:     禁用
            :del:     删除
            :pattern: 新别名的匹配模式，应为合法的Python 正则表达式
            :code:    别名匹配成功后执行的内容

        示例:
            - ``#ali``               : 无参数, 打印列出当前会话中所有的别名清单
            - ``#ali my_ali``        : 一个参数, 列出id为my_ali的Alias对象的详细信息
            - ``#ali =mygroup``      : 一个参数，列出所有 group 名为 "mygroup" 的 Alias 对象的详细信息
            - ``#ali >mygroup``      : 一个参数，列出所有 group 名为 "mygroup" 或以 "mygroup." 开头的下级组（子组，比如 mygroup.subgroup1, mygroup.subgroup2 等）内的 Alias 对象的详细信息
            - ``#ali my_ali on``     : 两个参数，启用id为my_ali的Alias对象（enabled = True）
            - ``#ali my_ali off``    : 两个参数， 禁用id为my_ali的Alias对象（enabled = False）
            - ``#ali my_ali del``    : 两个参数，删除id为my_ali的Alias对象
            - ``#ali =mygroup on``   : 两个参数，启用所有 group 名为 "mygroup" 的 Alias 对象
            - ``#ali >mygroup off``  : 两个参数，禁用所有 group 名为 "mygroup" 或以 "mygroup." 开头的下级组（子组，比如 mygroup.subgroup1, mygroup.subgroup2 等）内的 Alias 对象
            - ``#ali {^gp\s(.+)$} {get %1 from corpse}``   : 两个参数，新增创建一个Alias对象。使用时， ``gp gold = get gold from corpse``

        相关命令:
            - #trigger
            - #timer
            - #command
        """

        self._handle_objs(Alias, self._aliases, *code.code[2:])

    def handle_timer(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #timer / #ti 的执行函数，操作定时器。该命令可以不带参数、带一个参数或者两个参数。
        该函数不应该在代码中直接调用。

        使用:
            - #ti: 显示本会话所有定时器
            - #ti {ti_id}: 显示本会话中id为{ti_id}的定时器信息
            - #ti {ti_id} {on/off/del}: 使能/禁用/删除本会话中id为{ti_id}的定时器
            - #ti [>=]{groupname}: 显示本会话中组名为{groupname}（当为=时）及其子组（当为>时）的所有定时器
            - #ti [>=]{groupname} {on/off/del}: 使能/禁用/删除本会话中组名为groupname（当为=时）及其子组（当为>时）的所有定时器
            - #ti {second} {code}: 创建一个新定时器，定时间隔为{second}秒，定时器到时间执行{code}
            - PyMUD支持同时任意多个定时器。

        参数:
            :ti_id:   定时器Timer的id
            :>/=:     二者选择其一，标记第二个参数为组名，且指定是否包含子组。当为=时，表示仅指定组，当为>时，表示指定组及其子组。
            :groupname: 组名，即 timer 的 group 属性
            :on:      使能
            :off:     禁用
            :del:     删除
            :second:  新定时器的定时时间，单位为秒
            :code:    定时器到时间后执行的内容

        示例:
            - ``#ti``: 无参数, 打印列出当前会话中所有的定时器清单
            - ``#ti my_timer``: 一个参数, 列出id为my_timer的Timer对象的详细信息
            - ``#ti =mygroup``: 一个参数，列出所有 group 名为 "mygroup" 的 Timer 对象的详细信息
            - ``#ti >mygroup``: 一个参数，列出所有 group 名为 "mygroup" 或以 "mygroup." 开头的下级组（子组，比如 mygroup.subgroup1, mygroup.subgroup2 等）内的 Timer 对象的详细信息
            - ``#ti my_timer on``: 两个参数，启用id为my_timer的Timer对象（enabled = True）
            - ``#ti my_timer off``: 两个参数， 禁用id为my_timer的Timer对象（enabled = False）
            - ``#ti my_timer del``: 两个参数，删除id为my_timer的Timer对象
            - ``#ti =mygroup on``: 两个参数，启用所有 group 名为 "mygroup" 的 Timer 对象
            - ``#ti >mygroup off``: 两个参数，禁用所有 group 名为 "mygroup" 或以 "mygroup." 开头的下级组（子组，比如 mygroup.subgroup1, mygroup.subgroup2 等）内的 Timer 对象
            - ``#ti 100 {drink jiudai;#wa 200;eat liang}``: 两个参数，新增创建一个Timer对象。每隔100s，自动执行一次喝酒袋吃干粮。

        相关命令:
            - #alias
            - #trigger
            - #command
        """

        self._handle_objs(Timer, self._timers, *code.code[2:])

    def handle_command(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #command / #cmd 的执行函数，操作命令。该命令可以不带参数、带一个参数或者两个参数。
        该函数不应该在代码中直接调用。

        使用:
            - #cmd: 显示本会话所有命令（Command及其子类）
            - #cmd {cmd_id}: 显示本会话中id为{cmd_id}的命令信息
            - #cmd {cmd_id} {on/off/del}: 使能/禁用/删除本会话中id为{cmd_id}的命令
            - #cmd [>=]{groupname}: 显示本会话中组名为{groupname}（当为=时）及其子组（当为>时）的所有命令
            - #cmd [>=]{groupname} {on/off/del}: 使能/禁用/删除本会话中组名为groupname（当为=时）及其子组（当为>时）的所有命令
            - 由于命令的特殊性，其只能使用脚本代码创建

        参数:
            :cmd_id:  命令Command的id
            :>/=:     二者选择其一，标记第二个参数为组名，且指定是否包含子组。当为=时，表示仅指定组，当为>时，表示指定组及其子组。
            :groupname: 组名，即 command 的 group 属性
            :on:      使能
            :off:     禁用
            :del:     删除

        示例:
            - ``#cmd`` : 无参数, 打印列出当前会话中所有的命令清单
            - ``#cmd my_cmd`` : 一个参数, 列出id为my_cmd的Command对象的详细信息
            - ``#cmd =mygroup`` : 一个参数，列出所有 group 名为 "mygroup" 的 Command 对象的详细信息
            - ``#cmd >mygroup`` : 一个参数，列出所有 group 名为 "mygroup" 或以 "mygroup." 开头的下级组（子组，比如 mygroup.subgroup1, mygroup.subgroup2 等）内的 Command 对象的详细信息
            - ``#cmd my_cmd on`` : 两个参数，启用id为my_cmd的Command对象（enabled = True）
            - ``#cmd my_cmd off`` : 两个参数， 禁用id为my_cmd的Command对象（enabled = False）
            - ``#cmd my_cmd del`` : 两个参数，删除id为my_cmd的Command对象
            - ``#cmd =mygroup on`` : 两个参数，启用所有 group 名为 "mygroup" 的 Command 对象
            - ``#cmd >mygroup off`` : 两个参数，禁用所有 group 名为 "mygroup" 或以 "mygroup." 开头的下级组（子组，比如 mygroup.subgroup1, mygroup.subgroup2 等）内的 Command 对象

        相关命令:
            - #alias
            - #trigger
            - #timer
        """

        self._handle_objs(Command, self._commands, *code.code[2:])

    def handle_trigger(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #trigger / #tri / #action 的执行函数，操作触发器。该命令可以不带参数、带一个参数或者两个参数。
        该函数不应该在代码中直接调用。

        使用:
            - #tri: 显示本会话所有触发器
            - #tri {tri_id}: 显示本会话中id为{tri_id}的触发器信息
            - #tri {tri_id} {on/off/del}: 使能/禁用/删除本会话中id为{tri_id}的触发器
            - #tri [>=]{groupname}: 显示本会话中组名为{groupname}（当为=时）及其子组（当为>时）的所有触发器
            - #tri [>=]{groupname} {on/off/del}: 使能/禁用/删除本会话中组名为groupname（当为=时）及其子组（当为>时）的所有触发器
            - #tri {pattern} {code}: 创建一个新触发器，匹配为{pattern}，匹配时执行{code}
            - 触发器的code中，可以使用%line代表行，%1~%9代表捕获信息

        参数:
            :tri_id:  触发器Trigger的id
            :[>=]:    二者选择其一，标记第二个参数为组名，且指定是否包含子组。当为=时，表示仅指定组，当为>时，表示指定组及其子组。
            :groupname: 组名，即 trigger 的 group 属性
            :on:      使能
            :off:     禁用
            :del:     删除
            :pattern: 触发器的匹配模式，应为合法的Python正则表达式
            :code:    触发成功时执行的内容

        示例:
            - ``#tri``: 无参数, 打印列出当前会话中所有的触发器清单
            - ``#tri my_tri``: 一个参数, 列出id为my_tri的Trigger对象的详细信息
            - ``#tri =mygroup``: 一个参数，列出所有 group 名为 "mygroup" 的 Trigger 对象的详细信息
            - ``#tri >mygroup``: 一个参数，列出所有 group 名为 "mygroup" 或以 "mygroup." 开头的下级组（子组，比如 mygroup.subgroup1, mygroup.subgroup2 等）内的 Trigger 对象的详细信息
            - ``#tri my_tri on``: 两个参数，启用id为my_tri的Trigger对象（enabled = True）
            - ``#tri my_tri off``: 两个参数， 禁用id为my_tri的Trigger对象（enabled = False）
            - ``#tri my_tri del``: 两个参数，删除id为my_tri的Trigger对象
            - ``#tri =mygroup on``: 两个参数，启用所有 group 名为 "mygroup" 的 Trigger 对象
            - ``#tri >mygroup off``: 两个参数，禁用所有 group 名为 "mygroup" 或以 "mygroup." 开头的下级组（子组，比如 mygroup.subgroup1, mygroup.subgroup2 等）内的 Trigger 对象
            - ``#tri {^[> ]*段誉脚下一个不稳.+} {get duan}``: 两个参数，新增创建一个Trigger对象。当段誉被打倒的时刻把他背起来。

        相关命令:
            - #alias
            - #timer
            - #command
        """

        self._handle_objs(Trigger, self._triggers, *code.code[2:])

    def handle_task(self, code: Optional[CodeLine] = None, *args, **kwargs):
        """
        嵌入命令 #task 的执行函数，显示当前管理的所有任务清单（仅用于调试）。
        该函数不应该在代码中直接调用。

        注意：
            当管理任务很多时，该指令会影响系统响应。
        """

        title = f"  Tasks LIST IN SESSION {self.name}  "

        # 只推语义数据（title + repr 列表），排版交给前端：
        # 前端按本地终端列数居中画框线，后端硬编码 LINE_LENGTH 在窄窗口会错位。
        # 通道：SESSION_VIEW —— 进终端，但不进 TraceHistory、不占 seq、不被补发重放。
        self.publishSessionView(
            {
                "kind": "obj_list",
                "title": title,
                "items": [
                    repr(task) for task in self._tasks
                ],
            }
        )


    def handle_ignore(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #ignore / #ig, #t+ / #t- 的执行函数，处理使能/禁用状态。
        该函数不应该在代码中直接调用。

        使用:
            - #ig: 切换触发器全局使能/禁用状态
            - #t+ [>=]{group}: 使能{group}组内的所有对象，包括别名、触发器、命令、定时器、GMCPTrigger等
            - #t- [>=]{group}: 禁用{group}组内的所有对象，包括别名、触发器、命令、定时器、GMCPTrigger等

        参数:
            :group:  组名。可以在组名前带 '=', '>' 表示对当前组生效或对当前组及子组同时生效。当省略 >/= 时，相当于 =，即仅对当前组生效。

        示例:
            - ``#ig``: 切换全局触发器的使能/禁用状态。为禁用时，状态栏右下角会显示“全局已禁用”
            - ``#t+ mygroup``: 使能名称为 mygroup 的组内的所有对象，包括别名、触发器、命令、定时器、GMCPTrigger等
            - ``#t- mygroup``: 禁用名称为 mygroup 的组内的所有对象，包括别名、触发器、命令、定时器、GMCPTrigger等
            - ``#t+ >mygroup``: 使能名称为 mygroup 的组及子组（所有以 mygroup. 开头的其他组，如 mygroup.subgroup）内的所有对象，包括别名、触发器、命令、定时器、GMCPTrigger等

        注意:
            使用#t+/#t-调用时，相当于enableGroup传递的默认参数，即subgroup为True, 且types为所有类型。

        相关命令:
            - #trigger
            - #alias
            - #timer
        """
        if len(code.code) >= 2:
            cmd = code.code[1].lower()
            if cmd in ("ig", "ignore"):
                new_value = not self._ignore
                self.set_ignore(new_value)
                if new_value:
                    self.info(t("ignore.on"))
                else:
                    self.info(t("ignore.off"))
            elif cmd == "t+":
                if code.length <= 2:
                    self.warning(t("group.enable.incorrect"))
                    return

                groupname = code.code[2]
                # 组名支持=, >两种，分别代表仅当前组组，当前组及子组
                # #t+、t-不指定 >, =时，按 = 处理
                if groupname.startswith(">"):
                    cnts = self.enableGroup(groupname[1:])
                elif groupname.startswith("="):
                    cnts = self.enableGroup(groupname[1:], subgroup=False)
                else:
                    cnts = self.enableGroup(groupname, subgroup=False)

                self.info(
                    t(
                        "goup.enabled",
                        group=groupname,
                        aliases=cnts[0],
                        triggers=cnts[1],
                        commands=cnts[2],
                        timers=cnts[3],
                        gmcptiggers=cnts[4],
                        watchers=cnts[5],
                    )
                )

            elif cmd == "t-":
                if code.length <= 2:
                    self.warning(t("group.disable.incorrect"))
                    return

                groupname = code.code[2]
                if groupname.startswith(">"):
                    cnts = self.enableGroup(groupname[1:], False)
                elif groupname.startswith("="):
                    cnts = self.enableGroup(groupname[1:], False, subgroup=False)
                else:
                    cnts = self.enableGroup(groupname, False)

                self.info(
                    t(
                        "goup.disabled",
                        group=groupname,
                        aliases=cnts[0],
                        triggers=cnts[1],
                        commands=cnts[2],
                        timers=cnts[3],
                        gmcptiggers=cnts[4],
                        watchers=cnts[5],
                    )
                )

    def handle_repeat(self, code: Optional[CodeLine] = None, *args, **kwargs):
        """
        嵌入命令 #repeat / #rep 的执行函数，重复向session输出上一次人工输入的命令。
        该函数不应该在代码中直接调用。

        使用:
            - #repeat

        注:
            这条命令并没有啥实质性应用场景
        """

        if self.connected and self.last_command:
            self.exec_command(self.last_command)
        else:
            self.info(t("repeat.invalid"))

    async def handle_num(self, times, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #{num} 的执行函数，重复执行多次命令。
        该函数不应该在代码中直接调用。

        使用:
            - #{num} {code}: 执行code代码num次
            - {num}必须大于等于1
            - 该命令可以嵌套使用

        参数:
            :num:  重复执行的次数
            :code: 重复执行的代码

        示例:
            - ``#3 get m1b from nang`` : 从锦囊中取出3次地*木灵
            - ``#3 {#3 get m1b from nang;#wa 500;combine gem;#wa 4000};xixi`` : 执行三次合并地*木灵宝石的操作，中间留够延时等待时间，全部结束后发出xixi。

        相关命令:
            - #all
            - #session
        """

        cmd = CodeBlock(
            " ".join(code.code[2:]),
            var_eval=self.context.client.var_eval,
        )

        if self.connected:
            for i in range(0, times):
                await cmd.async_execute(self, *args, **kwargs)

    def handle_gmcp(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #gmcp 的执行函数，操作GMCPTrigger。该命令可以不带参数、带一个参数或者两个参数。
        该函数不应该在代码中直接调用。

        使用:
            - #gmcp: 显示本会话所有GMCPTrigger
            - #gmcp {gmcp_key}: 显示本会话中name为{gmcp_key}的GMCPTrigger信息
            - #gmcp {gmcp_key} {on/off/del}: 使能/禁用/删除本会话中name为{gmcp_key}的GMCPTrigger
            - #gmcp [>=]{groupname}: 显示本会话中组名为{groupname}（当为=时）及其子组（当为>时）的所有GMCPTrigger
            - #gmcp [>=]{groupname} {on/off/del}: 使能/禁用/删除本会话中group为{groupname}的GMCPTrigger
            - 由于GMCPTrigger的特殊性，其只能使用脚本代码创建

        参数:
            :gmcp_key:  GMCPTrigger的关键字name
            :>/=:     二者选择其一，标记第二个参数为组名，且指定是否包含子组。当为=时，表示仅指定组，当为>时，表示指定组及其子组。
            :groupname: 组名，即 gmcp 的 group 属性。虽然GMCP大概率不会使用group，但仍支持此功能。
            :on:      使能
            :off:     禁用
            :del:     删除

        示例:
            - ``#gmcp`` : 无参数, 打印列出当前会话中所有的命令清单
            - ``#gmcp GMCP.Move`` : 一个参数, 列出名称为 GMCP.Move 的 GMCPTrigger 对象的详细信息
            - ``#gmcp GMCP.Move on`` : 两个参数，启用名称为 GMCP.Move 的 GMCPTrigger 对象（enabled = True）
            - ``#gmcp GMCP.Move off`` : 两个参数， 禁用名称为 GMCP.Move 的 GMCPTrigger 对象（enabled = False）
            - ``#gmcp GMCP.Move del`` : 两个参数，删除名称为 GMCP.Move 的 GMCPTrigger 对象

        相关命令:
            - #alias
            - #trigger
            - #timer
        """

        self._handle_objs(GMCPTrigger, self._gmcp, *code.code[2:])

    def handle_message(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #message / #mess 的执行函数，弹出对话框显示给定信息。
        该函数不应该在代码中直接调用。

        使用:
            - #mess {msg}: 以弹出对话框显示{msg}指定的信息

        参数:
            :msg:  需弹出的显示信息

        示例:
            - ``#mess 这是一行测试`` : 使用弹出窗口显示“这是一行测试”
            - ``#mess %line`` : 使用弹出窗口显示系统变量%line的值
        """

        title = t("window.title", session=self.name)

        new_cmd_text, _ = code.expand(self, *args, **kwargs)
        index = new_cmd_text.find(" ")
        text = new_cmd_text[index + 1 :] if index >= 0 else ""
        if not text.strip():
            return
        if len(text.encode("utf-8")) > MESSAGE_TEXT_MAX_BYTES:
            logger.warning(
                "弹窗消息超过长度上限，已忽略（会话 %s）", self.name
            )
            return
        self._publisher.publish_message_show(
            dialog_id=uuid4().hex,
            session=self.name,
            title=title,
            text=text,
        )

    def handle_all(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #all 的执行函数，向所有会话发送统一命令。
        该函数不应该在代码中直接调用。

        使用:
            - #all {code}: 向所有会话发送code命令

        参数:
            :code: 重复执行的代码

        示例:
            - ``#all #cls`` : 所有会话统一执行#cls命令
            - ``#all quit`` : 所有会话的角色统一执行quit退出

        相关命令:
            - #num
            - #session
        """

        new_cmd = " ".join(code.code[2:])
        for ss in self.application.sessions.values():
            if isinstance(ss, Session):
                ss.exec_command(new_cmd)

    def clean(self):
        """
        清除会话有关任务项和事件标识，具体包括：

        - 复位所有可能包含异步操作的对象，包括定时器、触发器、别名、GMCP触发器、命令
        - 取消所有由本会话管理但仍未完成的任务
        - 清空会话管理的所有任务
        """
        try:
            # 加载时，取消所有任务，复位所有含async的对象, 保留变量
            for tm in self._timers.values():
                if isinstance(tm, Timer):
                    tm.reset()

            for tri in self._triggers.values():
                if isinstance(tri, Trigger):
                    tri.reset()

            for ali in self._aliases.values():
                if isinstance(ali, Alias):
                    ali.reset()

            for gmcp in self._gmcp.values():
                if isinstance(gmcp, GMCPTrigger):
                    gmcp.reset()

            for cmd in self._commands.values():
                if isinstance(cmd, Command):
                    cmd.reset()

            for task in self._tasks:
                if isinstance(task, asyncio.Task) and (not task.done()):
                    task.cancel()

            self._tasks.clear()
        except asyncio.CancelledError:
            pass

    def destroy(self):
        """
        销毁会话的订阅状态：反注册全部条件订阅并清空注册表。

        **必须**在会话销毁时调用：``Watcher`` 订阅的是**应用级**事件总线，
        不退订会让会话被总线引用住、无法回收。

        注意与 ``clean()`` 的区别：``clean()`` 在**断线重连**时也会被调用，
        因此**不能**在那里反注册 watcher（否则重连后模块里的条件订阅就失效了）。
        """
        watchers = getattr(self, "_watchers", None)
        if watchers is not None:
            for wri in list(watchers.values()):
                if isinstance(wri, Watcher):
                    wri.reset()

            watchers.clear()

        registry = getattr(self, "_watcher_registry", None)
        if registry is not None:
            registry.clear()

        # 退订应用级总线上的变量变化订阅（否则持久化端口与会话互相引用住）
        sub = getattr(self, "_var_change_sub", None)
        if sub is not None:
            try:
                sub.unsubscribe()
            except Exception:  # noqa: BLE001
                pass
            self._var_change_sub = None

    def reset(self):
        """
        复位：清除所有异步项和等待对象，卸载所有模块，清除所有会话有关对象。
        """
        self.clean()

        modules = self._modules.values()
        self.unload_module(modules)

        # 程序化创建的 watcher 不属于任何模块，需显式反注册
        self.destroy()

        self._timers.clear()
        self._commands.clear()
        self._triggers.clear()
        self._gmcp.clear()
        self._aliases.clear()
        self._variables.clear()
        # 会话复位 = 重新开始：历史一并清空（否则「已稳定 T 秒」会拿旧历史误判）
        self._variables.reset_history()
        self._tasks.clear()

        # 复位会 destroy 退订；复位后会话继续存活，重新挂上变量变化订阅
        self._subscribe_persistence_changes()

    def load_module(self, module_names):
        """
        模块加载函数。

        :param module_names: 要加载的模块清单。为元组/列表时，加载指定名称的系列模块，当名称为字符串时，加载单个模块。

        示例:
            - session.load_module('mymodule'):  加载名为mymodule.py文件对应的模块
            - session.load_modules(['mymod1', 'mymod2']): 依次加载mymod1.py与mymod2.py文件对应的模块
        """
        if isinstance(module_names, (list, tuple)):
            for mod in module_names:
                mod = mod.strip()
                self._load_module(mod)

        elif isinstance(module_names, str):
            mod = module_names.strip()
            self._load_module(mod)

    @exception
    def _load_module(self, module_name):
        "加载指定名称模块"

        if module_name in self.application.plugins.keys():
            plugin = self.application.plugins[module_name]
            if isinstance(plugin, Plugins):
                plugin.onSessionCreate(self)
                self.info(t("plugins.loaded", module=module_name))

        elif module_name not in self._modules.keys():
            self._modules[module_name] = ModuleInfo(module_name, self)

        else:
            mod = self._modules[module_name]
            if isinstance(mod, ModuleInfo):
                mod.reload()

    @exception
    def unload_module(self, module_names):
        """
        模块卸载函数。卸载模块时，将自动调用模块中名称为IConfig对象的unload方法。

        一般使用 #unload 命令来卸载模块，而不是在脚本中使用 unload_module 函数来卸载模块

        :param module_names: 要卸载的模块清单。为元组/列表时，卸载指定名称的系列模块，当名称为字符串时，卸载单个模块。
        """

        if isinstance(module_names, (list, tuple)):
            for mod in module_names:
                mod = mod.strip()
                self._unload_module(mod)

        elif isinstance(module_names, str):
            mod = module_names.strip()
            self._unload_module(mod)

    def _unload_module(self, module_name):
        "卸载指定名称模块。卸载支持需要模块的IConfig对象实现 __unload__ 或 unload 方法"
        if module_name in self._modules.keys():
            mod = self._modules.pop(module_name)
            if isinstance(mod, ModuleInfo):
                mod.unload()

        elif module_name in self.application.plugins.keys():
            plugin = self.application.plugins[module_name]
            if isinstance(plugin, Plugins):
                plugin.onSessionDestroy(self)
                self.info(t("plugins.unloaded", module=module_name))

        else:
            self.warning(t("module.not.loaded", module=module_name))

    def reload_module(self, module_names=None):
        """
        模块重新加载函数。

        一般使用 #reload 命令来重新加载模块，而不是在脚本中使用 reload_module 函数来重新加载模块

        :param module_names: 要重新加载的模块清单。为元组/列表时，卸载指定名称的系列模块，当名称为字符串时，卸载单个模块。当不指定时，重新加载所有已加载模块。
        """
        if module_names is None:
            for module in list(self._modules.values()):
                if isinstance(module, ModuleInfo):
                    module.reload()

            self.info(t("module.all.loaded"))

        elif isinstance(module_names, (list, tuple)):
            for mod in module_names:
                mod = mod.strip()
                if mod in self._modules.keys():
                    module = self._modules[mod]
                    if isinstance(module, ModuleInfo):
                        module.reload()
                else:
                    self.warning(t("module.not.loaded", module=mod))

        elif isinstance(module_names, str):
            if module_names in self._modules.keys():
                module = self._modules[module_names]
                if isinstance(module, ModuleInfo):
                    module.reload()
            else:
                self.warning(t("module.not.loaded", module=module_names))

    def handle_load(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #load 的执行函数，为当前会话执行模块加载操作。当要加载多个模块时，使用空格或英文逗号隔开。
        该函数不应该在代码中直接调用。

        使用:
            - #load {mod1}: 加载指定名称的模块
            - #load {mod1} {mod2} ... {modn}: 加载指定名称的多个模块
            - #load {mod1},{mod2},...{modn}: 加载指定名称的多个模块
            - 注: 多个模块加载时，将依次逐个加载。因此若模块之间有依赖关系请注意先后顺序

        参数:
            :modx: 模块名称

        示例:
            - ``#load myscript`` : 加载myscript模块，首先会从执行PyMUD应用的当前目录下查找myscript.py文件并进行加载
            - ``#load pymud.pkuxkx`` : 加载pymud.pkuxkx模块。相当于脚本中的 import pymud.pkuxkx 命令
            - ``#load myscript1 myscript2`` : 依次加载myscript1和myscript2模块
            - ``#load myscript1,myscript2`` : 多个脚本之间也可以用逗号分隔

        相关命令:
            - #unload
            - #reload
            - #module
        """

        modules = ",".join(code.code[2:]).split(",")
        self.load_module(modules)

    def handle_reload(self, code: Optional[CodeLine] = None, *args, **kwargs):
        """
        嵌入命令 #reload 的执行函数，重新加载模块/插件。
        该函数不应该在代码中直接调用。

        使用:
            - #reload: 重新加载所有已加载模块
            - #reload {modname}: 重新加载名称为modname的模块
            - #reload {plugins}: 重新加载名称为plugins的插件
            - #reload {mod1} {mod2} ... {modn}: 重新加载指定名称的多个模块/插件
            - #reload {mod1},{mod2},...{modn}: 重新加载指定名称的多个模块/插件

        参数:
            :modname: 模块名称
            :plugins: 插件名称
            :modn:    模块名称

        注意:
            1. #reload只能重新加载#load方式加载的模块（包括在pymud.cfg中指定的），但不能重新加载import xxx导入的模块。
            2. 若加载的模块脚本中有语法错误，#reload可能无法生效。此时需要退出PyMUD重新打开
            3. 若加载时依次加载了不同模块，且模块之间存在依赖关系，那么重新加载时，应按原依赖关系顺序逐个重新加载，否则容易找不到依赖或依赖出错

        示例:
            - ``#reload`` : 重新加载所有已加载模块
            - ``#reload mymodule`` : 重新加载名为mymodule的模块
            - ``#reload myplugins`` : 重新加载名为myplugins的插件
            - ``#reload mymodule myplugins`` : 重新加载名为mymodule的模块和名为myplugins的插件。

        相关命令:
            - #load
            - #unload
            - #module
        """

        args = list()
        if isinstance(code, CodeLine):
            args = code.code[2:]

        if len(args) == 0:
            self.reload_module()

        elif len(args) >= 1:
            modules = ",".join(args).split(",")
            for mod in modules:
                mod = mod.strip()
                if mod in self._modules.keys():
                    self.reload_module(mod)

                elif mod in self.plugins.keys():
                    self.application.reload_plugin(self.plugins[mod])
                    self.info(t("plugins.reloaded", module=mod))
                else:
                    self.warning(t("module.name.not.found", name=mod))

    def handle_unload(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #unload 的执行函数，卸载模块。
        该函数不应该在代码中直接调用。

        使用:
            - #unload {modname}: 卸载指定名称的已加载模块
            - #unload {mod1} {mod2} ... {modn}: 卸载指定名称的多个模块/插件
            - #unload {mod1},{mod2},...{modn}: 卸载加载指定名称的多个模块/插件
            - 注意: 卸载模块时并不会自动清理模块所创建的对象，而是调用模块IConfig对象的unload方法，
              若需要清理模块创建的对象，请将清理工作代码显式放在此方法中 。

        参数:
            :modname: 模块名称
            :modn:    模块名称

        示例:
            - ``#unload mymodule``: 卸载名为mymodule的模块（并调用其中IConfig对象的unload方法【若有】）

        相关命令:
            - #load
            - #reload
            - #module
        """

        args = code.code[2:]

        if len(args) == 0:
            modules = self._modules.values()
            self.unload_module(modules)
            self.reset()

        elif len(args) >= 1:
            modules = ",".join(args).split(",")
            self.unload_module(modules)

    def handle_modules(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #modules / #mods 的执行函数，显示加载模块清单。该命令不带参数。
        该函数不应该在代码中直接调用。

        使用:
            - #mods: 显示当前会话所加载的所有模块清单

        相关命令:
            - #load
            - #unload
            - #reload
        """

        args = code.code[2:]

        if len(args) == 0:
            count = len(self._modules.keys())
            if count == 0:
                self.info(t("module.empty"), "MODULES")
            else:
                self.info(
                    t(
                        "module.list", count = count, modules = list(self._modules.keys()).__repr__()
                    )
                )

        elif len(args) >= 1:
            modules = ",".join(args).split(",")
            for mod in modules:
                if mod in self._modules.keys():
                    module = self._modules[mod]
                    if isinstance(module, ModuleInfo):
                        if module.ismainmodule:
                            self.info(
                                t(
                                    "module.configuration",
                                    module=module.name,
                                    configurations=",".join(
                                        module.config.keys()
                                    ),
                                )
                            )
                        else:
                            self.info(t("module.is.submodule", module=module.name))

                else:
                    self.info(t("module.not.loaded", module=mod))

    def handle_reset(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #reset 的执行函数，复位全部脚本。该命令不带参数。
        复位操作将复位所有的触发器、命令、未完成的任务，并清空所有触发器、命令、别名、变量。
        该函数不应该在代码中直接调用。

        使用:
            - #reset: 复位全部脚本

        相关命令:
            - #load
            - #unload
            - #reload
        """

        self.reset()

    def handle_persist(self, code: Optional[CodeLine] = None, *args, **kwargs):
        """
        嵌入命令 #persist 的执行函数，控制当前会话的持久化写入（运行期开关）。

        使用:
            - ``#persist`` / ``#persist status`` : 查看当前持久化状态
            - ``#persist on`` : 开启本会话持久化写入
            - ``#persist off`` : 关闭本会话持久化写入（关闭期间不落 trace / 变量 / 变更日志）
        """
        args_list = list(code.code[2:]) if isinstance(code, CodeLine) else []
        persistence = getattr(self, "_persistence", None)
        if persistence is None:
            self.info(t("persist.unavailable"))
            return
        action = args_list[0].lower() if args_list else "status"
        if action == "on":
            persistence.set_enabled(True)
            self.info(t("persist.turned.on"))
        elif action == "off":
            persistence.set_enabled(False)
            self.info(t("persist.turned.off"))
        elif action == "status":
            self.info(
                t("persist.status.on") if persistence.enabled else t("persist.status.off")
            )
        else:
            self.info(t("persist.usage"))

    def handle_save(self, code: Optional[CodeLine] = None, *args, **kwargs):
        """
        嵌入命令 #save 的执行函数，保存当前会话变量（系统变量和临时变量除外）至会话库（SQLite）。该命令不带参数。
        系统变量包括 %line, %copy 和 %raw 三个，临时变量是指变量名已下划线开头的变量
        该函数不应该在代码中直接调用。

        使用:
            - #save: 保存当前会话变量

        注意:
            1. 所有持久化统一写入会话 SQLite 库（``persistence.dir`` 下 ``{slug}.db``，旧 ``session.db`` 布局自动迁移）
            2. 变量值以 pickle BLOB 保存，因此所有变量都应是类型自省的
            3. 虽然变量支持所有的Python类型，但是仍然建议仅在变量中使用可以序列化的类型。
            4. namedtuple不建议使用，因为加载后在类型匹配比较时会失败，不认为两个相同定义的namedtuple是同一种类型。

        相关命令:
            - #variable
        """

        persistence = getattr(self, "_persistence", None)
        if persistence is None:
            self.info(t("persist.unavailable"))
            return

        saved = self._exportable_variables()
        persistence.snapshot_variables(saved)
        self.info(t("variables.saved", file=self._persistence_file_name()))

    def handle_clear(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #clear / #cls 的执行函数，清空当前会话缓冲与显示。
        该函数不应该在代码中直接调用。

        使用:
            - #cls: 清空当前会话缓冲及显示
        """

        self._traces.clear()
        _emit_lazy_event(
            self._publisher,
            self.name,
            EventType.APP_CONTROL,
            lambda: json.dumps({"action": "clear"}),
        )

    def trigger_test(self, testtype:str, lines: List[str]):
        """
        测试触发器的函数。该函数不应该在代码中直接调用。

        :param testtype: 测试类型，支持 "show"、"test"、"echo" 三种
        :param line: 需要测试的文本行
        :return: 返回一个字典，包含三个项目，分别是触发的使能触发器正常触发结果、被阻止的触发器的触发结果和未使能触发器的触发结果
        """

        enabled: list[dict] = []
        blocked: list[dict] = []
        disabled: list[dict] = []

        docallback = False
        if testtype == "test":
            docallback = True
            
        tris_enabled = [
            tri
            for tri in self._triggers.values()
            if isinstance(tri, Trigger) and tri.enabled
        ]
        tris_enabled.sort(key=lambda tri: tri.priority)

        tris_disabled = [
            tri
            for tri in self._triggers.values()
            if isinstance(tri, Trigger) and not tri.enabled
        ]
        tris_disabled.sort(key=lambda tri: tri.priority)

        for line in lines:
            if testtype == "echo":
                self.onServerData(line + self.newline_cli)
                continue

            block = False
            tri_line = self.getPlainText(line, True)

            for tri in tris_enabled:
                if tri.raw:
                    state = tri.match(line, docallback=docallback)
                else:
                    state = tri.match(tri_line, docallback=docallback)

                if state and (state.result == Trigger.SUCCESS):
                    if not block:
                        enabled.append(TriggeredInfo(
                            id = state.id,
                            wildcards = list(state.wildcards),
                            group = str(tri.group),
                            patterns = tri.patterns,
                        ).model_dump())
                        if not tri.keepEval:
                            block = True
                    else:
                        blocked.append(TriggeredInfo(
                            id = state.id,
                            wildcards = list(state.wildcards),
                            group = str(tri.group),
                            patterns = tri.patterns,
                        ).model_dump())


            for tri in tris_disabled:
                if tri.raw:
                    state = tri.match(line, docallback=docallback)
                else:
                    state = tri.match(tri_line, docallback=docallback)

                if state and (state.result == Trigger.SUCCESS):
                    disabled.append(TriggeredInfo(
                        id = state.id,
                        wildcards = list(state.wildcards),
                        group = str(tri.group),
                        patterns = tri.patterns,
                    ).model_dump())

        return {
            "kind": "trigger_test",
            "type": testtype,
            "lines": lines,
            "enabled": enabled,
            "blocked": blocked,
            "disabled": disabled,
        }
        

    @exception
    def handle_test(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #test / #show / #echo 的执行函数，触发器测试命令。类似于zmud的#show命令。
        该函数不应该在代码中直接调用。

        使用:
            - #show {some_text}: 测试收到服务器{some_text}时的触发器响应情况。此时，触发器不会真的响应。
            - #test {some_test}: 与#show 的差异是，若存在匹配的触发器，无论其是否被使能，该触发器均会实际响应。
            - #echo {some_text}: 模拟收到服务器 {some_text}的情况，触发器按正常情况响应，但不会显示测试结果。

        示例:
            - ``#show 你深深吸了口气，站了起来。`` ： 模拟收到服务器“你深深吸了口气，站了起来。”时的情况进行触发测试（仅显示触发测试情况）
            - ``#test %copy``: 复制一句话，模拟服务器再次收到复制的这句内容时的情况进行触发器测试
            - ``#test 你深深吸了口气，站了起来。`` ： 模拟收到服务器“你深深吸了口气，站了起来。”时的情况进行触发测试（会实际导致触发器动作）
            - ``#echo 你深深吸了口气，站了起来。`` ： 模拟收到服务器“你深深吸了口气，站了起来。”时的情况进行触发测试（不会显示测试结果）

        注意:
            - #show命令测试触发器时，触发器不会真的响应。
            - #test命令测试触发器时，触发器无论是否使能，均会真的响应。
            - #echo命令可以用来人工激发触发器。
        """
        if len(code.code) < 2:
            return

        cmd = code.code[1].lower()

        new_cmd_text, new_code = code.expand(self, *args, **kwargs)
        line = new_cmd_text[6:]  # 取出#test 之后的所有内容

        if "\n" in line:
            lines = line.split("\n")
        else:
            lines = []
            lines.append(line)

        
        self.publishSessionView(self.trigger_test(cmd, lines))

        
        # info_all = []
        # info_enabled = []  # 组织好每一行显示的内容之后，统一输出，不逐行info
        # info_disabled = []
        # triggered = 0
        # triggered_enabled = 0
        # triggered_disabled = 0

        # tris_enabled = [
        #     tri
        #     for tri in self._triggers.values()
        #     if isinstance(tri, Trigger) and tri.enabled
        # ]
        # tris_enabled.sort(key=lambda tri: tri.priority)

        # tris_disabled = [
        #     tri
        #     for tri in self._triggers.values()
        #     if isinstance(tri, Trigger) and not tri.enabled
        # ]
        # tris_disabled.sort(key=lambda tri: tri.priority)

        # for raw_line in lines:
        #     # echo 模式下，直接将原始数据输出到窗口，并进行触发测试
        #     if cmd == "echo":
        #         self.onServerData(raw_line + self.newline_cli)

        #     tri_line = self.getPlainText(raw_line)

        #     block = False
        #     for tri in tris_enabled:
        #         if tri.raw:
        #             state = tri.match(raw_line, docallback=docallback)
        #         else:
        #             state = tri.match(tri_line, docallback=docallback)

        #         if state and (state.result == Trigger.SUCCESS):
        #             triggered_enabled += 1
        #             if not block:
        #                 triggered += 1
        #                 info_enabled.append(
        #                     t("trigger.test.enabled", tri = tri.__detailed__())
        #                 )
        #                 info_enabled.append(
        #                     t("trigger.test.wildcards", wildcards = state.wildcards)
        #                 )

        #                 if (
        #                     not tri.keepEval
        #                 ):  # 非持续匹配的trigger，匹配成功后停止检测后续Trigger
        #                     info_enabled.append(
        #                         t(
        #                             "trigger.test.keepEval.disabled",
        #                             start = self.application.settings.styles.WARN_STYLE,
        #                             end = self.application.settings.styles.CLR_STYLE,
        #                         )
        #                     )
        #                     # info_enabled.append(f"      {Settings.WARN_STYLE}该触发器未开启keepEval, 会阻止后续触发器。{Settings.CLR_STYLE}")
        #                     block = True
        #             else:
        #                 info_enabled.append(
        #                     t(
        #                         "trigger.test.ignored",
        #                         tri = tri.__detailed__(),
        #                         start = self.application.settings.styles.WARN_STYLE,
        #                         end = self.application.settings.styles.CLR_STYLE,
        #                     )
        #                 )
        #                 # info_enabled.append(f"    {Settings.WARN_STYLE}{tri.__detailed__()} 可以触发，但由于优先级与keepEval设定，触发器不会触发。{Settings.CLR_STYLE}")

        #     if cmd != "echo":
        #         for tri in tris_disabled:
        #             if tri.raw:
        #                 state = tri.match(raw_line, docallback=docallback)
        #             else:
        #                 state = tri.match(tri_line, docallback=docallback)

        #             if state and (state.result == Trigger.SUCCESS):
        #                 triggered_disabled += 1
        #                 # info_disabled.append(f"    {tri.__detailed__()} 可以匹配触发。")
        #                 info_disabled.append(
        #                     t("trigger.test.disabled", tri = tri.__detailed__())
        #                 )

        #         if triggered_enabled + triggered_disabled == 0:
        #             info_all.append("")

        # if cmd != "echo":
        #     if triggered_enabled == 0:
        #         info_enabled.insert(
        #             0, t("trigger.test.enabled.summary0", style = self.application.settings.styles.INFO_STYLE)
        #         )
        #         # info_enabled.insert(0, f"{Settings.INFO_STYLE}  使能的触发器中，没有可以触发的。")
        #     elif triggered < triggered_enabled:
        #         info_enabled.insert(
        #             0,
        #             t(
        #                 "trigger.test.enabled.summary1",
        #                 style = self.application.settings.styles.INFO_STYLE,
        #                 triggered_enabled = triggered_enabled,
        #                 count = triggered,
        #                 not_triggered = triggered_enabled - triggered,
        #             ),
        #         )
        #         # info_enabled.insert(0, f"{Settings.INFO_STYLE}  使能的触发器中，共有 {triggered_enabled} 个可以触发，实际触发 {triggered} 个，另有 {triggered_enabled - triggered} 个由于 keepEval 原因实际不会触发。")
        #     else:
        #         info_enabled.insert(
        #             0,
        #             t(
        #                 "trigger.test.enabled.summary2",
        #                 style = self.application.settings.styles.INFO_STYLE,
        #                 count = triggered_enabled
        #             ),
        #         )
        #         # info_enabled.insert(0, f"{Settings.INFO_STYLE}  使能的触发器中，共有 {triggered_enabled} 个全部可以被正常触发。")

        #     if triggered_disabled > 0:
        #         info_disabled.insert(
        #             0,
        #             t(
        #                 "trigger.test.disabled.summary0",
        #                 style = self.application.settings.styles.INFO_STYLE,
        #                 count = triggered_disabled
        #             ),
        #         )
        #         # info_disabled.insert(0, f"{Settings.INFO_STYLE}  未使能的触发器中，共有 {triggered_disabled} 个可以匹配。")
        #     else:
        #         info_disabled.insert(
        #             0, t("trigger.test.disabled.summary1", style = self.application.settings.styles.INFO_STYLE)
        #         )
        #         # info_disabled.insert(0, f"{Settings.INFO_STYLE}  未使能触发器，没有可以匹配的。")

        #     info_all.append("")
        #     if triggered_enabled + triggered_disabled == 0:
        #         # info_all.append(f"PYMUD 触发器测试: {'响应模式' if docallback else '测试模式'}")
        #         info_all.append(t("trigger.test.summary0", line = line))
        #         info_all.append(t("trigger.test.summary1"))
        #         # info_all.append(f"  测试内容: {line}")
        #         # info_all.append(f"  测试结果: 没有可以匹配的触发器。")
        #     else:
        #         # info_all.append(f"PYMUD 触发器测试: {'响应模式' if docallback else '测试模式'}")
        #         info_all.append(t("trigger.test.summary2", line = line))
        #         info_all.append(
        #             t(
        #                 "trigger.test.summary3",
        #                 triggered = triggered,
        #                 total = triggered_enabled + triggered_disabled,
        #             )
        #         )
        #         # info_all.append(f"  测试内容: {line}")
        #         # info_all.append(f"  测试结果: 有{triggered}个触发器可以被正常触发，一共有{triggered_enabled + triggered_disabled}个满足匹配触发要求。")
        #         info_all.extend(info_enabled)
        #         info_all.extend(info_disabled)

        #     title = t(
        #         "trigger.test.title", 
        #         mode = t("trigger.test.triggered_mode")  if docallback else t("trigger.test.matched_mode"),
        #     )
        #     # title = f"触发器测试 - {'响应模式' if docallback else '测试模式'}"
        #     self.info("\n".join(info_all), title)
        #     # self.info("PYMUD 触发器测试 完毕")

    def handle_plugins(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #plugins 的执行函数，显示插件信息。该命令可以不带参数、带一个参数。
        该函数不应该在代码中直接调用。

        使用:
            - #plugins: 显示当前会话所加载的所有插件清单
            - #plugins {myplug}: 显示名称为myplug的插件的详细信息

        相关命令:
            - #modules
        """

        args = code.code[2:]

        if len(args) == 0:
            count = len(self.plugins.keys())
            if count == 0:
                self.info(t("plugins.empty"), "PLUGINS")
                # self.info("PYMUD当前并未加载任何插件。", "PLUGINS")
            else:
                self.info(t("plugins.list", count=count), "PLUGINS")
                # self.info(f"PYMUD当前已加载 {count} 个插件，分别为：", "PLUGINS")
                for name, plugin in self.plugins.items():
                    self.info(
                        t(
                            "plugins.info",
                            description=plugin.desc["DESCRIPTION"],
                            version=plugin.desc["VERSION"],
                            author=plugin.desc["AUTHOR"],
                            release_date=plugin.desc["RELEASE_DATE"],
                        ),
                        f"PLUGIN {name}",
                    )

        elif len(args) == 1:
            name = args[0]
            if name in self.plugins.keys():
                plugin = self.plugins[name]
                self.info(
                    t(
                        "plugins.info",
                        description=plugin.desc["DESCRIPTION"],
                        version=plugin.desc["VERSION"],
                        author=plugin.desc["AUTHOR"],
                        release_date=plugin.desc["RELEASE_DATE"],
                    ),
                    f"PLUGIN {name}",
                )


    def handle_replace(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #replace 的执行函数，修改显示内容，将当前行原本显示内容替换为msg显示。不需要增加换行符。
        该函数不应该在代码中直接调用。

        使用:
            - #replace {new_display}: 将当前行显示替换为{new_display}

        参数:
            - :new_display: 替换后的显示，可支持ANSI颜色代码

        示例:
            - ``#replace %raw - 捕获到此行`` : 将捕获的当前行信息后面增加标注

        注意:
            - 应在触发器的同步处理中使用。多行触发器时，替代只替代最后一行。

        相关命令:
            - #gag
        """

        new_text, new_code = code.expand(self, *args, **kwargs)
        self.replace(new_text[9:])

    def handle_gag(self, code: Optional[CodeLine] = None, *args, **kwargs):
        """
        嵌入命令 #gag 的执行函数，在主窗口中不显示当前行内容，一般用于触发器中。
        该函数不应该在代码中直接调用。

        使用:
            - #gag

        注意:
            - 一旦当前行被gag之后，无论如何都不会再显示此行内容，但对应的触发器仍会生效

        相关命令:
            - #replace
        """

        self.display_line = ""

    def handle_py(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #py 的执行函数，执行 Python 语句。
        该函数不应该在代码中直接调用。

        使用:
            - #py {py_code}: 在当前上下文中执行py_code
            - 环境为当前上下文环境，此时self代表当前会话

        示例:
            - ``#py self.info("hello")`` : 相当于在当前会话中调用 ``session.info("hello")``
            - ``#py self.enableGroup("group1", False)`` : 相当于调用 ``session.enableGroup("group1", False)``
        """

        try:
            exec(code.commandText[4:])
        except Exception as e:
            self.error(t("python.exception", error=e))

    def _format_trace_location(self, frame):
        return self.application.memory.format_location(frame)

    def _memory_publish(self, payload: dict) -> None:
        """#mem 的交互输出统一走 session_view（不进 TraceHistory / seq / 持久化）。"""
        self.publishSessionView({"kind": "memory_report", **payload})

    def _memory_notice(self, level: str, message: str) -> None:
        self._memory_publish(
            {"subcommand": "notice", "level": level, "message": message}
        )

    def _memory_stat_payloads(
        self, monitor, stats, *, with_diff: bool = False
    ) -> list[dict]:
        return [
            monitor.stat_payload(stat, with_diff=with_diff) for stat in stats
        ]

    def _memory_parse_positive(self, value: str) -> int | None:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = 0
        if parsed <= 0:
            self._memory_notice(
                "warning", t("memory.invalid_number", value=value)
            )
            return None
        return parsed

    def _memory_show_top(self, monitor, limit: int) -> None:
        if not monitor.is_tracing:
            self._memory_notice("info", t("memory.not_started"))
            return
        self._memory_publish(
            {
                "subcommand": "top",
                "limit": limit,
                "mode": monitor.mode,
                "items": self._memory_stat_payloads(
                    monitor, monitor.top_stats(limit)
                ),
            }
        )

    def _memory_show_diff(self, monitor, limit: int) -> None:
        if not monitor.is_tracing:
            self._memory_notice("info", t("memory.not_started"))
            return
        if not monitor.has_baseline:
            self._memory_notice("warning", t("memory.baseline_missing"))
            return
        self._memory_publish(
            {
                "subcommand": "diff",
                "limit": limit,
                "mode": monitor.mode,
                "items": self._memory_stat_payloads(
                    monitor, monitor.diff_stats(limit), with_diff=True
                ),
            }
        )

    def _memory_sample(self, code: CodeLine, monitor) -> None:
        parts = code.commandText.split(None, 2)
        if len(parts) < 3 or not parts[2].strip():
            self._memory_notice("warning", t("memory.sample.usage"))
            return
        command = parts[2]
        if not monitor.is_tracing:
            self._memory_notice("info", t("memory.not_started"))
            return
        if re.search(r"#mem(?:ory)?\b", command, re.IGNORECASE):
            self._memory_notice("warning", t("memory.sample.forbidden"))
            return

        before_snapshot = monitor.snapshot()
        before_bytes = monitor.traced_memory()[0]
        error: str | None = None
        try:
            # 强制同步执行，确保采样区间覆盖目标命令本身的处理过程
            CodeBlock(
                command, var_eval=self.context.client.var_eval
            ).execute(self, sync=True)
        except Exception as exc:  # noqa: BLE001 - 采样目标异常时仍输出已观测的差异
            error = str(exc)

        after_snapshot = monitor.snapshot()
        if after_snapshot is None:
            self._memory_notice("warning", t("memory.sample.interrupted"))
            return
        after_bytes = monitor.traced_memory()[0]
        stats = monitor.diff_between(before_snapshot, after_snapshot, limit=5)
        payload = {
            "subcommand": "sample",
            "command": command,
            "delta_bytes": int(after_bytes - before_bytes),
            "items": self._memory_stat_payloads(monitor, stats, with_diff=True),
        }
        if error is not None:
            payload["error"] = error
        self._memory_publish(payload)

    def handle_memory(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #memory / #mem 的执行函数，查看或控制进程级内存监控（tracemalloc）。
        该函数不应该在代码中直接调用。

        内存监控是进程级的（整个 pymud 进程共享，不按会话隔离），默认关闭；
        也可以通过配置 memory.enabled 或启动参数 -m 在进程启动时开启。
        开启监控会增加一定的性能开销；运行期 #mem on 启动前已分配的内存不会显示。

        使用:
            - #mem / #mem top [N]: 显示当前内存占用最大的 N 个位置（默认 5）
            - #mem diff [N]: 显示相对基线内存增长最大的 N 个位置（默认 5）
            - #mem reset: 把当前快照设为新基线
            - #mem on|start [nframe]: 启动内存监控并建立基线（默认 10 层栈帧）
            - #mem off|stop: 关闭内存监控
            - #mem filename|lineno|traceback: 切换统计维度为按文件名/行号/调用栈
            - #mem status: 显示监控状态（模式、栈帧深度、当前/峰值内存、基线时间）
            - #mem gc: 执行垃圾回收并报告回收对象数与当前对象数
            - #mem objects [N]: 按类型统计 GC 追踪对象数（默认 20）
            - #mem rss: 显示进程 RSS（非 Linux 平台可能为峰值近似或不可用）
            - #mem sample <command>: 执行一条命令并对比其前后内存变化

        相关命令:
            - #task
            - #py
        """
        args = code.code[2:]
        monitor = self.application.memory

        if len(args) == 0:
            self._memory_show_top(monitor, 5)
            return

        sub = args[0]
        if sub in ("filename", "lineno", "traceback"):
            monitor.set_mode(sub)
            self._memory_notice("info", t("memory.mode", mode=sub))

        elif sub in ("on", "start"):
            nframe = None
            if len(args) >= 2:
                nframe = self._memory_parse_positive(args[1])
                if nframe is None:
                    return
            started = monitor.start(nframe)
            if started:
                self._memory_notice(
                    "info", t("memory.start", frames=monitor.nframe)
                )
            else:
                self._memory_notice(
                    "info", t("memory.already_running", frames=monitor.nframe)
                )

        elif sub in ("off", "stop"):
            if monitor.stop():
                self._memory_notice("info", t("memory.stop"))
            else:
                self._memory_notice("info", t("memory.not_started"))

        elif sub == "status":
            status = monitor.status()
            self._memory_publish(
                {
                    "subcommand": "status",
                    "tracing": status.tracing,
                    "mode": status.mode,
                    "nframe": status.nframe,
                    "current_bytes": status.current_bytes,
                    "peak_bytes": status.peak_bytes,
                    "baseline_at": (
                        status.baseline_at if status.baseline_set else None
                    ),
                }
            )

        elif sub == "reset":
            if monitor.reset_baseline():
                self._memory_notice("info", t("memory.reset"))
            else:
                self._memory_notice("info", t("memory.not_started"))

        elif sub == "top":
            limit = 5
            if len(args) >= 2:
                limit = self._memory_parse_positive(args[1])
                if limit is None:
                    return
            self._memory_show_top(monitor, limit)

        elif sub == "diff":
            limit = 5
            if len(args) >= 2:
                limit = self._memory_parse_positive(args[1])
                if limit is None:
                    return
            self._memory_show_diff(monitor, limit)

        elif sub == "gc":
            collected = monitor.collect_garbage()
            objects = monitor.object_count()
            self._memory_publish(
                {
                    "subcommand": "gc",
                    "collected": collected,
                    "objects": objects,
                }
            )

        elif sub == "objects":
            limit = 20
            if len(args) >= 2:
                limit = self._memory_parse_positive(args[1])
                if limit is None:
                    return
            stats = monitor.object_stats(limit)
            self._memory_publish(
                {
                    "subcommand": "objects",
                    "limit": limit,
                    "items": [
                        {"name": name, "count": count} for name, count in stats
                    ],
                }
            )

        elif sub == "rss":
            rss, approximate = monitor.rss_bytes()
            self._memory_publish(
                {
                    "subcommand": "rss",
                    "available": rss is not None,
                    "rss_bytes": rss,
                    "approximate": bool(approximate) if rss is not None else False,
                }
            )

        elif sub == "sample":
            self._memory_sample(code, monitor)

        else:
            self._memory_notice(
                "warning", t("memory.unknown", arg=sub)
            )

    def handle_info(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #info 的执行函数，使用 session.info 输出一行，主要用于测试。
        该函数不应该在代码中直接调用。

        使用:
            - #info {msg}

        相关命令:
            - #warning
            - #error
        """

        new_text, new_code = code.expand(self, *args, **kwargs)
        self.info(new_text[6:])

    def handle_warning(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #warning 的执行函数，使用 session.warning 输出一行，主要用于测试。
        该函数不应该在代码中直接调用。

        使用:
            - #warning {msg}

        相关命令:
            - #info
            - #error
        """

        new_text, new_code = code.expand(self, *args, **kwargs)
        self.warning(new_text[9:])

    def handle_error(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #error 的执行函数，使用 session.error 输出一行，主要用于测试。
        该函数不应该在代码中直接调用。

        使用:
            - #error {msg}

        相关命令:
            - #info
            - #warning
        """

        new_text, new_code = code.expand(self, *args, **kwargs)
        self.error(new_text[7:])

    def info(self, msg, title=None, style = None):
        """
        使用默认的 terminal.info_style（绿色）输出信息，并自动换行。信息格式类似 [title] msg

        :param msg: 要输出的信息
        :param title: 要显示在前面的标题，不指定时默认为 PYMUD INFO
        :param style: 要输出信息的格式(ANSI)， 默认为 terminal.info_style, \x1b[32m
        """
        title = title or t("info.title")
        style = style or self.application.settings.terminal.info_style
        self._traces.appendInfoMessage(title, msg, "info")

    def warning(self, msg, title=None, style = None):
        """
        使用默认的 terminal.warn_style（黄色）输出信息，并自动换行。信息格式类似 [title] msg

        :param msg: 要输出的信息
        :param title: 要显示在前面的标题，不指定时默认为 PYMUD WARNING
        :param style: 要输出信息的格式(ANSI)， 默认为 terminal.warn_style, \x1b[33m
        """
        title = title or t("warning.title")
        style = style or self.application.settings.terminal.warn_style
        self._traces.appendInfoMessage(title, msg, "warning")

    def error(self, msg, title=None, style = None):
        """
        使用默认的 terminal.err_style（红色）输出信息，并自动换行。信息格式类似 [title] msg

        :param msg: 要输出的信息
        :param title: 要显示在前面的标题，不指定时默认为 PYMUD ERROR
        :param style: 要输出信息的格式(ANSI)， 默认为 terminal.err_style, \x1b[31m
        """
        title = title or t("error.title")
        style = style or self.application.settings.terminal.err_style
        self._traces.appendInfoMessage(title, msg, "error")

    def handle_log(self, code: CodeLine, *args, **kwargs):
        """
        嵌入命令 #log 的执行函数，控制当前会话的记录状态。

        使用:
            - ``#log`` : 查看本会话默认 trace 开关与命名记录器状态
            - ``#log start`` / ``#log stop`` : 开启/关闭默认会话日志
              （即当前会话的运行时 ``trace_enabled`` 开关；不接受 ``-a/-w/-n/-r``）

            - ``#log start <name> [-a|-w|-n] [-r]`` : 启动命名记录器
              记录写入本会话 SQLite 库 ``logger_logs`` 表：
              - ``-a`` 追加（默认）
              - ``-w`` 覆写该记录器默认流旧记录
              - ``-n`` 新建一个时间标签批次，保留历史批次
              - ``-r`` 保留 ANSI 标记（默认剥离）

            - ``#log stop [name]`` : 停止命名记录器（缺省为默认会话日志）
            - ``#log show [name]`` : 汇总本会话库中已有 Logger 日志并提示到回放页查看

        注意:
            - 不再写入 ``log/*.log`` 文件；持久化关闭时记录器不可用
            - 持久化总开关（``#persist off``）会拦截全部记录器写入
            - 默认会话日志的 trace 数据保存于 ``traces`` 表，由回放页「事件回放」查看
        """
        args = list(code.code[2:]) if isinstance(code, CodeLine) else []
        persistence = getattr(self, "_persistence", None)

        def _warn_unavailable(name: str) -> None:
            self.warning(t("logger.persistence.unavailable", logger=name))

        if not args:
            self.info(t("logger.title"))
            if persistence is None:
                _warn_unavailable(self.name)
            else:
                trace_status = t("enabled") if persistence.trace_enabled else t("disabled")
                master = t("enabled") if persistence.enabled else t("disabled")
                state = t("enabled") if self.log.enabled else t("disabled")
                self.info(
                    t(
                        "logger.trace.status",
                        logger=self.log.name,
                        status=state,
                        trace=trace_status,
                        master=master,
                    )
                )
                if self.log.blocked_by_persistence:
                    self.info(t("logger.blocked.master", logger=self.log.name))
            named = [
                item
                for item in self._loggers.values()
                if isinstance(item, Logger) and not item.is_trace_switch
            ]
            for item in sorted(named, key=lambda x: x.name):
                state = t("enabled") if item.enabled else t("disabled")
                raw_name = t("ANSI") if item.raw else t("plain_text")
                self.info(
                    t(
                        "logger.status.named",
                        logger=item.name,
                        status=state,
                        file_mode=item.mode,
                        log_mode=raw_name,
                    )
                )
                if item.blocked_by_persistence:
                    self.info(t("logger.blocked.master", logger=item.name))
            return

        action = args[0].lower()
        rest = args[1:]
        if action not in ("start", "stop", "show"):
            self.warning(t("logger.usage"))
            return

        if rest and not rest[0].startswith("-"):
            name = rest[0]
            flags = rest[1:]
        else:
            name = self.name
            flags = rest

        if action == "start":
            if name == self.name:
                if flags:
                    self.warning(t("logger.trace.noargs"))
                    return
                if persistence is None:
                    _warn_unavailable(self.name)
                    return
                self.log.enabled = True
                if not self.log.enabled:
                    self.warning(t("logger.blocked.master", logger=self.name))
                    return
                now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self.info(t("logger.trace.enabled", time=now))
                return

            invalid = [flag for flag in flags if flag not in ("-a", "-w", "-n", "-r")]
            if invalid:
                self.warning(t("logger.usage"))
                return
            mode = "n" if "-n" in flags else ("w" if "-w" in flags else "a")
            raw = "-r" in flags
            if persistence is None:
                _warn_unavailable(name)
                return
            item = self.getLogger(name=name, mode=mode, raw=raw)
            item.enabled = True
            if not item.enabled:
                self.warning(t("logger.blocked.master", logger=name))
                return
            mode_name = {
                "a": t("filemode_append"),
                "w": t("filemode_overwrite"),
                "n": t("filemode_new"),
            }[mode]
            raw_name = t("ANSI") if raw else t("plain_text")
            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.info(
                t(
                    "logger.enabled",
                    time=now,
                    logger=name,
                    file_mode=mode_name,
                    log_mode=raw_name,
                )
            )
            return

        if action == "stop":
            if name == self.name:
                if persistence is None:
                    _warn_unavailable(self.name)
                    return
                self.log.enabled = False
                now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self.info(t("logger.trace.disabled", time=now))
                return
            item = self._loggers.get(name)
            if not isinstance(item, Logger) or item.is_trace_switch:
                self.warning(t("logger.not.exists", name=name))
                return
            item.enabled = False
            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.info(t("logger.disabled", time=now, logger=name))
            return

        # action == "show"
        if persistence is None:
            _warn_unavailable(self.name)
            return
        if not rest:
            self.info(t("logger.show.trace_hint"))
        try:
            index = persistence.logger_log_index()
        except Exception:  # noqa: BLE001 - 查询失败不抛
            logger.exception("读取 Logger 日志概况失败（会话 %s）", self.name)
            self.warning(t("logger.show.empty"))
            return
        if rest:
            run = flags[0] if flags and not flags[0].startswith("-") else None
            selected = [
                row
                for row in index
                if row.get("logger") == name and (run is None or row.get("run") == run)
            ]
        else:
            selected = index
        if not selected:
            self.info(t("logger.show.empty"))
        else:
            for row in selected:
                run_text = f"@{row['run']}" if row.get("run") else ""
                self.info(
                    t(
                        "logger.show.entry",
                        logger=row.get("logger", ""),
                        run=run_text,
                        rows=row.get("rows", 0),
                        first=row.get("first_ts") or "-",
                        last=row.get("last_ts") or "-",
                    )
                )
        self.info(t("logger.show.hint"))
