"""表格筛选 DSL：provider 无关的解析层。

前端只提交一份 operator 词表内的 JSON 条件，后端解析成 :class:`FilterSpec`
（纯 Python 结构），再由各数据源 provider 翻译成自己的查询语言 ——
这样 SQLite 的 SQL 语法不会泄漏到前端，后续 dict 表等数据源也能复用。

JSON 形状::

    {"logic": "and", "conditions": [
        {"column": "name", "op": "contains", "value": "abc"},
        {"column": "qty",  "op": "in", "value": [1, 2]},
        {"column": "note", "op": "is_null"},
    ]}
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

# 操作符词表：前端下拉与各 provider 翻译层共用这一份。
OPS = frozenset({
    "eq", "ne", "gt", "ge", "lt", "le",
    "contains", "not_contains", "starts_with", "ends_with", "like",
    "in", "is_null", "is_not_null",
})

# 不带 value 的操作符。
UNARY_OPS = frozenset({"is_null", "is_not_null"})

LOGICS = frozenset({"and", "or"})


class FilterError(ValueError):
    """筛选条件非法（JSON 语法、未知操作符、列名/值类型不符等）。"""


@dataclass(frozen=True)
class Condition:
    column: str
    op: str
    value: Any = None


@dataclass(frozen=True)
class FilterSpec:
    logic: str = "and"
    conditions: tuple[Condition, ...] = field(default_factory=tuple)


def _is_scalar(value: Any) -> bool:
    # bool 是 int 子类，比较语义容易出错，不接受
    return isinstance(value, (str, int, float)) and not isinstance(value, bool)


def parse_filter(raw: str | None) -> FilterSpec | None:
    """解析 filter 查询参数；空 / ``"null"`` 返回 None（不加 WHERE）。

    结构非法一律抛 :class:`FilterError`，由 provider 映射成业务错误码。
    """
    if raw is None:
        return None
    text = raw.strip()
    if text in ("", "null"):
        return None
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise FilterError("invalid filter json") from exc
    if not isinstance(data, dict):
        raise FilterError("filter must be an object")

    logic = data.get("logic") or "and"
    if logic not in LOGICS:
        raise FilterError("unknown logic")

    raw_conditions = data.get("conditions")
    if not isinstance(raw_conditions, list):
        raise FilterError("conditions must be a list")

    conditions: list[Condition] = []
    for item in raw_conditions:
        if not isinstance(item, dict):
            raise FilterError("condition must be an object")
        column = item.get("column")
        op = item.get("op")
        if not isinstance(column, str) or not column:
            raise FilterError("column required")
        if op not in OPS:
            raise FilterError("unknown operator")
        if op in UNARY_OPS:
            conditions.append(Condition(column, op))
            continue
        if "value" not in item:
            raise FilterError("value required")
        value = item["value"]
        if op == "in":
            if not isinstance(value, list) or not value or not all(_is_scalar(v) for v in value):
                raise FilterError("in requires a non-empty list of scalars")
        elif not _is_scalar(value):
            raise FilterError("value must be a scalar")
        conditions.append(Condition(column, op, value))

    return FilterSpec(logic, tuple(conditions))


_LIKE_ESCAPES = str.maketrans({"\\": "\\\\", "%": "\\%", "_": "\\_"})
_BACKSLASH_ONLY = str.maketrans({"\\": "\\\\"})


def escape_like(text: str) -> str:
    """把用户输入变成 LIKE 字面量：``%`` / ``_`` / ``\\`` 全部转义。"""
    return text.translate(_LIKE_ESCAPES)


def escape_like_pattern(text: str) -> str:
    """``like`` 操作符专用：保留用户有意写的 ``%`` / ``_``，只转义反斜杠。"""
    return text.translate(_BACKSLASH_ONLY)
