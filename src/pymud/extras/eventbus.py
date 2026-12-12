
from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar, cast

logger = logging.getLogger(__name__)


class Event:
    """Base class for all application events."""

    __slots__ = ()


E = TypeVar("E", bound=Event)

EventHandler = Callable[[E], None | Awaitable[None]]
_InternalHandler = Callable[[Event], None | Awaitable[None]]

class Subscription:
    """Handle for one registered event handler."""

    __slots__ = ("_bus", "_event_type", "_token")

    def __init__(
        self,
        bus: EventBus,
        event_type: type[Event],
        token: int,
    ) -> None:
        self._bus = bus
        self._event_type = event_type
        self._token = token

    @property
    def is_active(self) -> bool:
        return self._bus._has_subscription(
            self._event_type,
            self._token,
        )

    def unsubscribe(self) -> None:
        self._bus._unsubscribe(
            self._event_type,
            self._token,
        )

    def __enter__(self) -> Subscription:
        return self

    def __exit__(self, *args: object) -> None:
        self.unsubscribe()

    async def __aenter__(self) -> Subscription:
        return self

    async def __aexit__(self, *args: object) -> None:
        self.unsubscribe()

class EventBus:
    """Asynchronous, in-process event bus.

    Supports both synchronous and asynchronous handlers.

    Dispatch rules:
    - Handlers run sequentially in subscription order.
    - Subscriptions to base event classes receive subclass events.
    - Handler exceptions are logged; remaining handlers still run.
    - Unsubscription affects future dispatch selection.
    - A handler already selected for dispatch may still execute.

    Two publish paths:
    - ``await publish(event)``: 直接派发，调用方等待全部处理器完成。
    - ``publish_nowait(event)``: 同步入口，事件入队，由内部 dispatcher 任务
      按 FIFO 串行派发（适用于同步代码，如变量写入）。

    Designed for use from a single asyncio event loop.
    This class is not thread-safe.
    """

    def __init__(self, *, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self._handlers: dict[
            type[Event],
            dict[int, _InternalHandler],
        ] = {}
        self._next_token = 0
        self._closed = False
        self._loop = loop
        self._queue: asyncio.Queue[Event] | None = None
        self._dispatcher: asyncio.Task[None] | None = None

    def subscribe(
        self,
        event_type: type[E],
        handler: EventHandler[E],
    ) -> Subscription:
        """Register a handler and return its subscription handle."""
        if not isinstance(event_type, type) or not issubclass(
            event_type, Event
        ):
            raise TypeError("event_type must be an Event subclass")

        if not callable(handler):
            raise TypeError("handler must be callable")

        if self._closed:
            raise RuntimeError("EventBus is closed")

        token = self._next_token
        self._next_token += 1

        handlers = self._handlers.setdefault(event_type, {})
        handlers[token] = cast(_InternalHandler, handler)

        return Subscription(self, event_type, token)

    async def publish(self, event: Event) -> None:
        """Publish an event and await all matching handlers."""
        if not isinstance(event, Event):
            raise TypeError("event must be an Event instance")

        if self._closed:
            raise RuntimeError("EventBus is closed")

        # Snapshot matching handlers before dispatch.
        selected = sorted(
            (
                (token, handler)
                for event_type, handlers in self._handlers.items()
                if isinstance(event, event_type)
                for token, handler in handlers.items()
            ),
            key=lambda item: item[0],
        )

        for _, handler in selected:
            try:
                result = handler(event)

                if inspect.isawaitable(result):
                    await result

            except Exception:
                logger.exception(
                    "Event handler failed for %s",
                    type(event).__qualname__,
                )

    def has_subscribers(self, event_type: type[Event]) -> bool:
        """判断是否存在能收到该类型事件的处理器。

        派发规则是 ``isinstance`` 匹配，所以订阅了基类（如 ``Event``）的处理器
        也算数。热路径可用它在构造事件前先做一次廉价判断。

        :param event_type: 待判断的事件类型
        :return: 有处理器会收到该类型事件时返回 ``True``
        """
        return any(
            issubclass(event_type, registered) for registered in self._handlers
        )

    def publish_nowait(self, event: Event) -> bool:
        """同步发布：事件入队，由内部 dispatcher 任务按 FIFO 串行派发。

        与 ``publish()`` 的区别：

        - 不需要 ``await``，可在同步代码里调用（如变量写入）
        - 顺序保证：按入队顺序派发，同一事件不会与其它事件交错
        - 失败降级：总线已关闭 / 当前没有运行中的事件循环时，记日志并返回
          ``False``——fire-and-forget 路径不抛异常，避免关停期的写入打断调用方

        :param event: 待发布的事件
        :return: 是否成功入队
        """
        if not isinstance(event, Event):
            raise TypeError("event must be an Event instance")

        if self._closed:
            logger.warning(
                "EventBus 已关闭，事件被丢弃: %s",
                type(event).__qualname__,
            )
            return False

        try:
            loop = self._ensure_loop()
        except RuntimeError:
            logger.warning(
                "没有运行中的事件循环，事件被丢弃: %s",
                type(event).__qualname__,
            )
            return False

        if self._queue is None:
            self._queue = asyncio.Queue()
            self._dispatcher = loop.create_task(self._dispatch_loop())

        self._queue.put_nowait(event)
        return True

    async def drain(self) -> None:
        """等待已入队的事件全部派发完毕。"""
        queue = self._queue
        if queue is not None:
            await queue.join()

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        """取出（并锁定）总线绑定的事件循环。

        :raises RuntimeError: 当前没有运行中的事件循环时抛出
        """
        running = asyncio.get_running_loop()

        if self._loop is None:
            self._loop = running
        elif self._loop is not running:
            logger.warning(
                "EventBus 绑定的事件循环与当前运行的事件循环不一致，仍使用已绑定的循环"
            )

        return self._loop

    async def _dispatch_loop(self) -> None:
        """内部 dispatcher 任务：按 FIFO 逐个派发事件。"""
        queue = self._queue
        if queue is None:
            return

        while True:
            event = await queue.get()
            try:
                if self._closed:
                    break

                await self.publish(event)

            except asyncio.CancelledError:
                raise

            except Exception:
                logger.exception(
                    "事件派发失败: %s",
                    type(event).__qualname__,
                )

            finally:
                queue.task_done()

    def _unsubscribe(
        self,
        event_type: type[Event],
        token: int,
    ) -> None:
        handlers = self._handlers.get(event_type)

        if handlers is None:
            return

        handlers.pop(token, None)

        if not handlers:
            self._handlers.pop(event_type, None)

    def _has_subscription(
        self,
        event_type: type[Event],
        token: int,
    ) -> bool:
        return token in self._handlers.get(event_type, {})

    @property
    def is_closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        """Close the bus and remove all subscriptions."""
        self._closed = True
        self._handlers.clear()

        if self._dispatcher is not None:
            self._dispatcher.cancel()
            self._dispatcher = None

        if self._queue is not None:
            # 清空未派发的事件并逐个 task_done，避免 drain() 永久等待
            while not self._queue.empty():
                self._queue.get_nowait()
                self._queue.task_done()

            self._queue = None

    async def __aenter__(self) -> EventBus:
        if self._closed:
            raise RuntimeError("EventBus is closed")
        return self

    async def __aexit__(self, *args: object) -> None:
        self.close()