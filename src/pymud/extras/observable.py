"""可观察字典：键只允许字符串，真实变化产出事件。

背景
----
会话变量原先是裸 ``DotDict``（``Session._variables``）。换成 ``ObservableDict``
后：

- **键只允许字符串**——与 ``Session.setVariable`` 的既有约定一致
- 只有**真实变化**（类型不同或值不同）才产出 ``VarChangedEvent``；重复赋同值
  不发事件（变量写入是热路径，噪音必须小）
- 删除类操作（``del`` / ``pop`` / ``popitem`` / ``clear``）产出 ``delete`` 事件
- 字典的私有状态（总线 / 作用域 / 注册表 / 历史）**不进字典内容**，也不会被
  当成变量
- pickle 只带走数据，不带总线 / 注册表 / 历史

事件本身是**事实**：谁变了、从什么变成什么。判断「这次变化是否满足我的要求」
归订阅者（见 ``pymud.extras.conditions``）。

注意：属性名 ``bus`` 与 ``scope`` 被只读属性占用，不要拿来当变量名。
"""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Iterator, Mapping

from pymud.extras.eventbus import Event, EventBus
from pymud.extras.extras import DotDict
from pymud.extras.history import ValueHistory, VarSample

if TYPE_CHECKING:  # pragma: no cover - 仅供类型检查
    from pymud.core.registry import WatcherRegistry

logger = logging.getLogger(__name__)

#: 嵌套冒泡的最大深度（防环之外的兜底）
_MAX_BUBBLE_DEPTH = 64


class _Missing:
    """哨兵类型：表示「不存在」，区别于「值为 None」。"""

    _instance: "_Missing | None" = None

    def __new__(cls) -> "_Missing":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "<MISSING>"

    def __bool__(self) -> bool:
        return False


#: 「该键原本不存在」的哨兵值
MISSING = _Missing()


class _Unset:
    """哨兵类型：表示「未指定」（区别于显式的 ``None``）。"""

    def __repr__(self) -> str:
        return "<UNSET>"


#: 「未指定」哨兵值
_UNSET = _Unset()


class VarChangedEvent(Event):
    """变量变化事件（事实）。

    字段
    ----
    scope
        作用域标识：会话名（全局变量用 ``"global"``）。
    key
        变量名。
    old_value
        旧值；原先不存在时为 :data:`MISSING`。
    new_value
        新值；删除时同样为 :data:`MISSING`（与 old 对称，避免「删掉了但
        new_value 是 None」的歧义）。
    change
        变化性质：``"set"``（写入）、``"delete"``（删除）或 ``"nested"``
        （嵌套值变化冒泡 / 显式 ``touch``——值对象未变）。
    direction
        数值可比较时的方向：``"up"`` / ``"down"`` / ``"none"``。
    delta
        数值可比较时的变化量（``new - old``），否则为 ``None``。
    seq
        会话内单调递增序号。
    at
        变化时刻（wall clock 秒）。
    """

    __slots__ = (
        "scope",
        "key",
        "old_value",
        "new_value",
        "change",
        "direction",
        "delta",
        "seq",
        "at",
    )

    def __init__(
        self,
        scope: str,
        key: str,
        old_value: Any,
        new_value: Any,
        change: str,
        *,
        direction: str = "none",
        delta: float | int | None = None,
        seq: int = 0,
        at: float | None = None,
    ) -> None:
        self.scope = scope
        self.key = key
        self.old_value = old_value
        self.new_value = new_value
        self.change = change
        self.direction = direction
        self.delta = delta
        self.seq = seq
        self.at = time.time() if at is None else at

    def __repr__(self) -> str:
        return (
            f"<VarChangedEvent scope={self.scope!r} key={self.key!r} "
            f"change={self.change!r} {self.old_value!r} -> {self.new_value!r}>"
        )


class ConditionMatchedEvent(Event):
    """条件命中事件。

    字段
    ----
    scope
        作用域标识（会话名）。
    watcher_id
        命中该条件的注册项标识。
    condition
        命中的条件对象。
    trigger
        引发本次求值的变化事件（``VarChangedEvent``）。
    values
        条件涉及的变量的**当前值**快照。
    history
        条件涉及的变量的**历史序列**快照。
    matched_at
        命中时刻（wall clock 秒）。
    """

    __slots__ = ("scope", "watcher_id", "condition", "trigger", "values", "history", "matched_at")

    def __init__(
        self,
        scope: str,
        watcher_id: str,
        condition: Any,
        trigger: VarChangedEvent,
        values: Mapping[str, Any],
        history: Mapping[str, tuple[VarSample, ...]],
        *,
        matched_at: float | None = None,
    ) -> None:
        self.scope = scope
        self.watcher_id = watcher_id
        self.condition = condition
        self.trigger = trigger
        self.values = dict(values)
        self.history = dict(history)
        self.matched_at = time.time() if matched_at is None else matched_at

    def __repr__(self) -> str:
        return (
            f"<ConditionMatchedEvent scope={self.scope!r} "
            f"watcher={self.watcher_id!r} condition={self.condition!r}>"
        )


class _ObservableState:
    """字典的私有状态容器（不进字典内容，不参与 pickle）。"""

    __slots__ = ("bus", "scope", "registry", "history", "seq", "silent", "parents")

    def __init__(
        self,
        bus: EventBus | None = None,
        scope: str = "",
        registry: "WatcherRegistry | None" = None,
    ) -> None:
        self.bus = bus
        self.scope = scope
        self.registry = registry
        self.history: dict[str, Any] = {}
        self.seq = 0
        self.silent = 0
        #: 父容器链接 ``[(父容器, key), ...]``——嵌套变化据此向上冒泡
        self.parents: list[tuple[Any, str]] = []


class ObservableDict(DotDict):
    """可观察字典：键只允许字符串，真实变化产出事件。

    - 继承 ``DotDict``：保留点访问（``d.hp``）与 ``isinstance(x, DotDict)``
    - 键只允许字符串，其它类型抛 ``TypeError``
    - 值可以是任意类型
    - 只有真实变化才产出事件；重复赋同值不产出
    - 私有状态（总线 / 作用域 / 注册表 / 历史）不进字典内容
    """

    def __init__(
        self,
        bus: EventBus | None = None,
        *,
        scope: str = "",
        initial: Mapping[str, Any] | None = None,
        registry: "WatcherRegistry | None" = None,
    ) -> None:
        """
        :param bus: 事件总线；``None`` 表示不发布事件
        :param scope: 作用域标识，写进事件供订阅者过滤
        :param initial: 初始内容（静默写入，不产出事件）
        :param registry: 条件注册表（``None`` 表示没有条件订阅）
        """
        super().__init__()
        object.__setattr__(self, "_ObservableDict__state", _ObservableState(bus, scope, registry))

        if initial:
            for key, value in dict(initial).items():
                self._check_key(key)
                dict.__setitem__(self, key, value)

    ## ---------------------------------------------------------------
    ## 只读访问器（属性名被占用，勿作变量名）
    ## ---------------------------------------------------------------
    @property
    def bus(self) -> EventBus | None:
        """只读：本字典绑定的事件总线。"""
        return self.__state.bus

    @property
    def scope(self) -> str:
        """只读：本字典的作用域标识。"""
        return self.__state.scope

    @property
    def registry(self) -> "WatcherRegistry | None":
        """只读：本字典绑定的条件注册表。"""
        return self.__state.registry

    ## ---------------------------------------------------------------
    ## 写入路径
    ## ---------------------------------------------------------------
    def __setattr__(self, name: str, value: Any) -> None:
        # 私有状态（名称改写后形如 _ObservableDict__state）走 object.__setattr__，
        # 不进字典内容；其余一律按变量写入（走校验 + 事件）。
        if name.startswith("_ObservableDict__"):
            object.__setattr__(self, name, value)
            return

        self[name] = value

    def __setitem__(self, key: str, value: Any) -> None:
        self._check_key(key)

        old_value = self.get(key, MISSING)
        changed = _is_changed(old_value, value)

        dict.__setitem__(self, key, value)
        self._relink(key, old_value, value)

        if changed:
            self._handle_change(key, old_value, value, "set")

    def __delitem__(self, key: str) -> None:
        self._check_key(key)

        old_value = self[key]  # 不存在则抛 KeyError（dict 语义）
        dict.__delitem__(self, key)
        self._unlink_value(key, old_value)

        self._handle_change(key, old_value, MISSING, "delete")

    def pop(self, key: str, default: Any = MISSING) -> Any:
        """删除并返回键的值；真的删掉了才产出 ``delete`` 事件。"""
        self._check_key(key)

        if key not in self:
            if default is MISSING:
                raise KeyError(key)
            return default

        old_value = self[key]
        dict.__delitem__(self, key)
        self._unlink_value(key, old_value)

        self._handle_change(key, old_value, MISSING, "delete")

        return old_value

    def popitem(self) -> tuple[str, Any]:
        """删除并返回最后一个键值对（dict 语义：后进先出）。"""
        key, value = dict.popitem(self)
        self._unlink_value(key, value)
        self._handle_change(key, value, MISSING, "delete")
        return key, value

    def clear(self) -> None:
        """清空字典；逐键产出 ``delete`` 事件。"""
        items = list(dict.items(self))
        dict.clear(self)

        for key, value in items:
            self._unlink_value(key, value)
            self._handle_change(key, value, MISSING, "delete")

    def update(self, other: Any = None, /, **kwargs: Any) -> None:
        """批量更新；逐键走写入路径（逐键产出事件）。"""
        if other is not None:
            for key, value in dict(other).items():
                self[key] = value

        for key, value in kwargs.items():
            self[key] = value

    def setdefault(self, key: str, default: Any = None) -> Any:
        """键不存在时写入并产出事件；已存在则原样返回。"""
        if key in self:
            return self[key]

        self[key] = default
        return default

    @contextmanager
    def quiet(self) -> Iterator["ObservableDict"]:
        """静默上下文：块内的所有变更照常写入，但**不产出事件**。

        用于批量导入（autoload）等「不想打扰订阅者」的场景。
        """
        state = self.__state
        state.silent += 1
        try:
            yield self
        finally:
            state.silent -= 1

    def touch(self, key: str) -> None:
        """强制重算：不改值，产出 ``change="nested"`` 事件。

        用于**嵌套值被原地修改**、外层却无感知的场景（``vars.cfg["x"] = 1``）——
        显式通知依赖该 key 的条件重新求值。

        - **不记历史样本**（值对象未变，否则 ``StableFor`` 语义被污染）
        - 内置变化型条件（``Changed`` / ``SetTo`` / ``Increased`` /
          ``Decreased`` / ``Deleted`` / ``Created``）都**不匹配**
        - 状态型条件会重新求值，值未变 → latch 不变 → ``RISING`` 不重复触发
        - key 不存在时不抛错（产出 ``MISSING`` 的 nested 事件）

        嵌套字典若作为本字典的值，会**自动冒泡**（见 :meth:`_notify_parents`），
        一般无需手工调用。
        """
        self._check_key(key)

        value = self.get(key, MISSING)
        self._handle_change(key, value, value, "nested")

    ## ---------------------------------------------------------------
    ## 父子链接（嵌套冒泡）
    ## ---------------------------------------------------------------
    def _link(self, parent: "ObservableDict", key: str) -> None:
        """登记「本字典是 ``parent[key]`` 的值」——嵌套变化据此向上冒泡。

        链接按**身份**比较（``is``）：两个内容相同的容器是两条不同的链接，
        不能用 ``==``（dict 按内容相等）。
        """
        parents = self.__state.parents

        for existing_parent, existing_key in parents:
            if existing_parent is parent and existing_key == key:
                return

        parents.append((parent, key))

    def _unlink(self, parent: "ObservableDict", key: str) -> None:
        """解除与 ``parent[key]`` 的链接（重新赋值 / 删除时必须调用）。"""
        parents = self.__state.parents

        for index, (existing_parent, existing_key) in enumerate(parents):
            if existing_parent is parent and existing_key == key:
                del parents[index]
                return

    def _relink(self, key: str, old_value: Any, new_value: Any) -> None:
        """写入后维护父子链接：解绑旧值、绑定新值。"""
        if isinstance(old_value, ObservableDict) and old_value is not new_value:
            old_value._unlink(self, key)

        if isinstance(new_value, ObservableDict):
            new_value._link(self, key)

    def _unlink_value(self, key: str, old_value: Any) -> None:
        """删除后解除旧值的父子链接。"""
        if isinstance(old_value, ObservableDict):
            old_value._unlink(self, key)

    def _notify_parents(
        self,
        seen: frozenset[tuple[int, str]] = frozenset(),
    ) -> None:
        """把变化冒泡给所有父容器。

        :param seen: 本次冒泡链上已处理过的 ``(id(容器), key)``——用于防环
        """
        for parent, key in list(self.__state.parents):
            marker = (id(parent), key)

            if marker in seen:
                # 成环：这条链已经冒泡过同一目标，停止
                continue

            if len(seen) >= _MAX_BUBBLE_DEPTH:
                logger.warning(
                    "嵌套冒泡超过深度上限 %d，停止向上冒泡: key=%s",
                    _MAX_BUBBLE_DEPTH,
                    key,
                )
                return

            parent._bubble(key, seen | {marker})

    def _bubble(self, key: str, seen: frozenset[tuple[int, str]]) -> None:
        """收到子容器冒泡：产出 nested 事件并继续向上。"""
        value = self.get(key, MISSING)
        self._handle_change(key, value, value, "nested", seen=seen)

    ## ---------------------------------------------------------------
    ## 值历史（按需保留）
    ## ---------------------------------------------------------------
    def watch(self, key: str) -> None:
        """开始为该 key 保留历史。

        历史**按需保留**：只有被条件声明依赖的 key 才需要，内存与变量总数解耦。
        注册 watcher 时由注册表调用；最后一个依赖者注销时调用 :meth:`unwatch`。
        """
        self._check_key(key)

        history = self.__state.history
        if key not in history:
            history[key] = ValueHistory()

    def unwatch(self, key: str) -> None:
        """停止保留该 key 的历史，并清空其样本。"""
        self.__state.history.pop(key, None)

    def history(self, key: str) -> tuple[VarSample, ...]:
        """该 key 的历史样本（旧 → 新）；未被 watch 时为空元组。"""
        item = self.__state.history.get(key)
        return item.samples() if item is not None else ()

    def previous(self, key: str) -> Any:
        """该 key 的上一个值；没有历史时为 :data:`MISSING`。"""
        item = self.__state.history.get(key)
        if item is None:
            return MISSING

        sample = item.previous()
        return MISSING if sample is None else sample.value

    def delta(self, key: str) -> float | int | None:
        """该 key 最近一次的变化量；不可比较或没有历史时为 ``None``。"""
        item = self.__state.history.get(key)
        return item.delta() if item is not None else None

    def reset_history(self) -> None:
        """清空全部历史（会话复位时调用）。"""
        for item in self.__state.history.values():
            item.clear()

    ## ---------------------------------------------------------------
    ## 绑定
    ## ---------------------------------------------------------------
    def bind(
        self,
        bus: "EventBus | None | _Unset" = _UNSET,
        *,
        scope: str | None = None,
        registry: "WatcherRegistry | None | _Unset" = _UNSET,
    ) -> None:
        """重新绑定总线 / 作用域 / 注册表（反序列化后使用）。

        只有**显式传入**的参数会被覆盖：``bind(registry=r)`` 不会把总线清空。
        """
        state = self.__state

        if bus is not _UNSET:
            state.bus = bus  # type: ignore[assignment]

        if scope is not None:
            state.scope = scope

        if registry is not _UNSET:
            state.registry = registry  # type: ignore[assignment]

    ## ---------------------------------------------------------------
    ## 事件
    ## ---------------------------------------------------------------
    def _check_key(self, key: Any) -> None:
        if not isinstance(key, str):
            raise TypeError(
                f"变量名必须是字符串，收到 {type(key).__name__}"
            )

    def _handle_change(
        self,
        key: str,
        old_value: Any,
        new_value: Any,
        change: str,
        *,
        seen: frozenset[tuple[int, str]] = frozenset(),
    ) -> None:
        """一次变化的后续处理：记历史 → 条件求值 → 发布事件 → 向上冒泡。"""
        state = self.__state

        if state.silent > 0:
            return

        # 先记历史：条件求值（如「连续变大」）要看到刚发生的这次变化。
        # 只有真实写入才记——nested（冒泡 / touch）值对象未变，不记，
        # 否则 StableFor 的语义会被污染。
        if change == "set":
            item = state.history.get(key)
            if item is not None:
                item.append(new_value)

        bus = state.bus
        registry = state.registry

        has_bus = bus is not None and bus.has_subscribers(VarChangedEvent)
        has_registry = registry is not None and registry.has_watchers_for(key)

        if has_bus or has_registry:
            state.seq += 1

            direction, delta = _direction_and_delta(old_value, new_value)

            event = VarChangedEvent(
                state.scope,
                key,
                old_value,
                new_value,
                change,
                direction=direction,
                delta=delta,
                seq=state.seq,
            )

            if has_registry:
                assert registry is not None
                registry.evaluate(event, self)

            if has_bus:
                assert bus is not None
                bus.publish_nowait(event)

        # 冒泡：无论本层有没有订阅者，父容器都可能关心
        if state.parents:
            self._notify_parents(seen)

    ## ---------------------------------------------------------------
    ## pickle
    ## ---------------------------------------------------------------
    def __getstate__(self) -> dict[str, Any]:
        """pickle 状态：只带走作用域与数据（不带总线 / 注册表 / 历史）。"""
        return {"scope": self.__state.scope, "items": dict(self)}

    def __setstate__(self, state: Any) -> None:
        """反序列化：静默恢复数据，不产出事件、不补历史。"""
        object.__setattr__(self, "_ObservableDict__state", _ObservableState())

        data = state if isinstance(state, dict) else {}
        items = data.get("items", {})
        scope = data.get("scope", "")

        dict.clear(self)
        for key, value in dict(items).items():
            dict.__setitem__(self, key, value)

        self.__state.scope = scope

    def __reduce__(self) -> tuple[Any, ...]:
        """pickle 协议：走 ``__setstate__``，避免 dictitems 逐项触发 ``__setitem__``。"""
        return (type(self), (), self.__getstate__())


def _is_changed(old_value: Any, new_value: Any) -> bool:
    """判断新旧值是否构成一次「真实变化」。

    - 原先不存在 → 变化
    - 类型不同 → 变化（``1`` 与 ``1.0``、``1`` 与 ``True``）
    - 值不同 → 变化
    - 比较抛异常（如 numpy 数组）→ 视为变化
    """
    if old_value is MISSING:
        return True

    if type(old_value) is not type(new_value):
        return True

    try:
        return bool(old_value != new_value)
    except Exception:
        return True


def _direction_and_delta(old_value: Any, new_value: Any) -> tuple[str, float | int | None]:
    """计算方向与变化量；不可比较时返回 ``("none", None)``。"""
    if old_value is MISSING or new_value is MISSING:
        return "none", None

    if isinstance(old_value, bool) or isinstance(new_value, bool):
        return "none", None

    if not isinstance(old_value, (int, float)) or not isinstance(new_value, (int, float)):
        return "none", None

    delta = new_value - old_value

    if delta > 0:
        return "up", delta
    if delta < 0:
        return "down", delta

    return "none", delta


__all__ = [
    "MISSING",
    "ConditionMatchedEvent",
    "ObservableDict",
    "VarChangedEvent",
]
