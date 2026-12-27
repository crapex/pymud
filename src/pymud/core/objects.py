"""
MUD会话(session)中, 支持的对象列表
"""
from __future__ import annotations

from typing import TYPE_CHECKING, List, Union

import asyncio
import inspect
import json
import logging
import re
from collections import namedtuple
from collections.abc import Iterable
from typing import Any, List, Tuple, Union

from pymud.i18n import t
from pymud.core.decorators import print_exception
from pymud.extras import ValuedEvent
from pymud.extras.conditions import EvalContext
from pymud.extras.observable import (
    MISSING,
    ConditionMatchedEvent,
    VarChangedEvent,
)


if TYPE_CHECKING:
    from pymud.core.session import Session


class ObjectCancelled(Exception):
    """等待中的会话对象被删除 / 反注册时抛出（公共基类）。

    等待不会静默挂死：对象没了 → 等待以异常结束。触发器与条件订阅的
    「对象没了」异常都继承本类，脚本可统一捕获：

    .. code:: Python

        try:
            await tri
        except ObjectCancelled:
            session.info("等待的对象没了")
    """


class TriggerCancelled(ObjectCancelled):
    """等待中的触发器（Trigger / Alias 等匹配对象）被删除时抛出。"""


class WatcherCancelled(ObjectCancelled):
    """等待中的条件订阅被反注册（``reset()`` / ``unload()``）时抛出。

    等待不会静默挂死：订阅没了 → 等待以本异常结束。
    """


def _resolve_var_eval(var_eval: str | None) -> str:
    """解析变量前缀：显式传入优先，缺省回落到 ClientSettings 模型默认值。"""
    if var_eval is not None:
        return var_eval
    from pymud.models.settings import ClientSettings

    default = ClientSettings.model_fields["var_eval"].default
    return default if isinstance(default, str) else ""


def _is_var_token(token: str, var_eval: str) -> bool:
    """判断单个 token 是否为变量引用（系统 ``%`` 或用户自定义前缀）。"""
    if not token:
        return False
    if token.startswith("%"):
        return True
    return bool(var_eval) and token.startswith(var_eval)


class CodeLine:
    """
    PyMUD中可执行的代码块（单行），不应由脚本直接调用。
    若脚本需要生成自己的代码块，应使用 CodeBlock。
    """

    @classmethod
    def create_line(cls, line: str, *, var_eval: str | None = None):
        hasvar = False
        code_params = []
        arg = ""
        brace_count, single_quote, double_quote = 0, 0, 0

        if len(line) > 0:
            if line[0] == "#":
                start_idx = 1
                code_params.append("#")
            else:
                start_idx = 0

            for i in range(start_idx, len(line)):
                ch = line[i]
                if ch == "{":
                    brace_count += 1
                    arg += ch
                elif ch == "}":
                    brace_count -= 1
                    if brace_count < 0:
                        raise Exception(t("expression.brace.not.matched", exp = line))
                    arg += ch
                elif ch == "'":
                    if single_quote == 0:
                        single_quote = 1
                    elif single_quote == 1:
                        single_quote = 0
                elif ch == '"':
                    if double_quote == 0:
                        double_quote = 1
                    elif double_quote == 1:
                        double_quote = 0

                elif ch == " ":
                    if (
                        (brace_count == 0)
                        and (double_quote == 0)
                        and (single_quote == 0)
                    ):
                        code_params.append(arg)
                        arg = ""
                    else:
                        arg += ch
                else:
                    arg += ch

            if (single_quote > 0) or (double_quote > 0):
                raise Exception(t("expression.quote.not.matched", exp = line))

            if arg:
                code_params.append(arg)

            prefix = _resolve_var_eval(var_eval)
            hasvar = any(
                _is_var_token(token, prefix)
                for token in code_params
                if token != "#"
            )

            syncmode = "dontcare"
            if len(code_params) >= 2:
                if code_params[0] == "#":
                    if code_params[1] in ("gag", "replace"):
                        syncmode = "sync"
                    elif code_params[1] in ("wa", "wait"):
                        syncmode = "async"

            return (
                syncmode,
                hasvar,
                tuple(code_params),
            )
        else:
            return "dontcare", hasvar, tuple()

    def __init__(self, _code: str, *, var_eval: str | None = None) -> None:
        self.__code = _code
        self.__syncmode, self.__hasvar, self.code = CodeLine.create_line(
            _code, var_eval=var_eval
        )

    @property
    def length(self):
        return len(self.code)

    @property
    def hasvar(self):
        return self.__hasvar

    def has_var(self, var_eval: str | None = None) -> bool:
        """按给定前缀判断整行是否包含变量引用（权威判断）。"""
        prefix = _resolve_var_eval(var_eval)
        return any(
            _is_var_token(token, prefix)
            for token in self.code
            if token != "#"
        )

    @property
    def commandText(self):
        return self.__code

    @property
    def syncMode(self):
        return self.__syncmode

    def execute(self, session: Session, *args, **kwargs):
        session.exec_code(self, *args, **kwargs)

    def expand(self, session: Session, *args, **kwargs):
        new_code_str = self.__code
        new_code = []
        var_eval = session.context.client.var_eval
        # expand 是变量前缀的权威解析点：顺便刷新构造期缓存
        self.__hasvar = self.has_var(var_eval)

        line = kwargs.get("line", None) or session.getVariable("%line", "None")
        raw = kwargs.get("raw", None) or session.getVariable("%raw", "None")
        wildcards = kwargs.get("wildcards", ())

        for item in self.code:
            if len(item) == 0:
                continue
            # %1~%9，特指捕获中的匹配内容
            if item in (f"%{i}" for i in range(1, 10)):
                idx = int(item[1:])
                if idx <= len(wildcards):
                    item_val = wildcards[idx - 1]
                else:
                    item_val = "None"
                new_code.append(item_val)
                new_code_str = new_code_str.replace(item, f"{item_val}", 1)

            # 系统变量，%开头
            elif item == "%line":
                new_code.append(line)
                new_code_str = new_code_str.replace(item, f"{line}", 1)

            elif item == "%raw":
                new_code.append(raw)
                new_code_str = new_code_str.replace(item, f"{raw}", 1)

            elif item[0] == "%":
                item_val = session.getVariable(item, "")
                new_code.append(item_val)
                new_code_str = new_code_str.replace(item, f"{item_val}", 1)

            # 非系统变量，按会话配置的 var_eval 前缀（默认 @）引用
            elif var_eval and item.startswith(var_eval):
                item_val = session.getVariable(item[len(var_eval):], "")
                new_code.append(item_val)
                new_code_str = new_code_str.replace(item, f"{item_val}", 1)

            else:
                new_code.append(item)

        return new_code_str, new_code

    async def async_execute(self, session: Session, *args, **kwargs):
        return await session.exec_code_async(self, *args, **kwargs)


class CodeBlock:
    """
    PyMUD中可以执行的代码块，可以进行命令、别名检测，以及完成变量替代。

    但一般情况下，不需要手动创建 CodeBlock 对象，而是在 SimpleTrigger, SimpleAlias 等类型中直接使用字符串进行创建。或者在命令行输入文本将自动创建。

    :param code: 代码块的代码本身。可以单行、多行、以及多层代码块
    """

    @classmethod
    def create_block(cls, code: str, *, var_eval: str | None = None) -> tuple:
        "创建代码块，并返回对象自身"
        # 若block由{}包裹，则去掉大括号直接分解

        if (len(code) >= 2) and (code[0] == "{") and (code[-1] == "}"):
            code = code[1:-1]

        code_lines = []
        line = ""
        brace_count = 0
        for i in range(0, len(code)):
            ch = code[i]
            if ch == "{":
                brace_count += 1
                line += ch
            elif ch == "}":
                brace_count -= 1
                if brace_count < 0:
                    raise Exception(t("expression.brace.not.matched", exp = code))
                line += ch
            elif ch == ";":
                if brace_count == 0:
                    code_lines.append(line)
                    line = ""
                else:
                    line += ch
            else:
                line += ch

        if line:
            code_lines.append(line)

        if len(code_lines) == 1:
            return (CodeLine(code, var_eval=var_eval),)
        else:
            codes = []
            for line in code_lines:
                codes.extend(CodeBlock.create_block(line, var_eval=var_eval))

            return tuple(codes)

    def __init__(self, code, *, var_eval: str | None = None) -> None:
        self.__code = code
        self.codes = CodeBlock.create_block(code, var_eval=var_eval)

        self.__syncmode = "dontcare"

        for code in self.codes:
            if isinstance(code, CodeLine):
                if code.syncMode == "dontcare":
                    continue
                elif code.syncMode == "sync":
                    if self.__syncmode in ("dontcare", "sync"):
                        self.__syncmode = "sync"
                    elif self.__syncmode == "async":
                        self.__syncmode = "conflict"
                        break

                elif code.syncMode == "async":
                    if self.__syncmode in ("dontcare", "async"):
                        self.__syncmode = "async"
                    elif self.__syncmode == "sync":
                        self.__syncmode = "conflict"
                        break

    @property
    def syncmode(self):
        """
        只读属性: 同步模式。在创建代码块时，根据代码内容自动判定模式。

        该属性有四个可能值
            - ``dontcare``: 同步异步均可，既不存在强制同步命令，也不存在强制异步命令
            - ``sync``: 强制同步，仅存在强制同步模式命令及其他非同步异步命令
            - ``async``: 强制异步，仅存在强制异步模式命令及其他非同步异步命令
            - ``conflict``: 模式冲突，同时存在强制同步和强制异步命令

        强制同步模式命令包括:
            - #gag
            - #replace

        强制异步模式命令包括:
            - #wait
        """

        return self.__syncmode

    def execute(self, session, *args, **kwargs):
        """
        执行该 CodeBlock。执行前判断 syncmode。
        - 仅当 syncmode 为 sync 时，才使用同步方式执行。
        - 当 syncmode 为其他值时，均使用异步方式执行
        - 当 syncmode 为 conflict 时，同步命令失效，并打印警告

        :param session: 命令执行的会话实例
        :param args: 兼容与扩展所需，用于变量替代及其他用途
        :param kwargs: 兼容与扩展所需，用于变量替代及其他用途
        """
        sync = kwargs.get("sync", None)
        if sync is None:
            if self.syncmode in ("dontcare", "async"):
                sync = False
            elif self.syncmode == "sync":
                sync = True
            elif self.syncmode == "conflict":
                session.warning(t("expression.forced.async"))
                sync = False

        if sync:
            for code in self.codes:
                if isinstance(code, CodeLine):
                    code.execute(session, *args, **kwargs)
        else:
            session.create_task(self.async_execute(session, *args, **kwargs))

    async def async_execute(self, session: Session, *args, **kwargs):
        """
        以异步方式执行该 CodeBlock。参数与 execute 相同。
        """
        result = None
        for code in self.codes:
            if isinstance(code, CodeLine):
                result = await code.async_execute(session, *args, **kwargs)

            if session.context.client.interval> 0:
                await asyncio.sleep(session.context.client.interval / 1000.0)

        session.clean_finished_tasks()
        return result


class BaseObject:
    """
    MUD会话支持的对象基类。

    :param session: 所属会话对象
    :param args: 兼容与扩展所需
    :param kwargs: 兼容与扩展所需

    kwargs支持的关键字:
        :id: 唯一ID。不指定时，默认使用 __abbr__ + UniqueID 来生成
        :group: 所属的组名。不指定时，默认使用空字符串
        :enabled: 使能状态。不指定时，默认使用 True
        :priority: 优先级，越小优先级越高。不指定时，默认使用 100
        :timeout: 超时时间，单位为秒。不指定时，默认使用 10
        :sync: 同步模式。不指定时，默认为 True
        :oneShot: 仅执行一次标识。不指定时，默认为 False
        :onSuccess: 成功时的同步回调函数。不指定时，默认使用 self.onSuccess
        :onFailure: 失败时的同步回调函数。不指定时，默认使用 self.onFailure
        :onTimeout: 超时时的同步回调函数。不指定时，默认使用 self.onTimeout
    """

    State = namedtuple("State", ("result", "id", "line", "wildcards"))

    NOTSET = N = -1
    FAILURE = F = 0
    SUCCESS = S = 1
    TIMEOUT = T = 2
    ABORT = A = 3

    __abbr__ = "obj"
    "内部缩写代码前缀"

    def __init__(self, session: Session, *args, **kwargs):
        from .session import Session

        assert isinstance(session, Session), t("session.type.fail")
        self.session = session


        self._enabled = True  # give a default value
        self.log = logging.getLogger(f"pymud.{self.__class__.__name__}")
        self.id = kwargs.get("id", self.session.getUniqueID(self.__class__.__abbr__))
        self.group = kwargs.get("group", "")  # 组
        self.enabled = kwargs.get("enabled", True)  # 使能与否
        self.priority = kwargs.get("priority", 100)  # 优先级
        self.timeout = kwargs.get("timeout", 10)  # 超时时间
        self.sync = kwargs.get("sync", True)  # 同步模式，默认
        self.oneShot = kwargs.get("oneShot", False)  # 单次执行，非默认

        self.args = args
        self.kwarg = kwargs
        self._tasks = set()
        self.event = ValuedEvent()

        # 成功完成，失败完成，超时的处理函数(若有指定)，否则使用类的自定义函数
        self._onSuccess = kwargs.get("onSuccess", self.onSuccess)
        self._onFailure = kwargs.get("onFailure", self.onFailure)
        self._onTimeout = kwargs.get("onTimeout", self.onTimeout)

        self.log.debug(f"对象实例 {self} 创建成功.")

        self.session.addObject(self)

        try:
            super().__init__(session, *args, **kwargs)  # type: ignore[reportGeneralTypeIssues]
        except TypeError:
            super().__init__()

    @property
    def enabled(self):
        "可读写属性，使能或取消使能本对象"
        return self._enabled

    @enabled.setter
    def enabled(self, en: bool):
        self._enabled = en

    def create_task(self, coro, *args, name=None):
        """
        创建并管理任务。由 BaseObject 创建的任务，同时也被 Session 所管理。
        其内部是调用 asyncio.create_task 进行任务创建。

        :param coro: 任务包含的协程或可等待对象
        :param name: 任务名称， Python 3.10 才支持的参数
        """
        task = self.session.create_task(coro, *args, name)
        task.add_done_callback(self._tasks.discard)
        self._tasks.add(task)
        return task

    def remove_task(self, task: asyncio.Task, msg=None):
        """
        取消任务并从管理任务清单中移除。由 BaseObject 取消和移除的任务，同时也被 Session 所取消和移除。

        :param task: 要取消的任务
        :param msg: 取消任务时提供的消息， Python 3.10 才支持的参数
        """

        result = self.session.remove_task(task, msg)
        self._tasks.discard(task)

        return result

    def reset(self):
        """
        复位对象，取消和清除所有本对象管理的任务。
        """
        try:
            self.event.clear()

            for task in list(self._tasks):
                if isinstance(task, asyncio.Task) and (not task.done()):
                    self.remove_task(task)
        except Exception:
            pass

    def set(self):
        "设置事件标记，可以用于人工强制触发，仅在异步触发器下生效。"
        self.event.set()

    def onSuccess(self, *args, **kwargs):
        "成功后执行的默认回调函数"
        self.log.debug(f"{self} 缺省成功回调函数被执行.")

    def onFailure(self, *args, **kwargs):
        "失败后执行的默认回调函数"
        self.log.debug(f"{self} 缺省失败回调函数被执行.")

    def onTimeout(self, *args, **kwargs):
        "超时后执行的默认回调函数"
        self.log.debug(f"{self} 缺省超时回调函数被执行.")

    def debug(self, msg):
        "在logging中记录debug信息"
        self.log.debug(msg)

    def info(self, msg, *args):
        "若session存在，session中输出info；不存在则在logging中输出info"
        if self.session:
            self.session.info(msg, *args)
        else:
            self.log.info(msg)

    def warning(self, msg, *args):
        "若session存在，session中输出warning；不存在则在logging中输出warning"
        if self.session:
            self.session.warning(msg, *args)
        else:
            self.log.warning(msg)

    def error(self, msg, *args):
        "若session存在，session中输出error；同时在logging中输出error"
        if self.session:
            self.session.error(msg, *args)

        self.log.error(msg)

    def __repr__(self) -> str:
        return self.__detailed__()

    def __detailed__(self) -> str:
        group = f'group = "{self.group}" ' if self.group else ""
        return f'<{self.__class__.__name__}> id = "{self.id}" {group}enabled = {self.enabled}'


class GMCPTrigger(BaseObject):
    """
    GMCP触发器 GMCPTrigger 类型，继承自 BaseObject。

    GMCP触发器处于基于 GMCP 协议的数据，其使用方法类似于 Trigger 对象

    但 GMCPTrigger 必定以指定name为触发，触发时，其值直接传递给对象本身

    :param session: 本对象所属的会话
    :param name: 触发对应的 GMCP 的 name
    """

    def __init__(self, session, name, *args, **kwargs):
        # self.event = asyncio.Event()
        self.value = None
        # 确保不要有重复的id
        kwargs.pop("id", None)
        super().__init__(session, id=name, *args, **kwargs)

    def __del__(self):
        super().reset()

    async def triggered(self):
        """
        异步触发的可等待函数。其使用方法和 Trigger.triggered() 类似，且参数与返回值均与之兼容。
        """
        self.reset()
        # state = await self.event.wait()
        # state = BaseObject.State(True, self.id, self.line, self.value)
        # self.reset()
        return await self.event.wait()

    def __call__(self, value: str) -> Any:
        try:
            # value_exp = value.replace("\\x1b", "\u001b")
            value_exp = json.loads(value, strict=False)
            # value_exp = ast.literal_eval(value)
        except Exception:
            value_exp = value

        self.line = value
        self.value = value_exp

        if callable(self._onSuccess):
            try:
                if inspect.iscoroutinefunction(self._onSuccess):
                    self.create_task(self._onSuccess(self.id, value, value_exp))
                else:
                    self._onSuccess(self.id, value, value_exp)

                self.event.set(
                    value=BaseObject.State(True, self.id, self.line, self.value)
                )
            except Exception as e:
                print_exception(self.session, e)

    def __detailed__(self) -> str:
        group = f'group = "{self.group}" ' if self.group else ""
        return f'<{self.__class__.__name__}> name = "{self.id}" value = "{self.value}" {group}enabled = {self.enabled} '


class MatchObject(BaseObject):
    """
    支持匹配内容的对象，包括Alias, Trigger, Command 等对象以及其子类对象。继承自 BaseObject

    :param session: 同 BaseObject , 本对象所属的会话
    :param args: 兼容与扩展所需
    :param kwargs: 兼容与扩展所需

    MatchObject 新增了部分 kwargs 关键字，包括：
        :patterns: 用于匹配的模式。详见 patterns 属性
        :ignoreCase: 忽略大小写，默认为 False
        :isRegExp: 是否是正则表达式，默认为 True
        :keepEval: 是否持续匹配，默认为 False
        :raw: 是否匹配含有VT100 ANSI标记的原始数据，默认为 False
    """

    __abbr__ = "mob"

    def __init__(self, session, *args, **kwargs):
        self.ignoreCase = kwargs.get("ignoreCase", False)  # 忽略大小写，非默认
        self.isRegExp = kwargs.get("isRegExp", True)  # 正则表达式，默认
        self.expandVar = kwargs.get(
            "expandVar", True
        )  # 扩展变量（将变量用值替代），默认
        self.keepEval = kwargs.get("keepEval", False)  # 不中断，非默认
        self.raw = kwargs.get(
            "raw", False
        )  # 原始数据匹配。当原始数据匹配时，不对VT100指令进行解析

        self.wildcards = []
        self.lines = []
        # self.event = asyncio.Event()

        #: 正在等待匹配结果的协程数（``matched()`` 内部维护）
        self._waiters = 0
        #: 是否已被删除（``unload()``）—— 删除后再等 → 立刻抛异常
        self._deleted = False

        # self.patterns = patterns
        self.patterns = kwargs.pop("patterns", "")
        self._tasks = set()

        if "session" in kwargs:
            super().__init__(*args, **kwargs)
        else:
            super().__init__(session=session, *args, **kwargs)

    def __del__(self):
        super().reset()

    @property
    def patterns(self):
        """
        可读写属性， 本对象的匹配模式。该属性可以在运行时动态更改，改后即时生效。

        - 构造函数中的 patterns 用于指定初始的匹配模式。
        - 该属性支持字符串和其他可迭代对象（如元组、列表）两种形式。
            - 当为字符串时，使用单行匹配模式
            - 当为可迭代对象时，使用多行匹配模式。多行的行数由可迭代对象所确定。
        """
        return self._patterns

    @patterns.setter
    def patterns(self, patterns: Union[str, Union[Tuple[str], List[str]]]):
        self._patterns = patterns

        if isinstance(patterns, str):
            self.multiline = False
            self.linesToMatch = 1
        elif isinstance(patterns, Iterable):
            self.multiline = True
            self.linesToMatch = len(patterns)

        if self.isRegExp:
            flag = 0
            if self.ignoreCase:
                flag = re.I
            if isinstance(patterns, str):
                self.multiline = False
                self.linesToMatch = 1
                self._regExp = re.compile(patterns, flag)  # 此处可考虑增加flags
            else:
                self._regExps = []
                for line in patterns:
                    self._regExps.append(re.compile(line, flag))

                self.linesToMatch = len(self._regExps)
                self.multiline = True
                self._mline = 0

    def match(self, line: str, docallback=True) -> BaseObject.State:
        """
        匹配函数。由 Session 调用。

        :param line: 匹配的数据行
        :param docallback: 匹配成功后是否执行回调函数，默认为 True

        :return: BaseObject.State 类型，一个包含 result, id, name, line, wildcards 的命名元组对象
        """
        try:
            result = self.NOTSET

            if not self.multiline:  # 非多行
                if self.isRegExp:
                    m = self._regExp.match(line)
                    if m:
                        result = self.SUCCESS
                        self.wildcards.clear()
                        if len(m.groups()) > 0:
                            self.wildcards.extend(m.groups())

                        self.lines.clear()
                        self.lines.append(line)
                else:
                    # if line.find(self.patterns) >= 0:
                    # if line == self.patterns:
                    if isinstance(self.patterns, str) and (self.patterns in line):
                        result = self.SUCCESS
                        self.lines.clear()
                        self.lines.append(line)
                        self.wildcards.clear()

            else:  # 多行匹配情况
                # multilines match. 多行匹配时，受限于行的捕获方式，必须一行一行来，设置状态标志进行处理。
                if self._mline == 0:  # 当尚未开始匹配时，匹配第1行
                    m = self._regExps[0].match(line)
                    if m:
                        self.lines.clear()
                        self.lines.append(line)
                        self.wildcards.clear()
                        if len(m.groups()) > 0:
                            self.wildcards.extend(m.groups())
                        self._mline = 1  # 下一状态 （中间行）
                elif (self._mline > 0) and (self._mline < self.linesToMatch - 1):
                    m = self._regExps[self._mline].match(line)
                    if m:
                        self.lines.append(line)
                        if len(m.groups()) > 0:
                            self.wildcards.extend(m.groups())
                        self._mline += 1
                    else:
                        self._mline = 0
                elif self._mline == self.linesToMatch - 1:  # 最终行
                    m = self._regExps[self._mline].match(line)
                    if m:
                        self.lines.append(line)
                        if len(m.groups()) > 0:
                            self.wildcards.extend(m.groups())
                        result = self.SUCCESS

                    self._mline = 0

            state = BaseObject.State(
                result, self.id, "\n".join(self.lines), tuple(self.wildcards)
            )

            # 采用回调方式执行的时候，执行函数回调（仅当self.sync和docallback均为真时才执行同步
            # 当docallback为真时，是真正的进行匹配和触发，为false时，仅返回匹配结果，不实际触发
            if docallback:
                if self.sync:
                    if state.result == self.SUCCESS:
                        if inspect.iscoroutinefunction(self._onSuccess):
                            self.create_task(
                                self._onSuccess(state.id, state.line, state.wildcards)
                            )
                        else:
                            self._onSuccess(state.id, state.line, state.wildcards)
                    elif state.result == self.FAILURE:
                        if inspect.iscoroutinefunction(self._onFailure):
                            self.create_task(
                                self._onFailure(state.id, state.line, state.wildcards)
                            )
                        else:
                            self._onFailure(state.id, state.line, state.wildcards)
                    elif state.result == self.TIMEOUT:
                        if inspect.iscoroutinefunction(self._onTimeout):
                            self.create_task(
                                self._onTimeout(state.id, state.line, state.wildcards)
                            )
                        else:
                            self._onTimeout(state.id, state.line, state.wildcards)

                if state.result == self.SUCCESS:
                    self.event.set(value=state)

            self.state = state
            # return state
        except Exception as e:
            print_exception(self.session, e)

        return self.state

    async def matched(self) -> BaseObject.State:
        """
        匹配函数的异步模式，等待匹配成功之后才返回。返回值 BaseObject.state

        异步匹配模式用于 Trigger 的异步模式以及 Command 的匹配中。

        等待期间对象被删除（``unload()``）→ 抛 :class:`TriggerCancelled`，
        不会静默挂死；已删除的对象再等 → 立刻抛同样的异常。
        """
        # 等待，再复位
        if self._deleted:
            raise TriggerCancelled(f"{type(self).__name__} {self.id} 已被删除")

        self._waiters += 1
        try:
            self.reset()
            return await self.event.wait()
        finally:
            self._waiters -= 1

    def unload(self):
        """卸载：对象被移出会话时调用。

        结束等待中的协程（抛 :class:`TriggerCancelled`）—— 否则等待会一直挂着。

        两条删除路径都会走到这里：

        - ``Session._delObject``（``delTrigger`` / ``delAlias`` …）
        - ``Session._handle_objs`` 的 ``del`` 分支（``#tri {id} del`` …）
        """
        self._deleted = True

        if self._waiters > 0:
            self.event.set_exception(
                TriggerCancelled(f"{type(self).__name__} {self.id} 已被删除")
            )

    def __detailed__(self) -> str:
        group = f'group = "{self.group}" ' if self.group else ""
        return f'<{self.__class__.__name__}> id = "{self.id}" {group}enabled = {self.enabled} patterns = "{self.patterns}"'


class Alias(MatchObject):
    """
    别名 Alias 类型，继承自 MatchObject。

    其内涵与 MatchObject 完全相同，仅对缩写进行了覆盖。
    """

    __abbr__ = "ali"

    def __init__(self, session, patterns, *args, **kwargs):
        if "patterns" not in kwargs.keys():
            kwargs["patterns"] = patterns
        super().__init__(session, *args, **kwargs)


class SimpleAlias(Alias):
    """
    简单别名 SimpleAlias 类型，继承自 Alias, 包含了 Alias 的全部功能， 并使用 CodeBlock 对象创建了 onSuccess 的使用场景。

    :param session: 本对象所属的会话， 同 MatchObject
    :param patterns: 匹配模式，同 MatchObject
    :param code: str, 当匹配成功时执行的代码， 使用 CodeBlock 进行实现
    """

    def __init__(self, session, patterns, code, *args, **kwargs):
        self._code = code
        self._codeblock = CodeBlock(code, var_eval=session.context.client.var_eval)
        super().__init__(session, patterns, *args, **kwargs)

    def onSuccess(self, id, line, wildcards):
        "覆盖了基类的默认 onSuccess方法，使用 CodeBlock 执行构造函数中传入的 code 参数"
        self._codeblock.execute(self.session, id=id, line=line, wildcards=wildcards)

    def __detailed__(self) -> str:
        group = f'group = "{self.group}" ' if self.group else ""
        return f'<{self.__class__.__name__}> id = "{self.id}" {group}enabled = {self.enabled} patterns = "{self.patterns}" code = "{self._code}"'

    def __repr__(self) -> str:
        return self.__detailed__()


class Trigger(MatchObject):
    """
    触发器 Trigger 类型，继承自 MatchObject。

    其内涵与 MatchObject 完全相同，仅对缩写进行了覆盖，并增写了 triggered 异步方法。
    """

    __abbr__ = "tri"

    def __init__(
        self,
        session,
        patterns: Union[str, Union[Tuple[str], List[str]]],
        *args,
        **kwargs,
    ):
        super().__init__(session, patterns=patterns, *args, **kwargs)
        self._task = None

    async def triggered(self):
        """
        异步触发的可等待函数。内部通过 MatchObject.matched 实现

        """
        # if isinstance(self._task, asyncio.Task) and (not self._task.done()):
        #     self._task.cancel()

        # self._task = self.session.create_task(self.matched())
        # return await self._task

        return await super().matched()

    def __await__(self):
        """支持 ``await trigger``（等价于 ``await trigger.triggered()``）。

        .. code:: Python

            # 两种写法完全等价
            state = await tri
            state = await tri.triggered()

        等待期间触发器被删除 → 抛 :class:`TriggerCancelled`（不静默挂死）。
        """
        return self.triggered().__await__()


class SimpleTrigger(Trigger):
    """
    简单别名 SimpleTrigger 类型，继承自 Trigger, 包含了 Trigger 的全部功能， 并使用 CodeBlock 对象创建了 onSuccess 的使用场景。

    :param session: 本对象所属的会话， 同 MatchObject
    :param patterns: 匹配模式，同 MatchObject
    :param code: str, 当匹配成功时执行的代码， 使用 CodeBlock 进行实现
    """

    def __init__(self, session, patterns, code, *args, **kwargs):
        self._code = code
        self._codeblock = CodeBlock(code, var_eval=session.context.client.var_eval)
        super().__init__(session, patterns, *args, **kwargs)

    def onSuccess(self, id, line, wildcards):
        "覆盖了基类的默认 onSuccess方法，使用 CodeBlock 执行构造函数中传入的 code 参数"

        raw = self.session.getVariable("%raw")
        self._codeblock.execute(
            self.session, id=id, line=line, raw=raw, wildcards=wildcards
        )

    def __detailed__(self) -> str:
        group = f'group = "{self.group}" ' if self.group else ""
        return f'<{self.__class__.__name__}> id = "{self.id}" {group}enabled = {self.enabled} patterns = "{self.patterns}" code = "{self._code}"'

    def __repr__(self) -> str:
        return self.__detailed__()


class Command(MatchObject):
    """
    命令 Command 类型，继承自 MatchObject。
    命令是 PYMUD 的最大特色，它是一组归纳了同步/异步执行、等待响应、处理的集成对象。
    要使用命令，不能直接使用 Command 类型，应总是继承并使用其子类，务必覆盖基类的 execute 方法。

    有关 Command 的使用帮助，请查看帮助页面

    :param session: 本对象所属的会话
    :param patterns: 匹配模式
    """

    __abbr__ = "cmd"

    def __init__(self, session=None, patterns=None, *args, **kwargs):
        self._tasks = set()
        if session is None and "session" in kwargs:
            session = kwargs.pop("session")

        if "patterns" not in kwargs.keys():
            kwargs["patterns"] = patterns

        kwargs["sync"] = False

        super().__init__(session, *args, **kwargs)

    def __unload__(self):
        """
        当从会话中移除任务时，会自动调用该函数。
        可以将命令管理的各子类对象在此处清除。
        该函数需要在子类中覆盖重写。
        """
        # 调用父类的__unload__方法，确保MRO链中的所有__unload__都被调用
        try:
            super().__unload__()  # type: ignore[reportGeneralTypeIssues]
        except (AttributeError, TypeError):
            pass

    def unload(self):
        """
        与__unload__方法相同，子类仅需覆盖一种方法就可以
        """
        try:
            super().unload()  # type: ignore[reportGeneralTypeIssues]
        except (AttributeError, TypeError):
            pass

    async def execute(self, cmd, *args, **kwargs) -> Any:
        """
        命令调用的入口函数。该函数由 Session 进行自动调用。
        通过 ``Session.exec`` 系列方法调用的命令，最终是执行该命令的 execute 方法。

        子类必须实现并覆盖该方法。
        """
        self.reset()
        return


class SimpleCommand(Command):
    """
    对命令的基本应用进行了基础封装的一种可以直接使用的命令类型，继承自 Command。

    SimpleCommand 并不能理解为 “简单” 命令，因为其使用并不简单。
    只有在熟练使用 Command 建立自己的命令子类之后，对于某些场景的应用才可以简化代码使用 SimpleCommand 类型。

    :param session: 本对象所属的会话
    :param patterns: 匹配模式
    :param succ_tri: 代表成功的响应触发器清单，可以为单个触发器，或一组触发器，必须指定

    kwargs关键字参数特殊支持：
        :fail_tri: 代表失败的响应触发器清单，可以为单个触发器，或一组触发器，可以为 None
        :retry_tri: 代表重试的响应触发器清单，可以为单个触发器，或一组触发器，可以为 None
    """

    MAX_RETRY = 20

    def __init__(self, session, patterns: str, succ_tri, *args, **kwargs):
        super().__init__(session, patterns, *args, **kwargs)
        self._succ_tris = list()
        self._fail_tris = list()
        self._retry_tris = list()
        self._executed_cmd = ""

        if isinstance(succ_tri, Iterable):
            self._succ_tris.extend(succ_tri)
        else:
            if isinstance(succ_tri, Trigger):
                self._succ_tris.append(succ_tri)

        fail_tri = kwargs.get("fail_tri", None)
        if fail_tri:
            if isinstance(fail_tri, Iterable):
                self._fail_tris.extend(fail_tri)
            else:
                if isinstance(fail_tri, Trigger):
                    self._fail_tris.append(fail_tri)

        retry_tri = kwargs.get("retry_tri", None)
        if retry_tri:
            if isinstance(retry_tri, Iterable):
                self._retry_tris.extend(retry_tri)
            else:
                if isinstance(retry_tri, Trigger):
                    self._retry_tris.append(retry_tri)

    async def execute(self, cmd, *args, **kwargs):
        """
        覆盖基类的 execute 方法, SimpleCommand 的默认实现。

        :param cmd: 执行时输入的实际指令

        kwargs接受指定以下参数，在执行中进行一次调用:
            :onSuccess: 成功时的回调
            :onFailure: 失败时的回调
            :onTimeout: 超时时的回调
        """
        self.reset()
        # 0. check command
        cmd = cmd or self.patterns.__str__()
        # 1. save the command, to use later.
        self._executed_cmd = cmd
        # 2. writer command
        retry_times = 0
        while True:
            # 1. create awaitables
            tasklist = list()
            for tr in self._succ_tris:
                tr.reset()
                tasklist.append(self.session.create_task(tr.triggered()))
            for tr in self._fail_tris:
                tr.reset()
                tasklist.append(self.session.create_task(tr.triggered()))
            for tr in self._retry_tris:
                tr.reset()
                tasklist.append(self.session.create_task(tr.triggered()))

            await asyncio.sleep(0.1)
            self.session.writeline(cmd)

            done, pending = await asyncio.wait(
                tasklist, timeout=self.timeout, return_when="FIRST_COMPLETED"
            )

            tasks_done = list(done)

            tasks_pending = list(pending)
            for t in tasks_pending:
                t.cancel()

            result = self.NOTSET
            if len(tasks_done) > 0:
                task = tasks_done[0]
                try:
                    _, name, line, wildcards = task.result()
                except ObjectCancelled:
                    # 等待期间触发器被删除 → 等不到 → 本轮作废
                    # （按超时处理，不把异常抛给命令的调用方）
                    result = self.TIMEOUT
                    break
                # success
                if name in (tri.id for tri in self._succ_tris):
                    result = self.SUCCESS
                    break

                elif name in (tri.id for tri in self._fail_tris):
                    result = self.FAILURE
                    break

                elif name in (tri.id for tri in self._retry_tris):
                    retry_times += 1
                    if retry_times > self.MAX_RETRY:
                        result = self.FAILURE
                        break

                    await asyncio.sleep(2)

            else:
                result = self.TIMEOUT
                break

        if result == self.SUCCESS:
            if inspect.iscoroutinefunction(self._onSuccess):
                self.create_task(
                    self._onSuccess(name=self.id, cmd=cmd, line="", wildcards=[])
                )
            else:
                self._onSuccess(name=self.id, cmd=cmd, line="", wildcards=[])

        elif result == self.FAILURE:
            if inspect.iscoroutinefunction(self._onFailure):
                self.create_task(
                    self._onFailure(name=self.id, cmd=cmd, line="", wildcards=[])
                )
            else:
                self._onFailure(name=self.id, cmd=cmd, line="", wildcards=[])

        elif result == self.TIMEOUT:
            if inspect.iscoroutinefunction(self._onTimeout):
                self.create_task(
                    self._onTimeout(name=self.id, cmd=cmd, timeout=self.timeout)
                )
            else:
                self._onTimeout(name=self.id, cmd=cmd, timeout=self.timeout)

        return result


class Timer(BaseObject):
    """
    定时器 Timer 类型，继承自 MatchObject。PYMUD 支持同时任意多个定时器。

    :param session: 对象所属会话

    Timer 中使用的 kwargs 均继承自 BaseObject，包括:
        - id: 标识
        - group: 组名
        - enabled: 使能状态
        - timeout: 定时时间
        - onSuccess: 定时到期执行的函数
    """

    __abbr__ = "ti"

    def __init__(self, session, *args, **kwargs):
        self._task = None
        self._halt = False
        super().__init__(session, *args, **kwargs)

    def __del__(self):
        self.reset()

    def startTimer(self):
        "启动定时器"
        if not isinstance(self._task, asyncio.Task):
            self._halt = False
            self._task = asyncio.create_task(self.onTimerTask())

        asyncio.ensure_future(self._task)

    async def onTimerTask(self):
        "定时任务的调用方法，脚本中无需调用"

        while self._enabled:
            await asyncio.sleep(self.timeout)

            if callable(self._onSuccess):
                if inspect.iscoroutinefunction(self._onSuccess):
                    self.create_task(self._onSuccess(self.id))
                else:
                    self._onSuccess(self.id)

            if self.oneShot or self._halt:
                break

    def reset(self):
        "复位定时器，清除所创建的定时任务"
        try:
            self._halt = True
            if isinstance(self._task, asyncio.Task) and (not self._task.done()):
                self._task.cancel()

            self._task = None
        except asyncio.CancelledError:
            pass

    @property
    def enabled(self):
        "可读写属性，定时器使能状态"
        return self._enabled

    @enabled.setter
    def enabled(self, en: bool):
        self._enabled = en
        if not en:
            self.reset()
        else:
            self.startTimer()

    def __detailed__(self) -> str:
        group = f'group = "{self.group}" ' if self.group else ""
        return f'<{self.__class__.__name__}> id = "{self.id}" {group}enabled = {self.enabled} timeout = {self.timeout}'

    def __repr__(self) -> str:
        return self.__detailed__()


class SimpleTimer(Timer):
    """
    简单定时器 SimpleTimer 类型，继承自 Timer, 包含了 Timer 的全部功能， 并使用 CodeBlock 对象创建了 onSuccess 的使用场景。

    :param session: 本对象所属的会话， 同 MatchObject
    :param code: str, 当定时任务到期时执行的代码， 使用 CodeBlock 实现
    """

    def __init__(self, session, code, *args, **kwargs):
        self._code = code
        self._codeblock = CodeBlock(code, var_eval=session.context.client.var_eval)
        super().__init__(session, *args, **kwargs)

    def onSuccess(self, id):
        "覆盖了基类的默认 onSuccess方法，使用 CodeBlock 执行构造函数中传入的 code 参数"
        self._codeblock.execute(self.session, id=id)

    def __detailed__(self) -> str:
        group = f'group = "{self.group}" ' if self.group else ""
        return f'<{self.__class__.__name__}> id = "{self.id}" {group}enabled = {self.enabled} timeout = {self.timeout} code = "{self._code}"'


class Watcher(BaseObject):
    """
    条件订阅对象（watcher）。

    把一个**条件**注册到会话的条件注册表上；条件成立时调用回调函数。

    与其它会话对象（别名 / 触发器 / 定时器 / GMCP 触发器）同一套生命周期：
    随会话创建、随模块卸载反注册、随会话销毁消失。

    回调签名：``onSuccess(id, event)``，其中 ``event`` 是
    ``ConditionMatchedEvent``——带有命中的条件、引发命中的那次变化、涉及变量的
    当前值与历史序列。

    **可等待**：``await watcher``（等价于 ``await watcher.wait()``）等的是
    「**条件成立**」——等待时已成立就立即返回，之后某次写入使其成立也返回，
    **不受触发策略与去抖 latch 约束**。详见 :meth:`wait`。

    **一次性**（``oneShot=True``）：命中（或被等待消费）后**完全注销** ——
    反注册条件 + 退订总线 + 移出会话清单。适合「一次性等待」：

    .. code:: Python

        # 一次性等待：条件成立后订阅自动消失，不必 try-finally
        event = await session.watch(Below("hp", 30), oneShot = True)

    :param session: 本对象所属的会话
    :param condition: 条件对象（见 ``pymud.extras.conditions``）
    :param args: 兼容与扩展所需
    :param kwargs: 兼容与扩展所需

    kwargs支持的关键字:
        :id: 唯一ID。不指定时，默认使用 __abbr__ + UniqueID 来生成
        :group: 所属的组名。不指定时，默认使用空字符串
        :enabled: 使能状态。不指定时，默认使用 True
        :policy: 触发策略。不指定时，按条件族自动选（变化型 EDGE，其余 RISING）
        :onSuccess: 命中时的回调函数。不指定时，默认使用 self.onSuccess
        :oneShot: 只生效一次。不指定时，默认使用 False。
            命中（或被等待消费）后自动完全注销 —— 一般用于「一次性等待」，
            这种场景通常**不需要**回调函数
    """

    __abbr__ = "wri"
    "内部缩写代码前缀"

    def __init__(
        self,
        session: Session,
        condition: Any,
        *args,
        **kwargs,
    ):
        self.condition = condition
        self.policy = kwargs.pop("policy", None)

        # id 显式传 None 时回退到自动生成：BaseObject 用 ``kwargs.get("id", 默认值)``，
        # 对「键存在但值为 None」不回退，会让 ``watcher.id`` 变成 None（注册表按 None
        # 索引，第二个匿名订阅直接撞「watcher_id 重复」）。与装饰器路径保持一致。
        if kwargs.get("id", False) is None:
            kwargs.pop("id", None)

        super().__init__(session, *args, **kwargs)

        self._registry = session.watcher_registry
        self._registered = self._registry.register(
            self.condition,
            watcher_id=self.id,
            policy=self.policy,
            group=self.group,
            enabled=self.enabled,
        )

        self._subscription = session.application.event_bus.subscribe(
            ConditionMatchedEvent,
            self._onMatched,
        )

    @property
    def enabled(self):
        "可读写属性，使能或取消使能本对象"
        return self._enabled

    @enabled.setter
    def enabled(self, en: bool):
        self._enabled = en

        registered = getattr(self, "_registered", None)
        if registered is not None:
            # 停用后不求值、也不更新 latch（不会「补触发」一串历史命中）
            registered.enabled = en

    def onSuccess(self, id, event):
        """覆盖了基类的默认 onSuccess方法，默认不做任何事。

        需要「条件成立即执行一段命令」的形态请用 :class:`SimpleWatcher`
        （与 ``SimpleTrigger`` / ``SimpleAlias`` / ``SimpleTimer`` 一致：
        code 形态固化在 Simple 变体上，基类只管回调）。
        """
        self.log.debug(f"{self} 缺省命中回调函数被执行.")

    def _onMatched(self, event: ConditionMatchedEvent) -> None:
        """命中事件到达：只处理本会话、属于自己的那一条。

        应用级总线上的命中事件带 ``scope``（会话名）；``watcher_id`` 只在会话内
        唯一（自动 id 各会话都从 ``wri_1`` 起），因此必须同时校验 scope。
        """
        if event.scope != self.session.name or event.watcher_id != self.id:
            return

        if not self.enabled:
            return

        # 命中事实先落 Trace，回调里再产生的 info / client_input 排在它之后
        self._traceFired(event)

        try:
            if inspect.iscoroutinefunction(self._onSuccess):
                self.create_task(self._onSuccess(self.id, event))
            else:
                self._onSuccess(self.id, event)

        except Exception as e:
            print_exception(self.session, e, self._onSuccess)

        # oneShot：本次命中消费掉了唯一的一次机会 → 完全注销
        self._consumeOnce()

    ## ---------------------------------------------------------------
    ## 可等待（await）
    ## ---------------------------------------------------------------
    def __await__(self):
        """支持 ``await watcher``（等价于 ``await watcher.wait()``）。

        .. code:: Python

            w = session.watch(Equals("room", "中央广场"))
            event = await w          # 等到条件成立
        """
        return self.wait().__await__()

    async def wait(self, timeout: float | None = None) -> ConditionMatchedEvent:
        """等待**条件成立**，返回 ``ConditionMatchedEvent``。

        语义（2026-12-13 用户裁定）：

        - 等的是「条件成立」，**不是**「watcher 命中」——
          **不受触发策略（policy）与去抖 latch 约束**：策略抑制回调时，
          等待者照样被唤醒；
        - 等待时条件**已经成立** → **立即返回**（不必等下一次变化）；
        - 否则等后续某次写入使条件成立 → 返回；
        - 每次等待相互独立，可以重复 await（同一 watcher 可被多次等待）；
        - 命中后**保持注册**（不会自动反注册），用完请自行 ``reset()``。

        「已经成立」时返回的事件是合成的快照事件
        （``trigger.change == "snapshot"``），因为此时并没有引发它的那次变化；
        正常由写入触发时 ``trigger.change == "set"``（或 ``"delete"``）。

        :param timeout: 超时秒数；``None`` 表示无限等待。
            也可用 ``asyncio.wait_for(watcher, 30)`` 达到同样效果。
        :return: 命中的事件（``ConditionMatchedEvent``）
        :raises WatcherCancelled: 等待期间本订阅被反注册
        """
        registered = getattr(self, "_registered", None)
        if registered is None:
            raise WatcherCancelled(f"watcher {self.id} 已反注册")

        loop = asyncio.get_running_loop()
        future = loop.create_future()

        def _onSatisfied(event: ConditionMatchedEvent | None) -> None:
            if future.done():
                return

            if event is None:
                future.set_exception(
                    WatcherCancelled(f"watcher {self.id} 已反注册")
                )
            else:
                future.set_result(event)

        registered.add_waiter(_onSatisfied)

        try:
            # 「挂等待者」与「判定当前」之间没有 await 点 → 事件循环不会插入
            # 一次写入 → 不存在「刚写完就错过」的竞态。
            if self._satisfiedNow():
                event = self._snapshotEvent()
                self._consumeOnce()
                return event

            if timeout is None:
                event = await future
            else:
                event = await asyncio.wait_for(future, timeout)

            self._consumeOnce()
            return event
        finally:
            registered.remove_waiter(_onSatisfied)

    def _consumeOnce(self) -> None:
        """oneShot：本次订阅只生效一次 —— 消费掉那一次后**完全注销**。

        命中路径（``_onMatched``）与等待路径（``wait()``）都可能调用它，
        因此必须幂等 —— ``reset()`` 本身就是幂等的。
        """
        if self.oneShot:
            self.reset()

    def _satisfiedNow(self) -> bool:
        """当前条件是否已经成立（同步判定，不看变化事件）。"""
        store = self.session.vars
        if store is None:
            return False

        try:
            return bool(self.condition.evaluate(EvalContext(store)))
        except Exception:
            self.log.exception(
                "条件判定失败: watcher=%s condition=%s", self.id, self.condition
            )
            return False

    def _snapshotEvent(self) -> ConditionMatchedEvent:
        """构造「当前已成立」的快照事件（``change="snapshot"``）。

        等待时条件已经成立 → 没有引发它的那次变化。用合成事件表达「此刻成立」，
        保证 ``await`` 的返回值类型始终是 ``ConditionMatchedEvent``。
        """
        store = self.session.vars
        scope = self._registry.scope
        keys = sorted(self.condition.keys)
        key = keys[0] if keys else ""

        values = {k: store.get(k, MISSING) for k in keys}
        history = {k: store.history(k) for k in keys}

        trigger = VarChangedEvent(
            scope,
            key,
            values.get(key, MISSING),
            values.get(key, MISSING),
            "snapshot",
            direction="none",
            delta=None,
            seq=0,  # 合成事件：不占用会话序号（序号由真实变化产生）
        )

        return ConditionMatchedEvent(
            scope,
            self.id,
            self.condition,
            trigger,
            values,
            history,
        )

    def _traceFired(self, event: ConditionMatchedEvent) -> None:
        """把本次命中写进 Trace（仅 ``client.trace_watchers`` 开启时）。

        只记命中、不记变量变化：变量变化是高频事件，与 MUD 文本共享 ``buffer_lines``
        容量的 ring buffer 会把终端历史挤掉。命中进 Trace 后自动获得 seq、ring buffer
        留存、重连补发重放（以及将来的 DB 持久化）。
        """
        session = self.session
        if not getattr(session.context.client, "trace_watchers", False):
            return

        registered = getattr(self, "_registered", None)
        policy = registered.policy.value if registered is not None else ""

        trigger = event.trigger
        session._traces.appendWatcherFired(
            watcher_id=self.id,
            group=self.group,
            condition=repr(event.condition),
            policy=policy,
            key=trigger.key,
            change=trigger.change,
            direction=trigger.direction,
            delta=trigger.delta,
            old_value=trigger.old_value,
            new_value=trigger.new_value,
            values=event.values,
        )

    def reset(self):
        """复位对象：反注册条件、退订总线，并退出会话清单。

        与 Alias / Trigger 的 ``reset()`` **有意不同**：那两个只清匹配状态，
        对象仍留在会话清单里（可再次启用、再次匹配）；Watcher 的复位会注销条件
        并退订总线 —— 对象已**彻底失效**，因此必须同时退出会话清单，
        否则会留下「已反注册却仍被 ``#watcher`` 列出」的僵尸条目。
        """
        super().reset()

        registered = getattr(self, "_registered", None)
        if registered is not None:
            self._registry.unregister(self.id)
            self._registered = None

        subscription = getattr(self, "_subscription", None)
        if subscription is not None:
            subscription.unsubscribe()
            self._subscription = None

        # 条件已注销、总线已退订 → 对象彻底失效 → 同步移出会话清单（幂等）
        self.session.removeWatcherEntry(self.id)

    def unload(self):
        """卸载：与 ``Session._handle_objs`` 的 ``del`` 分支对接。

        ``_handle_objs`` 删除对象时只调 ``__unload__`` / ``unload``（不调 ``reset()``），
        没有这个方法的话条件会留在注册表、总线订阅也不会退订 —— 会话被总线引用住无法回收。
        """
        self.reset()

    def __detailed__(self) -> str:
        group = f'group = "{self.group}" ' if self.group else ""
        return (
            f'<{self.__class__.__name__}> id = "{self.id}" {group}'
            f"enabled = {self.enabled} condition = {self.condition!r}"
        )

    def __repr__(self) -> str:
        return self.__detailed__()


class SimpleWatcher(Watcher):
    """
    简单条件订阅 SimpleWatcher 类型，继承自 Watcher, 包含了 Watcher 的全部功能,
    并使用 CodeBlock 对象创建了 onSuccess 的使用场景。

    与 :class:`SimpleTrigger` 对称：``SimpleTrigger`` 在**匹配成功**时执行 code，
    ``SimpleWatcher`` 在**条件成立**时执行 code。

    .. code:: Python

        # 气血低于 30 时执行一段命令
        SimpleWatcher(session, Below("qi", 30), "use huaidan", id = "w_qi_low")

    触发次数受**触发策略**约束（与 Watcher 相同）：状态型条件默认 ``RISING``
    （只在「由假变真」那一次触发）；需要每次求值都触发请显式传
    ``policy = TriggerPolicy.ANY``。

    :param session: 本对象所属的会话，同 Watcher
    :param condition: 条件对象（见 ``pymud.extras.conditions``）
    :param code: str, 条件成立时执行的代码， 使用 CodeBlock 进行实现
    """

    def __init__(
        self,
        session: Session,
        condition: Any,
        code: str,
        *args,
        **kwargs,
    ):
        self._code = code
        self._codeblock = CodeBlock(code, var_eval=session.context.client.var_eval)
        super().__init__(session, condition, *args, **kwargs)

    def onSuccess(self, id, event):
        "覆盖了基类的默认 onSuccess方法，使用 CodeBlock 执行构造函数中传入的 code 参数"
        self._codeblock.execute(self.session, id=id, event=event)

    def __detailed__(self) -> str:
        group = f'group = "{self.group}" ' if self.group else ""
        return (
            f'<{self.__class__.__name__}> id = "{self.id}" {group}'
            f"enabled = {self.enabled} condition = {self.condition!r}"
            f' code = "{self._code}"'
        )

    def __repr__(self) -> str:
        return self.__detailed__()
