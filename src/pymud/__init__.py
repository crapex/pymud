"""pymud 业务包公开 API（架构契约 v0.1.x 顶层对象）。"""
from __future__ import annotations

from pymud.app import PymudFastAPIApp
from pymud.event import EventType, MudEvent
from pymud.models import Settings

from pymud.extras import DotDict
from pymud.session.modules import IConfig, Plugin, PymudMeta, IConfigBase
from pymud.session.session import Session, StatusSpec
from pymud.session.objects import CodeBlock
from pymud.session.pymud import PyMudApp
from pymud.session.objects import CodeLine, Alias, Trigger, Timer, Command, GMCPTrigger, SimpleAlias, SimpleTrigger, SimpleTimer, SimpleCommand
from pymud.core.logger import Logger
from pymud.session.decorators import exception, print_exception, trigger, timer, alias, gmcp

# 跨会话 / 事件分发方法（v0.1.x Q6 平移决策）挂 PymudApp 上，随 PymudApp 一并导出：
#   PymudApp.send_command(session_id, command) / PymudApp.broadcast_event(event)
# 注意：不要把 "PymudApp.send_command" 这类带点的名字写进 __all__——那会让
# `from pymud import *` 直接报 ModuleNotFoundError。
__all__ = [
    "EventType",
    "MudEvent",
    "PymudFastAPIApp",
    "Settings",
    "IConfig",
    "Plugin",
    "Session",
    "StatusSpec",
    "CodeBlock",
    "PyMudApp",
    "CodeLine",
    "Alias",
    "Trigger",
    "GMCPTrigger",
    "Timer",
    "Command",
    "SimpleAlias",
    "SimpleTrigger",
    "SimpleTimer",
    "SimpleCommand",
    "Logger",
    "PymudMeta",
    "IConfigBase",
    "exception",
    "print_exception",
    "trigger",
    "timer",
    "alias",
    "gmcp",
    "DotDict",
]
