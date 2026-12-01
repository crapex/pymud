"""默认日志配置。

职责边界：
  1. 把 ``settings.log_level`` 落到 root logger 的级别上——**这是关键**。
     ``Logger.info()`` 会先经 ``isEnabledFor()`` 取 ``getEffectiveLevel()``；
     root 级别若仍是 WARNING，INFO 记录在产生之前就被丢弃，光装 handler 无用。
  2. 在 root 上挂一个 stderr StreamHandler，让框架与业务日志真正可见。

为什么不用 ``logging.config.dictConfig``：
  dictConfig 会**移除** logger 上所有既有 handler（``_clearExistingHandlers``
  还会 flush/close 它们），既会波及宿主应用自己装的 handler，也会破坏
  pytest 的 caplog 捕获。本模块改为程序化增删自己那一个 handler，
  用标记做幂等，不触碰别人的东西。
"""
from __future__ import annotations

import logging
import sys

from app_framework.config.settings import Settings

# 框架自己装的 handler 上的标记属性：用于重复装配时精准替换，避免重复输出
_MARK = "_app_framework_handler"

# 默认输出格式：时间 + 级别 + logger 名 + 消息
DEFAULT_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"

# uvicorn 自己的两个 logger。它们是 propagate=False，记录永远不会冒泡到 root，
# 所以光配 root 收不到——要落库必须把 handler 直接挂上去。
_UVICORN_LOGGERS = ("uvicorn.error", "uvicorn.access")


def resolve_level(log_level: str) -> int:
    """把配置里的级别名（info/warning/...）转成 logging 数值常量。

    无法识别的取值回退到 INFO——不因为一个拼写错误让进程起不来。
    """
    return getattr(logging, str(log_level).upper(), logging.INFO)


def _purge_ours() -> None:
    """移除此前由本模块挂上的 handler，保证重复装配不产生重复输出。

    只动带本模块标记的 handler，不碰宿主应用 / uvicorn / pytest 自己的。
    """
    targets = [logging.getLogger(), *(logging.getLogger(n) for n in _UVICORN_LOGGERS)]
    for lg in targets:
        for old in [h for h in lg.handlers if getattr(h, _MARK, False)]:
            lg.removeHandler(old)
            old.close()


def _attach_to_uvicorn(handler: logging.Handler) -> None:
    """把落库 handler 追加到 uvicorn 的两个 logger 上。

    用 ``addHandler``（追加语义）而非 dictConfig：后者会移除 logger 上所有
    既有 handler，把 uvicorn 自带的带色 stdout 输出一起干掉。
    """
    for name in _UVICORN_LOGGERS:
        lg = logging.getLogger(name)
        if handler not in lg.handlers:
            lg.addHandler(handler)


def setup_logging(
    settings: Settings,
    *,
    extra_handler: logging.Handler | None = None,
) -> None:
    """按配置装配 root logger。

    在 lifespan 启动期调用（而非 ``__init__``）：此时 uvicorn 的
    ``Config.__init__`` 已经跑完它自己的 dictConfig，本函数是最后生效的一方。

    参数:
        settings:      框架配置，提供 ``log_level``。
        extra_handler: 额外挂到 root 的 handler（如数据库落库 handler）。
                        框架自己同样会打标记，重复装配时一并替换；
                        挂上后 uvicorn 的两个 logger 也会收到它。
    """
    level = resolve_level(settings.log_level)
    root = logging.getLogger()
    root.setLevel(level)

    _purge_ours()

    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(logging.Formatter(DEFAULT_FORMAT))
    setattr(stream, _MARK, True)
    root.addHandler(stream)

    if extra_handler is not None:
        setattr(extra_handler, _MARK, True)
        root.addHandler(extra_handler)
        _attach_to_uvicorn(extra_handler)