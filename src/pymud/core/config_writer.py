"""配置文件写回：yaml 行级 patch + json 整体重写。

设计
----
落盘语义是「**只写被改动的叶子键**」——用户配置里其余内容（注释、键序、
其它段）必须原样保留。整份 ``yaml.safe_dump`` 会毁掉用户手写的注释，
所以 yaml 走**行级 patch**：定位到目标键所在行，只替换那一行的值。

json 没有注释问题，整体读出 → 改 → 写回即可（``indent=2``、``ensure_ascii=False``）。

两种格式的写回都是**原子**的：先写同目录临时文件，再 ``os.replace`` 覆盖，
避免写到一半断电留下半个配置文件。

支持的路径语义（与 :mod:`pymud.core.config_merge` 的点号路径一致）：

- ``terminal.echo_input`` —— 改已有叶子
- ``terminal.padding.left`` —— 在已有父节点下新增叶子
- ``client.frontend.pad.max_size`` —— 父节点缺失时逐层创建
- ``sessions.evennia`` —— 新增容器项（值为 dict）
- 删除同理：删叶子、删容器项
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import yaml

__all__ = ["delete_value", "delete_values", "write_document", "write_value", "write_values"]

#: 支持的配置格式 → 解析器 / 序列化器
SUPPORTED_FORMATS = ("yaml", "json")

#: 匹配 yaml 的「键: 值」行（不含注释行与列表项）
_KEY_LINE = re.compile(r"^(?P<缩进>\s*)(?P<键>[^\s#][^:]*?)\s*:(?P<余>.*)$")


def _check_format(fmt: str) -> str:
    if fmt not in SUPPORTED_FORMATS:
        raise ValueError(f"不支持的配置格式: {fmt}（支持: {', '.join(SUPPORTED_FORMATS)}）")
    return fmt


def _serialize_value(value: Any) -> str:
    """把 python 值序列化成 yaml 单行文本（供行级 patch 使用）。

    走 ``yaml.safe_dump`` 拿到规范的表示（字符串自动加引号、特殊字符自动转义），
    保证写回后能被 ``yaml.safe_load`` 原样读回。

    两个细节：

    1. ``default_flow_style=True``——行级 patch 只能替换**一行**文本，
       dict / list 必须压成流式单行（``{a: 1}`` / ``[1, 2]``）。
    2. PyYAML 对部分**顶层标量**会补 ``...`` 文档结束标记（``dump(200)`` →
       ``"200\\n...\\n"``），需要剥掉，否则会被当成多行复杂值。
    """
    text = yaml.safe_dump(value, allow_unicode=True, default_flow_style=True, sort_keys=False)
    lines = text.rstrip("\n").split("\n")
    if len(lines) > 1 and lines[-1] == "...":
        lines.pop()
    if len(lines) != 1:
        # 复杂值（多行字符串等）不该走到行级 patch 的标量分支
        raise ValueError("该值不是标量，无法行级写回")
    return lines[0]


def _find_comment_start(rest: str) -> int | None:
    """找出「键: 值」行剩余文本里，行尾注释的起始下标。

    引号内的 ``#`` 不是注释（如 ``key: "a#b"``），需要跳过。
    """
    quote: str | None = None
    for index, char in enumerate(rest):
        if quote is not None:
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
            continue
        if char == "#":
            return index
    return None


def _indent_unit(text: str) -> int:
    """推断文件的缩进单位（默认 2 空格）。"""
    for line in text.split("\n"):
        match = _KEY_LINE.match(line)
        if match and len(match.group("缩进")) > 0:
            return len(match.group("缩进"))
    return 2


def _parse_key_path(path: str) -> list[str]:
    segments = [segment for segment in path.split(".")]
    if not segments or any(not segment for segment in segments):
        raise ValueError(f"非法配置路径: {path}")
    return segments


def _locate_key_line(lines: list[str], key_path: list[str]) -> tuple[int, int] | None:
    """在行列表里定位「键路径」对应的行。

    返回 ``(行号, 该行所属的缩进)``；找不到返回 ``None``。

    做法：从头扫描，维护一个「缩进 → 键」的栈（父节点栈），
    逐行判断该行是不是目标键路径的最后一段、且其祖先链与前缀一致。
    """
    stack: list[tuple[int, str]] = []  # (缩进, 键)
    for line_no, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = _KEY_LINE.match(line)
        if not match:
            # 列表项 / 续行：不影响栈（它们不是映射键）
            continue
        indent = len(match.group("缩进"))
        key = match.group("键").strip().strip("\"'")
        while stack and stack[-1][0] >= indent:
            stack.pop()
        ancestors = [item[1] for item in stack]
        if key == key_path[-1] and ancestors == key_path[:-1]:
            return line_no, indent
        stack.append((indent, key))
    return None


def _block_end(lines: list[str], line_no: int, indent: int) -> int:
    """返回「该键的整个块」（自身行 + 更深的子行）的结束下标（不含）。

    块以**最后一个更深缩进的实体行**为准：块尾之后的注释行属于**下一个**键
    的说明文字，跟着下一个键走——删掉当前键时不该把它们一起带走。
    """
    end = line_no + 1
    last_content = line_no
    while end < len(lines):
        line = lines[end]
        if not line.strip() or line.lstrip().startswith("#"):
            end += 1
            continue
        if len(line) - len(line.lstrip()) <= indent:
            break
        last_content = end
        end += 1
    return last_content + 1


def _longest_existing_prefix(lines: list[str], parent_path: list[str]) -> int:
    """返回父路径中**已存在**的最长前缀长度（0 表示整条父链都要新建）。"""
    for length in range(len(parent_path), 0, -1):
        if _locate_key_line(lines, parent_path[:length]) is not None:
            return length
    return 0


def _value_block(key: str, value: Any, indent: int, indent_unit: int, trailing: str = "") -> list[str]:
    """生成「键: 值」的 yaml 行块。

    - 容器值（dict / list）→ 键单独一行，值展开成缩进子块；
    - 标量值 → 与键同行（``max_size: 200``）。

    ``行尾`` 是原键行的行尾注释（含其前置空白），写回时保留。
    """
    if isinstance(value, (dict, list)):
        child_indent = indent + indent_unit
        line = [f"{' ' * indent}{key}:{trailing}"]
        text = yaml.safe_dump(value, allow_unicode=True, default_flow_style=False, sort_keys=False)
        for child_line in text.rstrip("\n").split("\n"):
            line.append(" " * child_indent + child_line)
        return line
    return [f"{' ' * indent}{key}: {_serialize_value(value)}{trailing}"]


def _inline_value(rest: str) -> Tuple[str, str, str]:
    """拆「键: 值   # 注释」→ (值文本, 值与注释之间的空白, 注释)。

    值文本为空表示该键没有行内值（是个块节点）。
    """
    comment_start = _find_comment_start(rest)
    if comment_start is None:
        return rest.strip(), "", ""
    value_text = rest[:comment_start].rstrip()
    space = rest[:comment_start][len(value_text):]
    comment = rest[comment_start:].rstrip()
    return value_text, space, comment


def _to_block_form(lines: list[str], line_no: int, indent: int) -> None:
    """把「键: 行内集合」的父节点改成块形式（``键:`` + 后续缩进子行）。

    用户配置里常见 ``sessions: {}`` 这种写法——它没有子行可挂，
    直接在其下插入子键会产出**非法 yaml**（``sessions: {}`` 后面跟
    缩进子行）。这里把行内的空集合去掉，让它变成正常的块节点。

    行内是**非空**集合时不处理：展开它会毁掉用户写在里面的注释，
    这种写法本就罕见，宁可报错也不要静默改写用户的文件。
    """
    match = _KEY_LINE.match(lines[line_no])
    if match is None:
        return
    value_text, space, comment = _inline_value(match.group("余"))
    if not value_text:
        return
    if value_text not in ("{}", "[]"):
        raise ValueError(
            f"父节点 {match.group('键').strip()} 是行内集合（{value_text}），"
            "无法在其下新增子键——请改成块写法"
        )
    lines[line_no] = f"{' ' * indent}{match.group('键')}:{space}{comment}"


def _prune_empty_parents(lines: list[str], key_path: list[str]) -> None:
    """删除子键后，父节点若已空（只剩空行/注释），一并删掉。

    留着 ``client:`` 这种空壳会在 yaml 里解析成 ``client: None``，
    深合并时会把整个 ``client`` 段覆盖成 None——配置直接失效。
    """
    if len(key_path) < 2:
        return
    parent_path = key_path[:-1]
    located = _locate_key_line(lines, parent_path)
    if located is None:
        return
    line_no, indent = located
    block_end = _block_end(lines, line_no, indent)
    for line in lines[line_no + 1:block_end]:
        if line.strip() and not line.lstrip().startswith("#"):
            return
    del lines[line_no:block_end]
    _prune_empty_parents(lines, parent_path)


def _yaml_patch(lines: list[str], key_path: list[str], value: Any, indent_unit: int) -> list[str]:
    """把一个键补丁应用到行列表上，返回**新的**行列表（不改动入参）。

    纯函数式是刻意的：批量写盘时先把所有补丁依次应用到内存里的行列表，
    全部成功才一次性落盘——中途失败则文件原封不动。
    """
    lines = list(lines)
    located = _locate_key_line(lines, key_path)
    if located is not None:
        # 键已存在：连同它的整个块一起替换（容器值整体换掉旧子键）
        line_no, indent = located
        match = _KEY_LINE.match(lines[line_no])
        assert match is not None
        rest = match.group("余")
        original_key = match.group("键")
        # 保留行尾注释（`key: value   # 注释`）及其与值之间的原有空白
        comment_start = _find_comment_start(rest)
        if comment_start is None:
            trailing = ""
        else:
            value_text = rest[:comment_start].rstrip()
            space = rest[:comment_start][len(value_text):]
            trailing = space + rest[comment_start:].rstrip()
        block_end = _block_end(lines, line_no, indent)
        lines[line_no:block_end] = _value_block(original_key, value, indent, indent_unit, trailing)
    else:
        # 新增：末段是新键，父链要么已存在、要么只补**缺失的那几级**
        parent_path = key_path[:-1]
        leaf_key = key_path[-1]
        if parent_path:
            existing_depth = _longest_existing_prefix(lines, parent_path)
            insert_at = len(lines)
            leaf_indent = indent_unit * len(parent_path)
            chain_lines: list[str] = []
            if existing_depth > 0:
                parent_line, parent_indent = _locate_key_line(lines, parent_path[:existing_depth])  # type: ignore[misc]
                _to_block_form(lines, parent_line, parent_indent)
                insert_at = _block_end(lines, parent_line, parent_indent)
                for depth in range(existing_depth, len(parent_path)):
                    that_indent = parent_indent + indent_unit * (depth - existing_depth + 1)
                    chain_lines.append(f"{' ' * that_indent}{parent_path[depth]}:")
                # 叶子键比「缺失的最后一级父链」还深一层
                leaf_indent = parent_indent + indent_unit * (len(parent_path) - existing_depth + 1)
            else:
                for depth, segment in enumerate(parent_path):
                    chain_lines.append(f"{' ' * (indent_unit * depth)}{segment}:")
            new_block = chain_lines + _value_block(leaf_key, value, leaf_indent, indent_unit)
            lines[insert_at:insert_at] = new_block
        else:
            # 顶层新增
            lines.extend([""] + _value_block(leaf_key, value, 0, indent_unit))

    return lines


def _yaml_delete_key(lines: list[str], key_path: list[str]) -> bool:
    """在行列表上删除一个键，返回是否命中；就地修改入参。"""
    located = _locate_key_line(lines, key_path)
    if located is None:
        return False
    line_no, indent = located
    # 连同该键的整个块（缩进更深的子行）一起删
    end = _block_end(lines, line_no, indent)
    del lines[line_no:end]
    _prune_empty_parents(lines, key_path)
    return True


def _json_read(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return {}
    return json.loads(text) or {}


def _json_write(path: Path, data: dict[str, Any]) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, text)


def _json_set(data: dict[str, Any], key_path: list[str], value: Any) -> None:
    """在 dict 上设置一个点号路径（缺失的中间层按 dict 创建）。"""
    current = data
    for segment in key_path[:-1]:
        next_layer = current.get(segment)
        if not isinstance(next_layer, dict):
            next_layer = {}
            current[segment] = next_layer
        current = next_layer
    current[key_path[-1]] = value


def _json_delete(data: dict[str, Any], key_path: list[str]) -> bool:
    """在 dict 上删除一个点号路径，返回是否命中；删空后**剪除空父**。

    与 yaml 分支对称：留着 ``"client": {}`` 不会像 yaml 的 ``client:``（None）
    那样被深合并当成「覆盖成空」。
    """
    current: Any = data
    for segment in key_path[:-1]:
        if not isinstance(current, dict) or segment not in current:
            return False
        current = current[segment]
    if not isinstance(current, dict) or key_path[-1] not in current:
        return False
    del current[key_path[-1]]
    # 父节点空了 → 一路往上剪
    for depth in range(len(key_path) - 1, 0, -1):
        parent_path = key_path[:depth]
        parent: Any = data
        for segment in parent_path:
            if not isinstance(parent, dict) or segment not in parent:
                parent = None
                break
            parent = parent[segment]
        if not isinstance(parent, dict) or parent:
            break
        holder: Any = data
        for segment in parent_path[:-1]:
            holder = holder[segment]
        holder.pop(parent_path[-1], None)
    return True


def _atomic_write(path: Path, text: str) -> None:
    """同目录临时文件 + os.replace 原子替换。"""
    tmp_file = path.with_name(path.name + ".tmp")
    tmp_file.write_text(text, encoding="utf-8")
    os.replace(tmp_file, path)


def write_document(path: Path, fmt: str, data: dict[str, Any]) -> None:
    """把整份配置文档按目标格式全量写出。

    与 :func:`write_values` 的「只改单个叶子」不同：格式转换需要把整份配置
    重新序列化到目标格式（无法保留 yaml 注释）。写入同样是原子的——
    先写同目录临时文件再 ``os.replace``，避免写到一半留下半截配置。
    """
    _check_format(fmt)
    if fmt == "json":
        _json_write(path, data)
        return
    text = yaml.safe_dump(
        data, allow_unicode=True, default_flow_style=False, sort_keys=False
    )
    if not text:
        text = "{}\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, text)


def write_values(path: Path, fmt: str, items: list[tuple[str, Any]]) -> None:
    """**批量**写入：所有补丁一次性落盘。

    参数:
        路径: 配置文件路径（不存在时自动创建）。
        格式: ``"yaml"`` 或 ``"json"``。
        items: ``[(点号路径, 值), ...]``。

    原子性：先把所有补丁在内存里算完，**全部成功才写一次文件**——
    中途任何一步失败，文件原封不动（不会出现「写了一半」的半套配置）。
    """
    _check_format(fmt)
    parsed = [(_parse_key_path(key_path), value) for key_path, value in items]
    if fmt == "json":
        data = _json_read(path)
        for segments, value in parsed:
            _json_set(data, segments, value)
        _json_write(path, data)
        return
    lines = _read_lines(path)
    indent_unit = _indent_unit("\n".join(lines))
    for segments, value in parsed:
        lines = _yaml_patch(lines, segments, value, indent_unit)
    _atomic_write(path, "\n".join(lines) + "\n")


def delete_values(path: Path, fmt: str, key_paths: list[str]) -> list[bool]:
    """**批量**删除：返回每个路径是否命中并删除。

    删除只作用于**用户配置层**：被删键若在基线 ``default.yaml`` 里仍存在，
    重载后会回落到基线值。原子性与 :func:`write_values` 相同。
    """
    _check_format(fmt)
    parsed = [_parse_key_path(key_path) for key_path in key_paths]
    if fmt == "json":
        data = _json_read(path)
        hit = [_json_delete(data, segments) for segments in parsed]
        if any(hit):
            _json_write(path, data)
        return hit
    if not path.exists():
        return [False] * len(parsed)
    lines = _read_lines(path)
    hit = [_yaml_delete_key(lines, segments) for segments in parsed]
    if any(hit):
        _atomic_write(path, "\n".join(lines) + "\n")
    return hit


def write_value(path: Path, fmt: str, key_path: str, value: Any) -> None:
    """把一个点号路径的值写回配置文件（单键版）。

    只写该路径，其余内容原样保留。yaml 走行级 patch（保留注释与键序），
    json 走整体重写。
    """
    write_values(path, fmt, [(key_path, value)])


def delete_value(path: Path, fmt: str, key_path: str) -> bool:
    """从配置文件里删除一个点号路径，返回是否命中并删除。"""
    return delete_values(path, fmt, [key_path])[0]


def _read_lines(path: Path) -> list[str]:
    """读出文件的行列表（末尾换行产生的空串摘掉，写回时再补）。"""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
        return []
    lines = path.read_text(encoding="utf-8").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines
