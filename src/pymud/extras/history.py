"""变量值历史：定容环形缓冲（复用 RingBuffer）+ 单调时刻。

设计要点
--------
- 复用既有 ``RingBuffer``（定容 FIFO，满了覆盖最旧）→ 天然是「最近 N 次」
- 样本存**单调时刻**（``time.monotonic``）→ 判定「持续 T 秒」不受系统校时影响；
  需要挂钟时间时用 ``time.time() - (time.monotonic() - sample.at)`` 换算
- 历史**按需保留**：只有被条件声明依赖的 key 才记，内存与变量总数解耦
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from pymud.extras.ringbuffer import RingBuffer


@dataclass(frozen=True, slots=True)
class VarSample:
    """一次取值的历史样本。

    :param at: 单调时刻（``time.monotonic()``）
    :param value: 该时刻的变量值
    """

    at: float
    value: Any


class ValueHistory:
    """单个变量的近期状态序列（定容 FIFO）。

    容量满后覆盖最旧样本，因此 ``samples()`` 永远是「最近 N 次」的真实变化。
    """

    def __init__(self, capacity: int = 32) -> None:
        """
        :param capacity: 保留的样本数；默认 32
        """
        self._buffer: RingBuffer[VarSample] = RingBuffer[VarSample](capacity)

    @property
    def capacity(self) -> int:
        """保留的样本数上限。"""
        return self._buffer.capacity

    def append(self, value: Any, at: float | None = None) -> VarSample:
        """追加一个样本。

        :param value: 变量值
        :param at: 单调时刻；缺省取当前 ``time.monotonic()``
        :return: 追加的样本
        """
        sample = VarSample(at=time.monotonic() if at is None else at, value=value)
        self._buffer.append(sample)
        return sample

    def samples(self) -> tuple[VarSample, ...]:
        """全部样本（旧 → 新）。"""
        return tuple(self._buffer)

    def last(self) -> VarSample | None:
        """最新样本；没有样本时返回 ``None``。"""
        if self._buffer.is_empty:
            return None
        return self._buffer[-1]

    def previous(self) -> VarSample | None:
        """倒数第二个样本；不足两个时返回 ``None``。"""
        if len(self._buffer) < 2:
            return None
        return self._buffer[-2]

    def delta(self) -> float | int | None:
        """最近一次变化量；非数值或样本不足时返回 ``None``。"""
        last = self.last()
        previous = self.previous()

        if last is None or previous is None:
            return None

        if isinstance(last.value, bool) or isinstance(previous.value, bool):
            return None

        if not isinstance(last.value, (int, float)) or not isinstance(
            previous.value, (int, float)
        ):
            return None

        return last.value - previous.value

    def clear(self) -> None:
        """清空样本。"""
        self._buffer.clear()

    def __len__(self) -> int:
        return len(self._buffer)


__all__ = ["ValueHistory", "VarSample"]
