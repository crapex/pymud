"""条件族：变化型（边沿）/ 状态型（电平）/ 历史型 + 组合类。

背景
----
变量的「原始变化」只是事实。订阅者真正想要的是**判断逻辑**：单个变量变大/变小、
连续 N 次变大、多个变量的组合成立……这些表达成条件对象，由条件注册表求值。

两族语义（红线）
----------------
- **变化型**（``Changed`` / ``Increased`` / ``Decreased`` / ``Deleted`` /
  ``SetTo`` / ``Created``）：边沿触发，只看这一次变更的事实。组合规则：
  - ``AnyOf`` 允许任意多个变化型子条件（任一事件谓词成立即可）；
  - ``AllOf`` 直接子条件中最多一个变化型（嵌套 ``AnyOf`` 视为一个边沿谓词），
    其余必须是状态型 / 历史型；
  - ``Not`` 不允许任何变化型子条件。
- **状态型 / 历史型**（``Equals`` / ``Below`` / ``Above`` / ``Between`` /
  ``Truthy`` / ``ConsecutiveRise`` / ``ConsecutiveFall`` / ``StableFor`` /
  ``ChangedRecently``）：电平触发，看当前状态与历史序列，**可以组合**。

组合条件只要含变化型子条件，``is_edge`` 即向上传播为 ``True``，
注册表默认按 ``EDGE`` 策略触发。

条件求值是**纯函数**：给定上下文返回 ``True`` / ``False``，不产生副作用。
「是否触发」由注册表的触发策略（``TriggerPolicy``）决定，不在条件里。
"""
from __future__ import annotations

import time
from enum import Enum
from collections.abc import Callable, Iterable
from typing import Any

from pymud.extras.observable import MISSING, VarChangedEvent, VarSample


class TriggerPolicy(Enum):
    """命中后的触发策略。"""

    #: 每次求值为真就触发（变化型条件的默认）
    EDGE = "edge"
    #: 由假变真才触发（状态型 / 历史型条件的默认，用于去抖）
    RISING = "rising"
    #: 由真变假才触发
    FALLING = "falling"
    #: 每次求值都触发（不管真假）
    ANY = "any"


class EvalContext:
    """条件求值上下文。

    提供当前状态与历史序列，以及「刚刚发生了什么」的事实。
    """

    def __init__(
        self,
        store: Any,
        event: VarChangedEvent | None = None,
        *,
        now: float | None = None,
    ) -> None:
        """
        :param store: 变量容器（``ObservableDict``）
        :param event: 引发本次求值的变化事件；``None`` 表示无事件上下文
        :param now: 单调时刻；缺省取当前 ``time.monotonic()``
        """
        self._store = store
        self._event = event
        self._now = time.monotonic() if now is None else now

    @property
    def store(self) -> Any:
        """求值所针对的变量容器。"""
        return self._store

    @property
    def event(self) -> VarChangedEvent | None:
        """引发本次求值的变化事件。"""
        return self._event

    @property
    def changed_key(self) -> str | None:
        """本次变化的变量名；无事件时为 ``None``。"""
        return self._event.key if self._event is not None else None

    @property
    def direction(self) -> str:
        """本次变化的方向（``"up"`` / ``"down"`` / ``"none"``）。"""
        return self._event.direction if self._event is not None else "none"

    @property
    def delta(self) -> float | int | None:
        """本次变化的变化量。"""
        return self._event.delta if self._event is not None else None

    @property
    def now(self) -> float:
        """求值时刻（单调钟）。"""
        return self._now

    def get(self, key: str) -> Any:
        """变量当前值；不存在时为 :data:`MISSING`。"""
        return self._store.get(key, MISSING)

    def exists(self, key: str) -> bool:
        """变量是否存在。"""
        return self.get(key) is not MISSING

    def history(self, key: str) -> tuple[VarSample, ...]:
        """变量的历史样本（旧 → 新）。"""
        return self._store.history(key)

    def previous(self, key: str) -> Any:
        """变量的上一个值；没有历史时为 :data:`MISSING`。"""
        return self._store.previous(key)


class Condition:
    """条件基类。

    子类需实现 :meth:`evaluate`，并声明依赖的变量名（``keys``）。
    """

    #: 依赖的变量名（用于索引与按需保留历史）
    keys: frozenset[str] = frozenset()

    #: 是否为「变化型」条件（边沿触发；组合时按 AllOf/AnyOf/Not 规则受限）
    is_edge: bool = False

    #: 是否为 wildcard（未声明依赖 → 任意变量变化都求值）
    is_wildcard: bool = False

    def evaluate(self, ctx: EvalContext) -> bool:
        """在给定上下文下求值。"""
        raise NotImplementedError

    def __repr__(self) -> str:
        return f"<{type(self).__name__} keys={sorted(self.keys)}>"


## -------------------------------------------------------------------
## 变化型（边沿触发，组合规则见 _Composite）
## -------------------------------------------------------------------
class Changed(Condition):
    """该变量发生了写入（``set``）。"""

    is_edge = True

    def __init__(self, key: str) -> None:
        self.keys = frozenset({key})
        self.key = key

    def evaluate(self, ctx: EvalContext) -> bool:
        event = ctx.event
        return event is not None and event.key == self.key and event.change == "set"


class Increased(Condition):
    """该变量变大了（数值型，且增量不小于 ``min_delta``）。"""

    is_edge = True

    def __init__(self, key: str, *, min_delta: float | int = 0) -> None:
        self.keys = frozenset({key})
        self.key = key
        self.min_delta = min_delta

    def evaluate(self, ctx: EvalContext) -> bool:
        event = ctx.event
        if event is None or event.key != self.key or event.change != "set":
            return False

        if event.direction != "up" or event.delta is None:
            return False

        return event.delta >= self.min_delta


class Decreased(Condition):
    """该变量变小了（数值型，且减量不小于 ``min_delta``）。"""

    is_edge = True

    def __init__(self, key: str, *, min_delta: float | int = 0) -> None:
        self.keys = frozenset({key})
        self.key = key
        self.min_delta = min_delta

    def evaluate(self, ctx: EvalContext) -> bool:
        event = ctx.event
        if event is None or event.key != self.key or event.change != "set":
            return False

        if event.direction != "down" or event.delta is None:
            return False

        return -event.delta >= self.min_delta


class Deleted(Condition):
    """该变量被删除。"""

    is_edge = True

    def __init__(self, key: str) -> None:
        self.keys = frozenset({key})
        self.key = key

    def evaluate(self, ctx: EvalContext) -> bool:
        event = ctx.event
        return event is not None and event.key == self.key and event.change == "delete"


class Created(Condition):
    """该变量**从不存在变为存在**（新增 key）。

    判定：本次变化是写入，且旧值为 :data:`MISSING`——覆盖三种情形：

    - 该 key 从未被赋值过（首次出现）
    - ``setdefault`` 新建
    - **删除后重建**（之前不存在 → 现在存在）

    已有值被改写不算（那是 :class:`Changed` / :class:`SetTo` 的地盘）。

    注：不区分「从未存在过」与「删除后重建」——要区分需要记录「该 key 曾经
    存在过」，而历史既按需保留、注册时又不补基准样本，无法可靠回答。
    """

    is_edge = True

    def __init__(self, key: str) -> None:
        self.keys = frozenset({key})
        self.key = key

    def evaluate(self, ctx: EvalContext) -> bool:
        event = ctx.event
        if event is None or event.key != self.key or event.change != "set":
            return False

        return event.old_value is MISSING


class SetTo(Condition):
    """该变量被写成了指定的值。"""

    is_edge = True

    def __init__(self, key: str, value: Any) -> None:
        self.keys = frozenset({key})
        self.key = key
        self.value = value

    def evaluate(self, ctx: EvalContext) -> bool:
        event = ctx.event
        if event is None or event.key != self.key or event.change != "set":
            return False

        return _safe_equal(event.new_value, self.value)


## -------------------------------------------------------------------
## 状态型（电平触发，可组合）
## -------------------------------------------------------------------
class Equals(Condition):
    """变量当前值等于指定值（变量不存在时为 ``False``）。"""

    def __init__(self, key: str, value: Any) -> None:
        self.keys = frozenset({key})
        self.key = key
        self.value = value

    def evaluate(self, ctx: EvalContext) -> bool:
        current = ctx.get(self.key)
        if current is MISSING:
            return False

        return _safe_equal(current, self.value)


class Below(Condition):
    """变量当前值小于阈值（数值型）。"""

    def __init__(self, key: str, threshold: float | int) -> None:
        self.keys = frozenset({key})
        self.key = key
        self.threshold = threshold

    def evaluate(self, ctx: EvalContext) -> bool:
        current = ctx.get(self.key)
        if not _is_number(current):
            return False

        return current < self.threshold


class Above(Condition):
    """变量当前值大于阈值（数值型）。"""

    def __init__(self, key: str, threshold: float | int) -> None:
        self.keys = frozenset({key})
        self.key = key
        self.threshold = threshold

    def evaluate(self, ctx: EvalContext) -> bool:
        current = ctx.get(self.key)
        if not _is_number(current):
            return False

        return current > self.threshold


class Between(Condition):
    """变量当前值落在闭区间 ``[low, high]`` 内（数值型）。"""

    def __init__(self, key: str, low: float | int, high: float | int) -> None:
        self.keys = frozenset({key})
        self.key = key
        self.low = low
        self.high = high

    def evaluate(self, ctx: EvalContext) -> bool:
        current = ctx.get(self.key)
        if not _is_number(current):
            return False

        return self.low <= current <= self.high


class Truthy(Condition):
    """变量当前值为真（变量不存在时为 ``False``）。"""

    def __init__(self, key: str) -> None:
        self.keys = frozenset({key})
        self.key = key

    def evaluate(self, ctx: EvalContext) -> bool:
        current = ctx.get(self.key)
        if current is MISSING:
            return False

        try:
            return bool(current) is True
        except Exception:
            return False


## -------------------------------------------------------------------
## 历史型（电平触发，可组合）
## -------------------------------------------------------------------
class ConsecutiveRise(Condition):
    """变量连续 ``times`` 次变大（每次增量不小于 ``min_delta``）。"""

    def __init__(self, key: str, *, times: int = 2, min_delta: float | int = 0) -> None:
        self.keys = frozenset({key})
        self.key = key
        self.times = times
        self.min_delta = min_delta

    def evaluate(self, ctx: EvalContext) -> bool:
        return _consecutive(ctx.history(self.key), self.times, self.min_delta, up=True)


class ConsecutiveFall(Condition):
    """变量连续 ``times`` 次变小（每次减量不小于 ``min_delta``）。"""

    def __init__(self, key: str, *, times: int = 2, min_delta: float | int = 0) -> None:
        self.keys = frozenset({key})
        self.key = key
        self.times = times
        self.min_delta = min_delta

    def evaluate(self, ctx: EvalContext) -> bool:
        return _consecutive(ctx.history(self.key), self.times, self.min_delta, up=False)


class StableFor(Condition):
    """变量最后一次变化距今至少 ``seconds`` 秒（即值已稳定）。"""

    def __init__(self, key: str, *, seconds: float) -> None:
        self.keys = frozenset({key})
        self.key = key
        self.seconds = seconds

    def evaluate(self, ctx: EvalContext) -> bool:
        samples = ctx.history(self.key)
        if not samples:
            # 没有历史样本（该变量在被 watch 之前就存在）→ 无法判断稳定性
            return False

        return (ctx.now - samples[-1].at) >= self.seconds


class ChangedRecently(Condition):
    """变量最近 ``seconds`` 秒内变过。"""

    def __init__(self, key: str, *, seconds: float) -> None:
        self.keys = frozenset({key})
        self.key = key
        self.seconds = seconds

    def evaluate(self, ctx: EvalContext) -> bool:
        samples = ctx.history(self.key)
        if not samples:
            return False

        return (ctx.now - samples[-1].at) <= self.seconds


## -------------------------------------------------------------------
## 自定义条件（扩展点）
## -------------------------------------------------------------------
class Predicate(Condition):
    """自定义条件（**值直传**）：函数收到各变量的当前值。

    变量之间的**关系判定**（``a < b / 2``、``a + b > 100``）就用它表达——
    本质就是「取几个变量的当前值 → 返回 True/False」，与自定义条件同一个形状，
    因此不单独造关系条件族。

    .. code:: Python

        # 变量 a 小于变量 b 的一半
        @watcher(Predicate(("a", "b"), lambda a, b: a < b / 2))

    语义：

    - 判定函数按 ``keys`` 声明的**顺序**收位置参数
    - **任一依赖变量不存在 → 不成立（``False``），且不调用函数**
      （与内置状态型一致；需要自己处理「不存在」请用 :class:`Custom`）
    - 返回值统一 ``bool()`` 归一化
    - 函数抛异常向上传播，由注册表隔离（记日志、不更新 latch）
    - 默认是**状态型**（可组合）；``is_edge=True`` 声明为变化型
      （``AllOf`` 至多一个、``AnyOf`` 任意多个；不可放进 ``Not``）

    :param keys: 依赖的变量名：单个字符串或可迭代的字符串序列
    :param func: 判定函数，签名与 ``keys`` 一一对应，返回 True/False
    :param is_edge: 是否为变化型（边沿）条件
    """

    def __init__(
        self,
        keys: str | Iterable[str],
        func: Callable[..., Any],
        *,
        is_edge: bool = False,
    ) -> None:
        if not callable(func):
            raise TypeError("Predicate 的 func 必须是可调用对象")

        ordered = (keys,) if isinstance(keys, str) else tuple(keys)

        for key in ordered:
            if not isinstance(key, str):
                raise TypeError(f"变量名必须是字符串，收到 {type(key).__name__}")

        self._key_order = ordered
        self.keys = frozenset(ordered)
        self.func = func
        self.is_edge = is_edge

    def evaluate(self, ctx: EvalContext) -> bool:
        values: list[Any] = []

        for key in self._key_order:
            value = ctx.get(key)
            if value is MISSING:
                return False
            values.append(value)

        return bool(self.func(*values))


class Custom(Condition):
    """自定义条件（**上下文直传**）：函数收到 :class:`EvalContext`。

    适合需要读历史序列、或需要区分「变量不存在」与「值为 None」的判定。

    .. code:: Python

        @watcher(Custom(["hp"], lambda ctx: len(ctx.history("hp")) >= 2
                                            and ctx.get("hp") < 100))

    **必须显式声明 ``keys``**：注册表靠它建索引（只在依赖的 key 变化时求值）并
    按需保留历史——运行时探测或闭包推断都不可靠（会漏判首次变化）。函数里读
    未声明的变量不会触发求值。

    :param keys: 依赖的变量名：单个字符串或可迭代的字符串序列
    :param func: 判定函数，接收 ``EvalContext``，返回 True/False
    :param is_edge: 是否为变化型（边沿）条件（组合规则同 Predicate）
    """

    def __init__(
        self,
        keys: str | Iterable[str],
        func: Callable[[EvalContext], Any],
        *,
        is_edge: bool = False,
    ) -> None:
        if not callable(func):
            raise TypeError("Custom 的 func 必须是可调用对象")

        collected = (keys,) if isinstance(keys, str) else tuple(keys)

        for key in collected:
            if not isinstance(key, str):
                raise TypeError(f"变量名必须是字符串，收到 {type(key).__name__}")

        self.keys = frozenset(collected)
        self.func = func
        self.is_edge = is_edge

    def evaluate(self, ctx: EvalContext) -> bool:
        return bool(self.func(ctx))


class StorePredicate(Condition):
    """自定义条件（**整个变量容器直传**）：函数收到 store 本身。

    .. code:: Python

        @watcher(StorePredicate(lambda v: v.hp < v.mp / 2 and len(v) > 3))

    ``keys`` **可选**：

    - 声明了 → 走注册表的 key 索引（只在依赖的 key 变化时求值）
    - 不声明 → **wildcard**：任意变量变化都求值

    ⚠ wildcard 让索引失效（写入是热路径，每次变量写入都会求值）——尽量声明
    ``keys``，wildcard 留给低频判定。

    ⚠ wildcard **不保留任何历史**（没有声明依赖 → 无从按需保留）；需要历史请
    显式声明 ``keys`` 或 ``store.watch(key)``。

    默认策略 ``RISING``（与状态型一致：latch 记忆上次结果，重复求值不重复触发）。

    :param func: 判定函数，接收变量容器，返回 True/False
    :param keys: 依赖的变量名；``None`` 或空序列表示 wildcard
    """

    def __init__(
        self,
        func: Callable[[Any], Any],
        *,
        keys: str | Iterable[str] | None = None,
    ) -> None:
        if not callable(func):
            raise TypeError("StorePredicate 的 func 必须是可调用对象")

        ordered: tuple[str, ...] = ()

        if keys is not None:
            ordered = (keys,) if isinstance(keys, str) else tuple(keys)

        for key in ordered:
            if not isinstance(key, str):
                raise TypeError(f"变量名必须是字符串，收到 {type(key).__name__}")

        self.func = func
        self.keys = frozenset(ordered)
        #: 未声明依赖 → wildcard（任意变量变化都求值）
        self.is_wildcard = not ordered

    def evaluate(self, ctx: EvalContext) -> bool:
        return bool(self.func(ctx.store))


## -------------------------------------------------------------------
## 组合型（任意状态型 / 历史型可组合；变化型按组合类型受限）
## -------------------------------------------------------------------
class _Composite(Condition):
    """组合条件基类。

    组合规则（2026-12-25 用户裁定）：

    - ``AnyOf``：允许任意多个变化型子条件（单次事件谓词的或，语义明确）；
    - ``AllOf``：直接子条件中最多一个含变化型（嵌套的 ``AnyOf`` 视为
      一个边沿事件谓词），其余须为状态型 / 历史型；
    - ``Not``：不允许任何含变化型的子条件（否定瞬时边沿事实没有稳定语义）。

    只要组合包含变化型子条件，``is_edge`` 就向上传播为 ``True``，
    注册表据此选择默认 ``EDGE`` 策略（否则 ``RISING`` 的 latch 会吞掉
    状态未变化时的第二次边沿触发）。
    """

    def __init__(self, *conditions: Condition) -> None:
        self.conditions = tuple(conditions)
        self.keys = (
            frozenset().union(*(c.keys for c in self.conditions))
            if self.conditions
            else frozenset()
        )
        # 含任何变化型子条件即按边沿型选择默认策略
        self.is_edge = any(bool(getattr(c, "is_edge", False)) for c in self.conditions)


class AllOf(_Composite):
    """全部子条件成立。

    直接子条件中最多一个含变化型；多个独立边沿事件谓词无法在同一瞬间
    同时成立，继续在构造期拒绝。
    """

    def __init__(self, *conditions: Condition) -> None:
        edge_children = [
            c for c in conditions if bool(getattr(c, "is_edge", False))
        ]
        if len(edge_children) > 1:
            raise TypeError(
                "AllOf 最多只能包含一个变化型子条件："
                f"收到 {', '.join(type(c).__name__ for c in edge_children)}；"
                "一次写入只有一个变化事件，多个变化型条件无法同时成立"
            )
        super().__init__(*conditions)

    def evaluate(self, ctx: EvalContext) -> bool:
        return all(condition.evaluate(ctx) for condition in self.conditions)


class AnyOf(_Composite):
    """任一子条件成立；允许任意多个变化型子条件。"""

    def evaluate(self, ctx: EvalContext) -> bool:
        return any(condition.evaluate(ctx) for condition in self.conditions)


class Not(_Composite):
    """子条件取反；不允许包含变化型子条件。"""

    def __init__(self, condition: Condition) -> None:
        if bool(getattr(condition, "is_edge", False)):
            raise TypeError(
                "Not 不支持变化型条件："
                f"{type(condition).__name__} 依赖单次变化事实，"
                "否定后没有稳定的成立时机"
            )
        super().__init__(condition)
        self.condition = condition

    def evaluate(self, ctx: EvalContext) -> bool:
        return not self.condition.evaluate(ctx)


## -------------------------------------------------------------------
## 工具
## -------------------------------------------------------------------
def _is_number(value: Any) -> bool:
    """是否为可参与数值比较的值（``bool`` 不算数值）。"""
    if isinstance(value, bool):
        return False

    return isinstance(value, (int, float))


def _safe_equal(left: Any, right: Any) -> bool:
    """相等比较；比较抛异常时按「不相等」处理。"""
    try:
        return bool(left == right)
    except Exception:
        return False


def _consecutive(
    samples: tuple[VarSample, ...],
    times: int,
    min_delta: float | int,
    *,
    up: bool,
) -> bool:
    """检查最近 ``times`` 次变化是否同向且幅度达标。"""
    if times < 1:
        return False

    if len(samples) < times + 1:
        return False

    window = samples[-(times + 1) :]

    for previous, current in zip(window, window[1:]):
        before = previous.value
        after = current.value

        if not _is_number(before) or not _is_number(after):
            return False

        delta = after - before

        if up:
            if delta <= 0 or delta < min_delta:
                return False
        else:
            if delta >= 0 or -delta < min_delta:
                return False

    return True


__all__ = [
    "Created",
    "Custom",
    "Predicate",
    "StorePredicate",
    "AllOf",
    "Above",
    "Below",
    "Between",
    "Changed",
    "ChangedRecently",
    "Condition",
    "ConsecutiveFall",
    "ConsecutiveRise",
    "Decreased",
    "Deleted",
    "Equals",
    "EvalContext",
    "Increased",
    "Not",
    "SetTo",
    "StableFor",
    "Truthy",
    "TriggerPolicy",
]
