
from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar, cast

logger = logging.getLogger(__name__)


class Event:
    """Base class for all application events."""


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

    Designed for use from a single asyncio event loop.
    This class is not thread-safe.
    """

    def __init__(self) -> None:
        self._handlers: dict[
            type[Event],
            dict[int, _InternalHandler],
        ] = {}
        self._next_token = 0
        self._closed = False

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

    async def __aenter__(self) -> EventBus:
        if self._closed:
            raise RuntimeError("EventBus is closed")
        return self

    async def __aexit__(self, *args: object) -> None:
        self.close()