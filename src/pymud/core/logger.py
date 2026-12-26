"""会话级记录器（Logger）：命名日志写入会话 SQLite 库，默认 Logger 仅作 trace 开关。

会话销毁不再落盘 ``log/*.log`` 文件；写入统一经 app 层注入的持久化端口
（``SessionSink``）入队并批量落库。
"""
from __future__ import annotations

import datetime
import logging
import time
from typing import Any

from pymud.core import PLAIN_TEXT_REGX
from pymud.i18n import t

_log = logging.getLogger("pymud.Logger")


class Logger:
    """
    PyMUD 的会话级记录器。

    - 命名记录器（名称 ≠ 会话名）：``log()`` 写入本会话数据库 ``logger_logs`` 表；
    - 默认记录器（名称 == 会话名）：只作为本会话运行时 ``trace_enabled`` 开关，
      ``log()`` 不写入 ``logger_logs``；trace 数据仍写入 ``traces`` 表。

    :param name: 记录器名称（同一会话内唯一；不同会话互相独立）
    :param mode: 记录模式 ``a`` 追加 / ``w`` 覆写默认流 / ``n`` 新建批次（仅命名记录器有效）
    :param encoding: 保留参数（SQLite 固定 UTF-8，不再生效）
    :param errors: 保留参数（不再生效）
    :param raw: 是否保留 ANSI 标记；``False`` 时入库前剥离 ANSI
    :param sink: 会话持久化端口（由 ``Session.getLogger`` 注入；缺省 = 不可写）
    :param trace_switch: 是否为默认会话日志（trace 开关）
    """

    def __init__(
        self,
        name,
        mode="a",
        encoding="utf-8",
        errors="ignore",
        raw=False,
        *,
        sink: Any = None,
        trace_switch: bool = False,
    ):
        self._name = str(name)
        self._mode = "a"
        self.mode = mode
        self._enabled = False
        self._raw = bool(raw)
        self._encoding = encoding
        self._errors = errors
        self._sink = sink
        self._trace_switch = bool(trace_switch)
        self._run = ""
        self._closed = False

    @property
    def name(self):
        "记录器名称，仅在创建时设置，过程中只读"
        return self._name

    @property
    def is_trace_switch(self) -> bool:
        """是否为默认会话日志（只做 trace_enabled 开关，不写 logger_logs）。"""
        return self._trace_switch

    @property
    def run(self) -> str:
        """当前批次标签：``a``/``w`` 为空串，``n`` 为启动时刻标签。"""
        return self._run

    @property
    def blocked_by_persistence(self) -> bool:
        """用户意图开启，但被持久化总闸拦截。"""
        if self._sink is None or self._sink.enabled:
            return False
        if self._trace_switch:
            return bool(self._sink.trace_enabled)
        return bool(self._enabled)

    @property
    def enabled(self):
        """
        有效使能状态：同时要求持久化端口存在且持久化总闸开启。

        默认会话日志映射本会话运行时 ``trace_enabled``；命名记录器映射自身开关。
        """
        if self._sink is None:
            return False
        if not self._sink.enabled:
            return False
        if self._trace_switch:
            return bool(self._sink.trace_enabled)
        return bool(self._enabled)

    @enabled.setter
    def enabled(self, enabled):
        value = bool(enabled)
        if self._sink is None:
            if value:
                _log.warning(t("logger.persistence.unavailable", logger=self._name))
            self._enabled = False
            return

        if self._trace_switch:
            if value:
                if not self._sink.enabled:
                    _log.warning(t("logger.blocked.master", logger=self._name))
                    return
                self._sink.set_trace_enabled(True)
                self._enabled = True
            else:
                self._sink.set_trace_enabled(False)
                self._enabled = False
            return

        if not value:
            self._enabled = False
            return

        if not self._sink.enabled:
            _log.warning(t("logger.blocked.master", logger=self._name))
            return
        if self._enabled:
            return

        mode = self._mode
        if mode not in ("a", "w", "n"):
            raise ValueError(t("Logger.logmode.error", mode=mode))
        if mode == "w":
            self._run = ""
            # 同队列先清默认流，再写后续日志，避免清空晚于新记录落库
            self._sink.clear_logger_stream(self._name, "")
        elif mode == "n":
            self._run = datetime.datetime.now().strftime("%Y_%m_%d_%H_%M_%S_%f")
        else:
            self._run = ""
        self._enabled = True

    @property
    def raw(self):
        "属性，设置和获取是否记录带有ANSI标记的原始记录"
        return self._raw

    @raw.setter
    def raw(self, val: bool):
        self._raw = bool(val)

    @property
    def mode(self):
        "属性，记录器模式，可为 a, w, n"
        return self._mode

    @mode.setter
    def mode(self, value):
        if value in ("a", "w", "n"):
            self._mode = value

    def log(self, msg):
        """
        记录一条日志。默认会话日志不写 ``logger_logs``（no-op）；
        命名记录器仅在有效使能时入队，由 ``SessionSink`` 异步批量落库。
        """
        if self._trace_switch or self._sink is None:
            return
        if not self.enabled:
            return
        text = msg if isinstance(msg, str) else str(msg)
        if not self._raw:
            text = PLAIN_TEXT_REGX.sub("", text)
        self._sink.record_logger_log(
            self._name,
            text,
            run=self._run,
            raw=self._raw,
            ts_ns=time.time_ns(),
        )

    def close(self) -> None:
        """会话关闭时解除绑定（不抛异常；不改变持久化配置）。"""
        if self._closed:
            return
        self._closed = True
        if self._trace_switch and self._sink is not None:
            self._sink.set_trace_enabled(False)
        self._enabled = False
        self._sink = None
