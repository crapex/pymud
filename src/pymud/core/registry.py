"""条件注册表：按 key 索引 + 触发策略 + 同步求值。

背景
----
``ObservableDict`` 在变量写入的**同一瞬间**同步调用注册表求值，命中后把
``ConditionMatchedEvent`` 投到事件总线（异步派发）。

注册表**每个会话一份**（挂在 ``Session`` 上）：

- 天然隔离：条件只看本会话的变量，无需 scope 字段
- 生命周期对齐：会话销毁 → 注册表整体消失 → 零清理代码
- latch 天然分区：每个注册表一份，「由假变真」的去抖状态不会跨会话串味

跨会话观察走**应用级事件总线**（``PyMudApp.event_bus``），不经过注册表。

触发策略
--------
=========  ==================================================
策略        语义
=========  ==================================================
``EDGE``    每次求值为真就触发（变化型条件的默认）
``RISING``  由假变真才触发（状态型 / 历史型条件的默认，去抖）
``FALLING`` 由真变假才触发
``ANY``     每次求值都触发
=========  ==================================================
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from pymud.extras.conditions import Condition, EvalContext, TriggerPolicy
from pymud.extras.eventbus import EventBus
from pymud.extras.observable import (
    MISSING,
    ConditionMatchedEvent,
    ObservableDict,
    VarChangedEvent,
)

logger = logging.getLogger(__name__)


class RegisteredWatcher:
    """一条条件注册。"""

    def __init__(
        self,
        watcher_id: str,
        condition: Condition,
        *,
        policy: TriggerPolicy | None = None,
        group: str = "",
        enabled: bool = True,
    ) -> None:
        """
        :param watcher_id: 注册项唯一标识
        :param condition: 条件对象
        :param policy: 触发策略；缺省按条件族自动选（变化型 ``EDGE``，其余 ``RISING``）
        :param group: 分组名（便于脚本归类）
        :param enabled: 是否启用；停用的注册项不求值、也不更新 latch
        """
        self.id = watcher_id
        self.condition = condition
        self.policy = policy or (
            TriggerPolicy.EDGE if condition.is_edge else TriggerPolicy.RISING
        )
        self.group = group
        self.enabled = enabled
        #: 上次求值结果（「由假变真」的去抖记忆）
        self.latch = False
        #: 等待者（``Watcher.wait()`` 内部登记）：等「条件成立」而非等「命中」
        self._waiters: list[Callable[[ConditionMatchedEvent | None], None]] = []

    @property
    def keys(self) -> frozenset[str]:
        """条件依赖的变量名。"""
        return self.condition.keys

    @property
    def has_waiters(self) -> bool:
        """是否有等待者在等这个条件成立。"""
        return bool(self._waiters)

    def add_waiter(
        self, waiter: Callable[[ConditionMatchedEvent | None], None]
    ) -> None:
        """登记一个等待者。

        等待者收到 ``ConditionMatchedEvent`` 表示「条件已成立」；
        收到 ``None`` 表示「本注册项已被反注册」。

        :param waiter: 等待者回调（同步）
        """
        self._waiters.append(waiter)

    def remove_waiter(self, waiter: Callable[[ConditionMatchedEvent | None], None]) -> None:
        """注销一个等待者。"""
        try:
            self._waiters.remove(waiter)
        except ValueError:
            pass

    def notify_waiters(self, event: ConditionMatchedEvent | None) -> None:
        """通知全部等待者并清空（等待是一次性的）。

        :param event: 条件成立时传入命中的事件；``None`` 表示「已反注册」
        """
        waiters = list(self._waiters)
        self._waiters.clear()

        for waiter in waiters:
            try:
                waiter(event)
            except Exception:
                logger.exception("等待者回调失败: watcher=%s", self.id)

    def __repr__(self) -> str:
        return (
            f"<RegisteredWatcher id={self.id!r} policy={self.policy.value!r} "
            f"condition={self.condition!r}>"
        )


class WatcherRegistry:
    """条件注册表：``key → 注册项`` 索引 + 求值 + 触发策略。"""

    def __init__(self, bus: EventBus | None = None, *, scope: str = "") -> None:
        """
        :param bus: 事件总线（用于发布命中事件）
        :param scope: 作用域标识（会话名）
        """
        self._bus = bus
        self._scope = scope
        self._watchers: dict[str, RegisteredWatcher] = {}
        self._by_key: dict[str, list[RegisteredWatcher]] = {}
        self._wildcards: list[RegisteredWatcher] = []
        self._key_refs: dict[str, int] = {}
        self._store: ObservableDict | None = None

    @property
    def scope(self) -> str:
        """只读：作用域标识。"""
        return self._scope

    @property
    def watchers(self) -> dict[str, RegisteredWatcher]:
        """只读：全部注册项（按 id 索引）。"""
        return dict(self._watchers)

    def attach(self, store: ObservableDict) -> None:
        """绑定变量容器（注册时据此按需保留历史）。"""
        self._store = store

    ## ---------------------------------------------------------------
    ## 注册
    ## ---------------------------------------------------------------
    def register(
        self,
        condition: Condition,
        *,
        watcher_id: str,
        policy: TriggerPolicy | None = None,
        group: str = "",
        enabled: bool = True,
    ) -> RegisteredWatcher:
        """注册一个条件。

        注册即生效：条件依赖的变量会开始保留历史（仅被依赖的 key）。

        :param condition: 条件对象
        :param watcher_id: 唯一标识
        :param policy: 触发策略；缺省按条件族自动选
        :param group: 分组名
        :param enabled: 是否启用；停用时不预置 latch（与「停用不求值」一致）
        :return: 注册项
        """
        if watcher_id in self._watchers:
            raise ValueError(f"watcher_id 重复: {watcher_id}")

        registered = RegisteredWatcher(
            watcher_id,
            condition,
            policy=policy,
            group=group,
            enabled=enabled,
        )

        self._watchers[watcher_id] = registered

        # 容忍鸭子类型的条件对象（未继承 Condition 时可能没有 is_wildcard）
        if getattr(condition, "is_wildcard", False):
            # wildcard：任意变量变化都求值；不声明依赖 → 不保留任何历史
            self._wildcards.append(registered)
        else:
            for key in condition.keys:
                self._by_key.setdefault(key, []).append(registered)
                self._key_refs[key] = self._key_refs.get(key, 0) + 1

                if self._store is not None:
                    self._store.watch(key)

        # 预置 latch：让 RISING 的「由假变真」语义从注册那一刻起就准确。
        # 停用的注册项不求值、不更新 latch → 也不预置（否则启用后会漏掉一次真值变化）。
        if registered.enabled:
            self._prime(registered)

        return registered

    def unregister(self, watcher_id: str) -> None:
        """注销一个条件。"""
        registered = self._watchers.pop(watcher_id, None)
        if registered is None:
            return

        # 等待者以「已反注册」结束——否则会永久挂起
        registered.notify_waiters(None)

        if getattr(registered.condition, "is_wildcard", False):
            if registered in self._wildcards:
                self._wildcards.remove(registered)
            return

        for key in registered.keys:
            watchers = self._by_key.get(key)
            if watchers is not None and registered in watchers:
                watchers.remove(registered)

            if not watchers:
                self._by_key.pop(key, None)

            self._key_refs[key] = self._key_refs.get(key, 1) - 1

            if self._key_refs[key] <= 0:
                self._key_refs.pop(key, None)

                # 最后一个依赖者注销 → 不再保留该 key 的历史
                if self._store is not None:
                    self._store.unwatch(key)

    def get(self, watcher_id: str) -> RegisteredWatcher | None:
        """按 id 取注册项。"""
        return self._watchers.get(watcher_id)

    def clear(self) -> None:
        """注销全部条件。"""
        for watcher_id in list(self._watchers):
            self.unregister(watcher_id)

    ## ---------------------------------------------------------------
    ## 求值
    ## ---------------------------------------------------------------
    def has_watchers_for(self, key: str) -> bool:
        """是否有条件依赖该变量。

        有 wildcard 条件（未声明依赖）时恒为 ``True``——任意变量变化都要求值。
        """
        return bool(self._by_key.get(key)) or bool(self._wildcards)

    def evaluate(
        self,
        event: VarChangedEvent,
        store: ObservableDict,
    ) -> list[ConditionMatchedEvent]:
        """对依赖该变量的条件求值。

        由 ``ObservableDict`` 在写入的**同一瞬间**同步调用——判定基于写入后
        的即时状态，无竞态、无顺序歧义。命中的条件转成
        ``ConditionMatchedEvent`` 投到总线（异步派发）。

        :param event: 引发求值的变化事件
        :param store: 变量容器
        :return: 本次命中的事件列表
        """
        watchers = list(self._by_key.get(event.key, [])) + list(self._wildcards)
        if not watchers:
            return []

        ctx = EvalContext(store, event)

        matched: list[ConditionMatchedEvent] = []

        for registered in watchers:
            if not registered.enabled:
                # 被停用的注册项不求值、也不更新 latch
                continue

            try:
                result = bool(registered.condition.evaluate(ctx))
            except Exception:
                logger.exception(
                    "条件求值失败: watcher=%s condition=%s",
                    registered.id,
                    registered.condition,
                )
                continue

            # 触发策略只管「回调要不要触发」，latch 只管「去抖」——
            # 两者都不影响等待者：条件**成立**即唤醒。
            triggered = self._should_trigger(registered, result)

            has_waiters = result and registered.has_waiters
            if not triggered and not has_waiters:
                continue

            built = self._build_event(registered, event, store)

            if has_waiters:
                registered.notify_waiters(built)

            if triggered:
                matched.append(built)

        for item in matched:
            if self._bus is not None:
                self._bus.publish_nowait(item)

        return matched

    def _should_trigger(self, registered: RegisteredWatcher, result: bool) -> bool:
        """按触发策略判断是否触发，并维护 latch。"""
        policy = registered.policy

        if policy is TriggerPolicy.EDGE:
            # 变化型条件：每次求值为真就触发；latch 无意义
            return result

        if policy is TriggerPolicy.ANY:
            return True

        if policy is TriggerPolicy.RISING:
            trigger = result and not registered.latch
            registered.latch = result
            return trigger

        if policy is TriggerPolicy.FALLING:
            trigger = (not result) and registered.latch
            registered.latch = result
            return trigger

        return result

    def _prime(self, registered: RegisteredWatcher) -> None:
        """注册时静默求值一次，只为建立 latch（不触发、不发布）。"""
        if self._store is None:
            return

        try:
            registered.latch = bool(registered.condition.evaluate(EvalContext(self._store)))
        except Exception:
            logger.exception(
                "条件预置失败: watcher=%s condition=%s",
                registered.id,
                registered.condition,
            )

    def _build_event(
        self,
        registered: RegisteredWatcher,
        event: VarChangedEvent,
        store: ObservableDict,
    ) -> ConditionMatchedEvent:
        """构造命中事件：带上涉及变量的当前值与历史快照。"""
        keys = sorted(registered.condition.keys)

        values: dict[str, Any] = {}
        history: dict[str, Any] = {}

        for key in keys:
            values[key] = store.get(key, MISSING)
            history[key] = store.history(key)

        return ConditionMatchedEvent(
            self._scope,
            registered.id,
            registered.condition,
            event,
            values,
            history,
        )


__all__ = ["RegisteredWatcher", "WatcherRegistry"]
