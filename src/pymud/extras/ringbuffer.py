from __future__ import annotations

import sys

if sys.version_info >= (3, 13):
    from typing import TypeVar
else:
    from typing_extensions import TypeVar

from collections.abc import Iterable, Iterator
from typing import Generic, Any, overload


T = TypeVar("T", default = Any)


class RingBuffer(Generic[T]):
    """A fixed-capacity FIFO ring buffer.

    Index semantics:
        0   -> oldest element
        1   -> second oldest element
        -1  -> newest element
        -2  -> second newest element

    When the buffer is full, appending a new element overwrites
    the oldest element.
    """

    __slots__ = ("_capacity", "_buffer", "_start", "_size")

    def __init__(self, capacity: int, values: Iterable[T] | None = None):
        if capacity <= 0:
            raise ValueError("capacity must be greater than 0")

        self._capacity = capacity
        self._buffer: list[T | None] = [None] * capacity
        self._start = 0
        self._size = 0

        if values is not None:
            for value in values:
                self.append(value)

    @property
    def capacity(self) -> int:
        """Maximum number of elements."""
        return self._capacity

    @property
    def size(self) -> int:
        """Current number of elements."""
        return self._size

    @property
    def is_full(self) -> bool:
        return self._size == self._capacity

    @property
    def is_empty(self) -> bool:
        return self._size == 0

    def append(self, value: T) -> None:
        """Append a value to the buffer.

        If the buffer is full, the oldest value is overwritten.
        """
        if self._size < self._capacity:
            index = (self._start + self._size) % self._capacity
            self._buffer[index] = value
            self._size += 1
        else:
            # Buffer full: overwrite the oldest element.
            self._buffer[self._start] = value
            self._start = (self._start + 1) % self._capacity

    push = append

    def extend(self, values: Iterable[T]) -> None:
        """Append multiple values."""
        for value in values:
            self.append(value)

    def clear(self) -> None:
        """Remove all elements from the buffer."""
        self._buffer = [None] * self._capacity
        self._start = 0
        self._size = 0

    def _normalize_index(self, index: int) -> int:
        """Convert a Python-style index into a non-negative logical index."""
        if self._size == 0:
            raise IndexError("RingBuffer is empty.")

        if index < 0:
            index += self._size

        if index < 0 or index >= self._size:
            raise IndexError("RingBuffer index out of range.")

        return index

    def _physical_index(self, logical_index: int) -> int:
        """convert logical index to the underlying physical index."""
        return (self._start + logical_index) % self._capacity

    @overload
    def __getitem__(self, index: int) -> T: ...

    @overload
    def __getitem__(self, index: slice) -> list[T]: ...

    def __getitem__(self, index: int | slice) -> T | list[T]:
        if isinstance(index, slice):
            return list(self)[index]

        if not isinstance(index, int):
            raise TypeError(
                f"RingBuffer indices must be integers or slices, "
                f"not {type(index).__name__}"
            )

        logical_index = self._normalize_index(index)
        physical_index = self._physical_index(logical_index)

        value = self._buffer[physical_index]

        # `None` is a valid T, so this assertion is intentionally 
        # based on the logical size rather than the value itself.
        return value  # type: ignore[return-value]

    def __len__(self) -> int:
        return self._size

    def __iter__(self) -> Iterator[T]:
        """Iterate from the oldest element to the newest element."""
        for index in range(self.size):
            physical_index = self._physical_index(index)
            value = self._buffer[physical_index]

            yield value    #type: ignore[misc]

    def __reversed__(self) -> Iterator[T]:
        """Iterate from the newest element to the oldest element."""
        for index in range(self.size -1, -1, -1):
            physical_index = self._physical_index(index)
            value = self._buffer[physical_index]

            yield value    # type: ignore[misc]

    def __contains__(self, value: object) -> bool:
        return any(item == value for item in self)

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}"
            f"(capacity={self._capacity}, "
            f"values={list(self)!r})"
        )


class StringRingBuffer(RingBuffer[str]):
    def append_to_last(self, value: str) -> None:
        if self.is_empty:
            raise IndexError("RingBuffer is empty")

        physical_index = self._physical_index(self._size - 1)
        current = self._buffer[physical_index]

        assert current is not None
        self._buffer[physical_index] = current + value

    def append_line(self, value: str) -> None:
        """Append a string as a new line or continue the newest line.

        If the newest element ends with a newline, append a new element.
        Otherwise, append the value to the newest element.
        """
        if self.is_empty:
            self.append(value)
            return

        last = self[-1]

        if last.endswith("\n"):
            if value == "\n":
                return
            
            self.append(value)
        else:
            physical_index = self._physical_index(self._size - 1)
            self._buffer[physical_index] = last + value

__all__ = ["RingBuffer"]