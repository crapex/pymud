"""配置合并与点号路径工具。

背景
----
``Settings.load_from_file`` 原先做的是「一级逐子键合并」：顶层 key 是 dict 时，
把用户 dict 的**直接子键**逐个覆盖到基线 dict 上。这意味着
``client.frontend`` 在用户配置里出现时是**整块替换**——用户只写
``client.frontend.pad.max_size``，就会把基线里的 ``theme`` / ``right_panels``
全部冲掉（``config/default.yaml`` 里为此留过警告注释）。

本模块提供**递归深合并**（dict 与 dict 递归合并，list / 标量整体替换），
作为配置页「只写叶子键」写盘语义的对侧支撑：写盘只写被改动的叶子键，
加载侧深合并，两者对称才不会被同级键连坐。

同时提供点号路径的存在性判定与读写删——「这个值是不是用户配置过」
（配置页的来源标记）必须基于**原始 dict 里键是否存在**判定，而不是值比较：
用户显式写了与默认值相同的值时，仍应算「用户配置」。
"""
from __future__ import annotations

from typing import Any

__all__ = [
    "deep_merge",
    "delete_in",
    "dig",
    "path_exists",
    "set_in",
]


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """递归深合并两个 dict，返回**新** dict（不改动入参）。

    合并规则：
    - 两侧都是 dict → 递归合并（override 的同名子键覆盖 base 的）
    - 其余情况（list / 标量 / 类型不同）→ override 整体替换 base

    list 整体替换而非并集：``cors_allow_origins`` 这类字段要能"清空"，
    并集语义下清空永远做不到。
    """
    result = dict(base)
    for key, value in override.items():
        old_value = result.get(key)
        if isinstance(old_value, dict) and isinstance(value, dict):
            result[key] = deep_merge(old_value, value)
        else:
            result[key] = value
    return result


def _split_segments(path: str) -> list[str]:
    """把点号路径拆成段；空段视为非法（由调用方保证路径非空）。"""
    return [segment for segment in path.split(".")]


def path_exists(data: dict[str, Any], path: str) -> bool:
    """判断点号路径在**原始 dict** 中是否存在。

    逐段下钻：每一段都必须是 dict 且含该键。list 的元素索引
    （如 ``network.ip_list.0``）不算命中——list 整体是一个配置项。
    """
    current: Any = data
    for segment in _split_segments(path):
        if not isinstance(current, dict) or segment not in current:
            return False
        current = current[segment]
    return True


def dig(data: dict[str, Any], path: str) -> tuple[bool, Any]:
    """按点号路径取值，返回 ``(是否命中, 值)``。未命中时值为 ``None``。"""
    current: Any = data
    for segment in _split_segments(path):
        if not isinstance(current, dict) or segment not in current:
            return False, None
        current = current[segment]
    return True, current


def set_in(data: dict[str, Any], path: str, value: Any) -> None:
    """就地设置点号路径的值；缺失的中间层按 dict 创建。"""
    segments = _split_segments(path)
    if not segments:
        raise ValueError("配置路径不能为空")
    current = data
    for segment in segments[:-1]:
        next_layer = current.get(segment)
        if not isinstance(next_layer, dict):
            next_layer = {}
            current[segment] = next_layer
        current = next_layer
    current[segments[-1]] = value


def delete_in(data: dict[str, Any], path: str) -> bool:
    """就地删除点号路径上的键，返回是否命中并删除。

    命中且删除的是**容器项**（如 ``sessions.pkuxkx``）时，只删该项，
    同级其余项保留。
    """
    segments = _split_segments(path)
    if not segments:
        return False
    current: Any = data
    for segment in segments[:-1]:
        if not isinstance(current, dict) or segment not in current:
            return False
        current = current[segment]
    if not isinstance(current, dict):
        return False
    last_segment = segments[-1]
    if last_segment not in current:
        return False
    del current[last_segment]
    return True
