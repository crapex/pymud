from __future__ import annotations
import asyncio
from wcwidth import wcswidth
from typing import TYPE_CHECKING, Optional, Tuple

from dataclasses import dataclass
from pymud.constants import PLAIN_TEXT_REGX

@dataclass
class SessionSelectionState:
    start_row: int = -1
    end_row: int = -1
    start_col: int = -1
    end_col: int = -1

    def is_valid(self):
        return (
            (self.start_row >= 0)
            and (self.start_col >= 0)
            and (self.end_row >= 0)
            and (self.end_col >= 0)
            and abs(self.start_row - self.end_row) + abs(self.start_col - self.end_col)
            > 0
        )

    @property
    def rows(self):
        if self.is_valid():
            return abs(self.end_row - self.start_row) + 1
        else:
            return 0

    @property
    def actual_start_row(self):
        if self.is_valid():
            if self.start_row <= self.end_row:
                return self.start_row
            else:
                return self.end_row

        return -1

    @property
    def actual_start_col(self):
        if self.is_valid():
            if self.start_row <= self.end_row:
                return self.start_col
            else:
                return self.end_col

        return -1

    @property
    def actual_end_row(self):
        if self.is_valid():
            if self.start_row <= self.end_row:
                return self.end_row
            else:
                return self.start_row

        return -1

    @property
    def actual_end_col(self):
        if self.is_valid():
            if self.start_row <= self.end_row:
                return self.end_col
            else:
                return self.start_col

        return -1


class BufferBase:
    def __init__(self, name, newline="\n", max_buffered_lines=10000) -> None:
        self.name = name
        self.newline = newline
        self.max_buffered_lines = max_buffered_lines
        self._start_lineno = -1
        self.selection = SessionSelectionState(-1, -1, -1, -1)

        # self.mouse_point = Point(-1, -1)

    def clear(self):
        pass

    @property
    def start_lineno(self):
        return self._start_lineno

    @start_lineno.setter
    def start_lineno(self, value: int):
        self._start_lineno = value

    @property
    def lineCount(self) -> int:
        return 0

    def getLine(self, lineno: int) -> str:
        return ""

    # 获取指定某行到某行的内容。当start未设置时，从首行开始。当end未设置时，到最后一行结束。
    # 注意判断首位顺序逻辑，以及给定参数是否越界
    def selection_range_at_line(self, lineno: int) -> Optional[Tuple[int, int]]:
        if self.selection.is_valid():
            if self.selection.rows > 1:
                if lineno == self.selection.actual_start_row:
                    return (self.selection.actual_start_col, len(self.getLine(lineno)))
                elif lineno == self.selection.actual_end_row:
                    return (0, self.selection.actual_end_col)
                elif (
                    lineno > self.selection.actual_start_row
                    and lineno < self.selection.actual_end_row
                ):
                    return (0, len(self.getLine(lineno)))

            elif self.selection.rows == 1:
                if lineno == self.selection.start_row:
                    return (self.selection.start_col, self.selection.end_col)

        return None

    def exit_selection(self):
        self.selection = SessionSelectionState(-1, -1, -1, -1)

    def nosplit(self):
        self.start_lineno = -1
        # get_app().invalidate()


class SessionBuffer(BufferBase):
    BUF_A = 0
    BUF_B = 1
    BUF_C = 2

    def __init__(
        self,
        name,
        newline="\n",
        max_buffered_lines=2000,
    ) -> None:
        super().__init__(name, newline, max_buffered_lines)
        self.BUFFER_SIZE = max_buffered_lines
        self._buf = [""] * self.BUFFER_SIZE
        self.CACHE_BUFFER_SIZE = max_buffered_lines // 2
        if self.CACHE_BUFFER_SIZE < 500:
            self.CACHE_BUFFER_SIZE = 500
        elif self.CACHE_BUFFER_SIZE > 1000:
            self.CACHE_BUFFER_SIZE = 1000
        self._bufC = [""] * self.CACHE_BUFFER_SIZE

        self.clear()

    def clear(self):
        self._c_count = 0
        self._count = 0
        self._startIndex = 0
        self._cursorIndex = 0
        self._endInCache = False
        self._endIndex = 0

        self._hold = False
        self._isnewline = True

        if len(self._bufC) > self.CACHE_BUFFER_SIZE:
            del self._bufC[self.CACHE_BUFFER_SIZE :]

    @BufferBase.start_lineno.setter
    def start_lineno(self, value: int):
        self._start_lineno = value
        if (value < 0) and self._hold:
            self.hold = False
        elif (value >= 0) and not self._hold:
            self.hold = True

    @property
    def hold(self) -> bool:
        return self._hold or (self._start_lineno >= 0)

    @hold.setter
    def hold(self, value: bool):
        if self._hold != value:
            if not value and self._c_count > 0:
                if self._c_count < self.BUFFER_SIZE:
                    copystart = 0
                    copyend = self._c_count
                else:
                    copystart = self._c_count - self.BUFFER_SIZE
                    copyend = self._c_count
                savedNewline = self._isnewline
                self._isnewline = True
                self._endInCache = False
                self._endIndex = self._startIndex
                self._cursorIndex = self._startIndex
                self._count = self.BUFFER_SIZE
                for lineno in range(copystart, copyend):
                    self._appendLineNormal(self._bufC[lineno], True)
                self._isnewline = savedNewline
                self._c_count = 0
                if len(self._bufC) > self.CACHE_BUFFER_SIZE:
                    del self._bufC[self.CACHE_BUFFER_SIZE :]

            self._hold = value

    def _appendLineNormal(self, line: str, newline: bool = True):
        if not self._isnewline:
            if self._endInCache:
                self._bufC[self._endIndex] += line
            else:
                self._buf[self._endIndex] += line
        else:
            self._buf[self._cursorIndex] = line
            self._endInCache = False
            self._endIndex = self._cursorIndex
            self._cursorIndex = (self._cursorIndex + 1) % self.BUFFER_SIZE
            if self._count == self.BUFFER_SIZE:
                self._startIndex = (self._startIndex + 1) % self.BUFFER_SIZE
            elif self._count < self.BUFFER_SIZE:
                self._count += 1
            else:
                raise Exception("count out of range.")
        self._isnewline = newline

    def _appendLineHold(self, line: str, newline: bool = True):
        if not self._isnewline:
            if self._endInCache:
                self._bufC[self._endIndex] += line
            else:
                self._buf[self._endIndex] += line
        else:
            if self._count < self.BUFFER_SIZE:
                self._appendLineNormal(line, newline)
            elif self._count >= self.BUFFER_SIZE:
                if self._c_count < self.CACHE_BUFFER_SIZE:
                    self._bufC[self._c_count] = line
                else:
                    self._bufC.append(line)
                self._c_count += 1
                self._count += 1
                self._endInCache = True
                self._endIndex = self._c_count - 1
        self._isnewline = newline

    def _appendLine(self, line: str, newline: bool = True):
        if self._hold:
            self._appendLineHold(line, newline)
        else:
            self._appendLineNormal(line, newline)

    def append(self, line: str):
        newline_after_append = False
        if line.endswith(self.newline):
            line = line.rstrip(self.newline)
            newline_after_append = True

        if self.newline not in line:
            self._appendLine(line, newline_after_append)

        else:
            lines = line.split(self.newline)
            for line in lines[:-1]:
                self._appendLine(line, True)

            self._appendLine(lines[-1], newline_after_append)
        
        # 屏幕刷新交给Session控制，Buffer不处理这些
        #get_app().invalidate()

    @property
    def lineCount(self) -> int:
        return self._count

    def getLine(self, lineno: int) -> str:
        if self._count == 0:
            return ""

        if lineno < 0 or lineno >= self._count:
            lineno = lineno % self._count

        if lineno < self.BUFFER_SIZE:
            idx = (self._startIndex + lineno) % self.BUFFER_SIZE
            line = self._buf[idx]
        else:
            line = self._bufC[lineno - self.BUFFER_SIZE]

        return line

    def forceNewline(self):
        self._isnewline = True


class DotDict(dict):
    """
    可以通过点.访问内部key-value对的字典。此类型继承自dict。

    - 由于继承关系，此类型可以使用所有dict可以使用的方法
    - 额外增加的点.访问方法使用示例如下

    示例:
        .. code:: Python

            mydict = DotDict()

            # 以下写内容访问等价
            mydict["key1"] = "value1"
            mydict.key1 = "value1"

            # 以下读访问等价
            val = mydict["key1"]
            val = mydict.key1
    """

    def __getattr__(self, __key):
        if (__key not in self.__dict__) and (not __key.startswith("__")):
            return self.__getitem__(__key)

    def __setattr__(self, __name: str, __value):
        if __name in self.__dict__:
            object.__setattr__(self, __name, __value)
        else:
            self.__setitem__(__name, __value)

    def __getstate__(self):
        return self

    def __setstate__(self, state):
        self.update(state)


# 构建一个DStr类型，替代str类型进行显示对齐操作。该类型在str的基础上，len方法返回其显示宽度，ljust/rjust/center均以显示宽度返回对齐的字符串。


class DStr(str):
    """增强的字符串类型，使用显示宽度进行对齐操作"""

    def __len__(self):
        """返回字符串的显示宽度，而不是字符数量
        #return wcswidth(self.__str__())
        注意: 字符串中若含有 ANSI 颜色等控制字符，wcswidth 会返回 -1，
        导致 len() 抛出 ValueError。此处先剥离 ANSI 转义序列再计算宽度，
        并对仍返回 -1 的情况兜底为 0。
        """
        clean = PLAIN_TEXT_REGX.sub("", self.__str__())
        w = wcswidth(clean)
        return w if w >= 0 else 0


    def ljust(self, width, fillchar=" "):
        """左对齐字符串，使用显示宽度进行计算"""
        display_len = len(self)  # 使用重写的len方法获取显示宽度
        if display_len >= width:
            return self
        return self + fillchar * (width - display_len)

    def rjust(self, width, fillchar=" "):
        """右对齐字符串，使用显示宽度进行计算"""
        display_len = len(self)  # 使用重写的len方法获取显示宽度
        if display_len >= width:
            return self
        return fillchar * (width - display_len) + self

    def center(self, width, fillchar=" "):
        """居中对齐字符串，使用显示宽度进行计算"""
        display_len = len(self)  # 使用重写的len方法获取显示宽度
        if display_len >= width:
            return self
        spaces = width - display_len
        left = spaces // 2
        right = spaces - left
        return fillchar * left + self + fillchar * right


# 创建一个awaitable对象，既支持像asyncio.Event那样可以set/clear重复使用，也支持像asyncio.Future那样可以带返回值。
class ValuedEvent:
    """
    一个可等待对象，结合了asyncio.Event和asyncio.Future的特性。
    支持set/clear重复使用，也可以设置返回值。
    """

    def __init__(self, loop=None):
        self._loop = loop or asyncio.get_event_loop()
        self._future = asyncio.Future(loop=self._loop)
        self._value = None
        self._set = False

    def __await__(self):
        return self._future.__await__()

    def set(self, value=None):
        """设置事件为已触发状态，并可选地设置返回值。"""
        self._value = value
        self._set = True
        if not self._future.done():
            self._future.set_result(value)

    def clear(self):
        """重置事件为未触发状态，以便再次使用。"""
        if self._future.done():
            self._future = asyncio.Future(loop=self._loop)
        self._set = False
        self._value = None

    def is_set(self):
        """检查事件是否已被触发。"""
        return self._set

    def result(self):
        """获取设置的结果值。如果尚未设置，则抛出异常。"""
        return self._future.result()

    def exception(self):
        """获取异常（如果有）。"""
        return self._future.exception()

    def set_exception(self, exc):
        """设置异常。"""
        if not self._future.done():
            self._future.set_exception(exc)
        self._set = True

    def cancel(self):
        """取消等待。"""
        return self._future.cancel()

    def cancelled(self):
        """检查是否已取消。"""
        return self._future.cancelled()

    async def wait(self):
        """
        等待事件被设置，类似于asyncio.Event.wait方法。
        如果事件已设置，立即返回结果值；否则等待直到事件被设置。

        返回值：
            设置的结果值，如果事件已被取消则抛出CancelledError。
        """
        if self.is_set() and not self._future.done():
            # 如果事件已设置但future尚未完成，手动完成它
            self._future.set_result(self._value)
        return await self._future

import re
from unicodedata import east_asian_width
from wcwidth import wcwidth, wcswidth

class TextWidthCorrection:
    FULL_BLOCKS = set("▂▃▅▆▇▄█")
    TABLE_LINES = set("┃││║┃")
    SINGLE_LINES = set("┠┌└├┬┼┴╭╰─")
    SINGLE_LINES_LEFT = set("┨┘┐┤╮╯")
    DOUBLE_LINES = set("╔╚╠╦╪╩═")
    DOUBLE_LINES_LEFT = set("╗╝╣")
    THICK_LINES = set("┏┗━")
    THICK_LINES_LEFT = set("┓┛ ")
    ALL_COLOR_REGX = re.compile(r"(?:\[[\d;]+m)+")
    AVAI_COLOR_REGX = re.compile(r"(?:\[[\d;]+m)+(?!$)")

    def __init__(self) -> None:
        pass

    def reset(self) -> None:
        # Default reset. (Doesn't have to be implemented.)
        pass

    @classmethod
    def width_correction(cls, line: str) -> str:
        new_str = []
        for idx, ch in enumerate(line):
            if (east_asian_width(ch) in "FWA") and (wcwidth(ch) == 1):
                if ch in cls.FULL_BLOCKS:
                    new_str.append(ch)
                    new_str.append(ch)
                elif ch in cls.SINGLE_LINES:
                    new_str.append(ch)
                    new_str.append("─")
                elif ch in cls.DOUBLE_LINES:
                    new_str.append(ch)
                    new_str.append("═")
                elif ch in cls.THICK_LINES:
                    new_str.append(ch)
                    new_str.append("━")
                else:
                    new_str.append(ch)
                    new_str.append(" ")

            else:
                new_str.append(ch)

        return "".join(new_str)

    @classmethod
    def return_correction(cls, line: str):
        return line.replace("\r", "").replace("\x00", "")

    @classmethod
    def tab_correction(cls, line: str, tabstop = 8):
        while "\t" in line:
            tab_index = line.find("\t")
            left, right = line[:tab_index], line[tab_index + 1 :]
            left_width = wcswidth(PLAIN_TEXT_REGX.sub("", left))
            tab_width = tabstop - (
                left_width % tabstop
            )
            line = left + " " * tab_width + right

        return line

    @classmethod
    def line_correction(cls, line: str, tabstop = 8):
        # 处理\r符号（^M）
        # line = cls.return_correction(line)

        # 美化（解决中文英文在Console中不对齐的问题）
        # if .client["beautify"]:
        line = cls.width_correction(line)

        # 处理Tab(\r)符号（^I）对齐
        line = cls.tab_correction(line, tabstop)

        line += " "  # 最后添加一个空格，用于允许选择行时选到最后一个字符

        return line
