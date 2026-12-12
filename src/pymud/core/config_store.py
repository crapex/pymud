"""配置中枢：字段元数据、来源判定、落盘写入、删除与热重载。

设计要点
--------
**身份优先**：本模块**从不替换** ``Settings`` 实例或其嵌套模型，而是**就地改字段**。
``SessionContext`` 持 ``settings.client`` 的引用，替换实例会让已开会话失去联动
（见 ``tests/test_config_endpoint.py::test_共享引用让后续会话立刻生效``）。

**先校验后落盘再生效**：写入时先把整批键全部校验通过，再逐个写盘，最后才改内存——
任一项非法则整体拒绝，不落盘、不改内存。

**只写叶子键**：写盘侧只写被改动的叶子（:mod:`pymud.core.config_writer`），
加载侧深合并（:mod:`pymud.core.config_merge`），两侧对称，同级键不会被连坐。

**删除只作用于用户配置层**：删掉用户配置里的键后，内存回落到基线值；
基线里也没有则回落到模型默认值。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import UnionType
from typing import Any, Dict, List, Literal, Optional, Tuple, Union, get_args, get_origin

from pydantic import BaseModel, TypeAdapter, ValidationError
from pydantic_core import PydanticUndefined
from pydantic.fields import FieldInfo

from pymud.core.config_merge import deep_merge, dig
from pymud.core.config_writer import delete_values as _persist_delete_many
from pymud.core.config_writer import write_values as _persist_write_many
from pymud.models.settings import FASTAPI_FIELD_DESCRIPTIONS, Settings, SettingsSource

__all__ = ["ConfigError", "ConfigStore"]


# ── 错误码（与仓库根 docs/error-code-spec.md 的 MUD 域对齐）──────────────
ERR_PATH_INVALID = 10036
ERR_VALUE_INVALID = 10037
ERR_READONLY = 10038
ERR_CONFIG_FILE = 20037


#: 只读的顶层段：``appinfo`` 的字段是 frozen，物理上不可写。
READ_ONLY_SECTIONS = frozenset({"appinfo"})

#: 只读的叶子路径：启动时 ``create_app`` 会按启动目录**覆写**这两个值，
#: 用户改它们没有意义（下次启动就被改回去）。
READ_ONLY_PATHS = frozenset({"fastapi.db_url", "fastapi.files_root_dir"})

#: 密钥字段：**只写不读**——回显会泄露，留空 = 不修改。
SECRET_PATHS = frozenset({"fastapi.jwt_secret", "fastapi.service_tokens"})

#: 顶层段 → 页面分类（前端按段渲染左栏）。
SECTION_CATEGORY = {
    "language": "基础",
    "appinfo": "基础",
    "fastapi": "服务器",
    "client": "客户端",
    "styles": "样式",
    "network": "网络",
    "sessions": "会话服务器",
    "preset_servers": "会话服务器",
    "default": "会话服务器",
    "auto_chars": "会话服务器",
}


class ConfigError(Exception):
    """配置读写失败。``code`` 是可直接放进统一信封的业务错误码。"""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ── 类型反射工具 ────────────────────────────────────────────────────────

def _split_optional(annotation: Any) -> Tuple[Any, bool]:
    """拆出「去掉 None 的注解」与「是否可空」。

    ``Optional[X]``（``typing.Union``）与 ``X | None``（PEP 604 的
    ``types.UnionType``）两种写法都要认。
    """
    origin = get_origin(annotation)
    if origin is Union or origin is UnionType:
        args = get_args(annotation)
        non_none = tuple(item for item in args if item is not type(None))
        nullable = len(non_none) != len(args)
        if len(non_none) == 1:
            return non_none[0], nullable
        return Union[non_none], nullable
    return annotation, False


def _strip_annotated(annotation: Any) -> Any:
    """剥掉 ``Annotated[...]`` 外壳，取出真正的类型。"""
    while get_origin(annotation) is not None and hasattr(annotation, "__metadata__"):
        annotation = get_args(annotation)[0]
    return annotation


def _type_name(annotation: Any) -> str:
    """把类型注解映射成页面用的类型名。"""
    annotation, _nullable = _split_optional(annotation)
    annotation = _strip_annotated(annotation)
    origin = get_origin(annotation)
    if origin is not None:
        if origin is Literal:
            return "enum"
        if origin in (list, List, tuple, Tuple):
            return "list"
        if origin in (dict, Dict):
            return "dict"
        if origin is Union:
            return "union"
    if annotation is bool:
        return "bool"
    if annotation is int:
        return "int"
    if annotation is float:
        return "float"
    if annotation is str:
        return "str"
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return "model"
    return "str"


def _dict_value_type(annotation: Any) -> Any:
    """``Dict[K, V]`` 的 V；不是这种形状返回 ``None``。"""
    annotation, _nullable = _split_optional(annotation)
    annotation = _strip_annotated(annotation)
    if get_origin(annotation) is dict:
        args = get_args(annotation)
        if len(args) == 2:
            return args[1]
    return None


def _enum_options(annotation: Any) -> Optional[List[Any]]:
    """``Literal[...]`` 的全部取值；不是枚举返回 ``None``。

    前端据此渲染下拉框——枚举的取值只能来自类型定义，不能由前端硬编码。
    """
    annotation, _nullable = _split_optional(annotation)
    annotation = _strip_annotated(annotation)
    if get_origin(annotation) is Literal:
        return list(get_args(annotation))
    return None


def _kind_of(type_name: str) -> str:
    """类型名 → 页面用的「种类」（scalar / list / mapping / model）。"""
    return {"dict": "mapping", "list": "list", "model": "model"}.get(type_name, "scalar")


def _mask_chars(chars: Dict[str, Any]) -> Dict[str, Any]:
    """把角色信息里的**密码位**抹掉（``chars`` 的值是 ``(登录名, 密码, 脚本)``）。

    与项目既有约定一致：``models/settings.py`` 的 ``CharInfoResponseType``
    用 ``_extract_first`` 专门剥掉密码，``MudServerSettingsResponse.chars``
    就是用它——配置页不能绕过这条约定把密码吐出去。
    """
    result: Dict[str, Any] = {}
    for name, entry in chars.items():
        if isinstance(entry, (list, tuple)):
            masked = list(entry)
            if len(masked) >= 2:
                masked[1] = None
            result[name] = masked
        else:
            result[name] = entry
    return result


def _is_char_entry_path(path: str) -> bool:
    """路径是否落在 ``chars`` 下（角色项 = ``(登录名, 密码, 脚本)``）。"""
    return ".chars." in path or path.endswith(".chars")


def _mask_secrets(data: Any, prefix: str = "") -> Any:
    """把结构里的密钥与密码抹成 ``None``（只用于回显）。

    抹两类：

    - :data:`SECRET_PATHS` 上的密钥（``fastapi.jwt_secret`` 等）；
    - 任意层级 ``chars`` 下的**密码位**（角色密码）。

    段节点（``fastapi``）的 value 是整段 dump，里面会夹带密钥——
    回显前必须抹掉；同理，段级读取（``path=fastapi``）也要走这里。
    """
    if isinstance(data, (list, tuple)):
        # 角色项本身：``[登录名, 密码, 脚本]`` → 抹掉密码位
        if _is_char_entry_path(prefix):
            masked = list(data)
            if len(masked) >= 2:
                masked[1] = None
            return masked
        return list(data)
    if not isinstance(data, dict):
        return data
    if _is_char_entry_path(prefix):
        return _mask_chars(data)
    result: Dict[str, Any] = {}
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        if path in SECRET_PATHS:
            result[key] = None
        elif key == "chars" and isinstance(value, dict):
            result[key] = _mask_chars(value)
        elif isinstance(value, dict):
            result[key] = _mask_secrets(value, path)
        else:
            result[key] = value
    return result


def _to_json(value: Any) -> Any:
    """把模型值转成 JSON 友好结构（tuple → list，模型 → dict）。"""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: _to_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_json(item) for item in value]
    return value


# ── 写入目标 ────────────────────────────────────────────────────────────

@dataclass
class _WriteTarget:
    """一次写入的落点。"""

    path: str
    kind: str                       # "field"（模型字段） | "item"（容器项）
    owner: Any                       # 宿主模型或容器 dict
    key: str
    value: Any                         # 校验后的值
    requires_restart: bool = False
    persist_items: List[Tuple[str, Any]] = field(default_factory=list)


@dataclass
class _DeleteTarget:
    """一次删除的落点。"""

    owner: Any
    key: str
    is_container_item: bool
    annotation: Any


class ConfigStore:
    """配置的读写中枢。

    持有三样东西：**生效配置**（``Settings`` 实例）、**来源快照**
    （判定每个键来自 user / baseline / model / env 哪一层）、**落盘目标**
    （进程内固定：启动时命中的用户配置文件，或启动目录下的 ``pymud.yaml``）。
    """

    def __init__(
        self,
        *,
        settings: Settings,
        source: Optional[SettingsSource] = None,
        write_path: Path,
        write_format: str = "yaml",
    ) -> None:
        self.settings = settings
        self.source = source
        self.write_path = Path(write_path)
        self.write_format = write_format
        #: 配置代数：每次写入 / 重载 +1，前端据此判断手里的 schema 是不是最新的
        self.generation = 0

    # ── 构造 ──────────────────────────────────────────────────────────

    @classmethod
    def build(
        cls,
        settings: Settings,
        source: Optional[SettingsSource],
        *,
        startup_dir: Path,
    ) -> "ConfigStore":
        """按 D13 解析落盘目标。

        - 启动时**命中**了用户配置文件 → 就是它，格式**跟随其后缀**
          （``.yaml`` / ``.yml`` → yaml，``.json`` / ``.cfg`` → json）；
        - 启动时**没有**任何用户配置文件 → 在启动目录新建 ``pymud.yaml``，按 yaml 规则写。

        目标在进程内**固定一次**：不随写入而改变。
        """
        user_path = source.user_path if source is not None else None
        if user_path is not None:
            target = Path(user_path)
            fmt = _detect_format(target)
        else:
            target = Path(startup_dir) / "pymud.yaml"
            fmt = "yaml"
        return cls(settings=settings, source=source, write_path=target, write_format=fmt)

    # ── 来源判定 ──────────────────────────────────────────────────────

    def source_of(self, path: str) -> str:
        """判定某个点号路径的来源：``user`` / ``baseline`` / ``model`` / ``env``。"""
        if self.source is None:
            return "model"
        tier = self.source.source_of(path)
        if tier == "model" and self._env_var_hit(path):
            return "env"
        return tier

    def _env_var_hit(self, path: str) -> bool:
        """``fastapi`` 段的字段可能来自 ``APP_*`` 环境变量。

        框架 ``Settings`` 的实测优先级是 **yaml 显式值 > ``APP_*`` 环境变量 >
        模型默认值**——环境变量只在 yaml 没给这个键时才生效。
        """
        segments = path.split(".")
        if len(segments) != 2 or segments[0] != "fastapi":
            return False
        name = f"APP_{segments[1]}".upper()
        return any(key.upper() == name for key in os.environ)

    # ── 读取 ──────────────────────────────────────────────────────────

    def read_value(self, path: str) -> Any:
        """按点号路径读一个值；路径不存在抛 :class:`ConfigError`。

        密钥**不回显**（:data:`SECRET_PATHS` 上的路径直接拒绝）；段级读取
        （``path=fastapi``）也一并拒掉——那一段里夹着密钥与角色密码，
        掩码一层层套下去容易漏，拒掉最省事。
        """
        found, value = self._lookup(self.settings, path)
        if not found:
            raise ConfigError(ERR_PATH_INVALID, f"未知配置键: {path}")
        if path in SECRET_PATHS:
            raise ConfigError(ERR_READONLY, f"配置项 {path} 是密钥，不回显")
        if isinstance(value, BaseModel):
            raise ConfigError(ERR_READONLY, f"不支持整段读取 {path}：请读取具体字段")
        return _mask_secrets(_to_json(value), path)

    def _lookup(self, owner: Any, path: str) -> Tuple[bool, Any]:
        current = owner
        for segment in path.split("."):
            if isinstance(current, BaseModel):
                if segment not in type(current).model_fields:
                    return False, None
                current = getattr(current, segment)
            elif isinstance(current, dict):
                if segment not in current:
                    return False, None
                current = current[segment]
            else:
                return False, None
        return True, current

    # ── 字段元数据 ────────────────────────────────────────────────────

    def schema(self) -> Dict[str, Any]:
        """返回字段元数据树：每个节点带类型、当前值、默认值、来源与可写性。"""
        return {
            "sections": [self._build_section(path, getattr(self.settings, path))
                         for path in Settings.model_fields],
            "meta": {
                "write_path": str(self.write_path),
                "write_format": self.write_format,
                "baseline_path": str(self.source.baseline_path) if self.source else None,
                "user_path": str(self.source.user_path) if self.source and self.source.user_path else None,
            },
        }

    def _build_section(self, path: str, value: Any) -> Dict[str, Any]:
        field_info = Settings.model_fields[path]
        node = self._build_node(path, path, value, field_info=field_info)
        node["category"] = SECTION_CATEGORY.get(path, "其它")
        return node

    def _build_model_children(self, path: str, model: Any) -> List[Dict[str, Any]]:
        children: List[Dict[str, Any]] = []
        for field_name, field_info in type(model).model_fields.items():
            child_path = f"{path}.{field_name}"
            children.append(self._build_node(child_path, field_name, getattr(model, field_name), field_info=field_info))
        return children

    def _build_node(
        self,
        path: str,
        label: str,
        value: Any,
        *,
        field_info: Optional[FieldInfo] = None,
        annotation: Optional[Any] = None,
    ) -> Dict[str, Any]:
        if annotation is None:
            annotation = field_info.annotation if field_info is not None else type(value)
        _base, nullable = _split_optional(annotation)
        type_name = _type_name(annotation)
        description = (field_info.description or "") if field_info is not None else ""
        if not description and path.startswith("fastapi."):
            # 框架继承来的字段没有 description，走 pymud 侧的说明表
            description = FASTAPI_FIELD_DESCRIPTIONS.get(path.split(".")[-1], "")

        read_only = path.split(".")[0] in READ_ONLY_SECTIONS or path in READ_ONLY_PATHS
        secret = path in SECRET_PATHS
        node: Dict[str, Any] = {
            "path": path,
            "name": label,
            "kind": _kind_of(type_name),
            "type": type_name,
            "label": description or label,
            "description": description,
            "optional": nullable,
            "editable": not read_only,
            "requires_restart": path == "fastapi" or path.startswith("fastapi."),
            "secret": secret,
            "source": self.source_of(path),
            "value": None if secret else _mask_secrets(_to_json(value), path),
            "default": None if secret else _mask_secrets(self._default_value(field_info), path),
        }
        if type_name == "model" and isinstance(value, BaseModel):
            node["children"] = self._build_model_children(path, value)
        elif type_name == "dict" and isinstance(value, dict):
            node["children"] = self._build_container_children(path, value, annotation)
            item_fields = self._model_field_descriptors(_dict_value_type(annotation))
            if item_fields:
                # 「新增一项」要按值模型的字段清单渲染表单
                node["item_fields"] = item_fields
        elif type_name == "list" and isinstance(value, (list, tuple)):
            node["items"] = self._build_list_items(path, value, annotation)
        options = _enum_options(annotation)
        if options:
            node["options"] = options
        return node

    def _default_value(self, field_info: Optional[FieldInfo]) -> Any:
        if field_info is None:
            return None
        try:
            value = field_info.get_default(call_default_factory=True)
        except Exception:
            return None
        if value is PydanticUndefined:
            # 必填字段（``Field(...)``）没有默认值
            return None
        return _to_json(value)

    def _build_container_children(self, path: str, container: Dict[str, Any], annotation: Any) -> List[Dict[str, Any]]:
        """``Dict[str, V]`` 的子节点：每个键一项，键名是用户自定义的（会话名等）。"""
        value_type = _dict_value_type(annotation)
        children: List[Dict[str, Any]] = []
        for key, item in container.items():
            child_path = f"{path}.{key}"
            if isinstance(item, BaseModel):
                node = self._build_node(child_path, str(key), item, annotation=value_type)
            else:
                node = self._build_node(child_path, str(key), item)
            children.append(node)
        return children

    def _model_field_descriptors(self, model_type: Any) -> List[Dict[str, Any]]:
        """容器值模型的**字段清单**（不含值）。

        「新增一项」要按这个清单渲染表单——容器里一个项都没有时，
        页面无从知道该填哪些字段，只能靠它。
        """
        if not (isinstance(model_type, type) and issubclass(model_type, BaseModel)):
            return []
        descriptors: List[Dict[str, Any]] = []
        for field_name, field_info in model_type.model_fields.items():
            annotation = field_info.annotation
            type_name = _type_name(annotation)
            descriptor: Dict[str, Any] = {
                "name": field_name,
                "type": type_name,
                "label": field_info.description or field_name,
                "description": field_info.description or "",
                "optional": _split_optional(annotation)[1],
                "default": self._default_value(field_info),
            }
            options = _enum_options(annotation)
            if options:
                descriptor["options"] = options
            descriptors.append(descriptor)
        return descriptors

    def _build_list_items(self, path: str, items: Any, annotation: Any) -> List[Dict[str, Any]]:
        """列表项只作展示用——列表整体才是可写单位。"""
        args = get_args(_strip_annotated(_split_optional(annotation)[0]))
        item_type = args[0] if args else None
        item_nodes: List[Dict[str, Any]] = []
        for index, item in enumerate(items):
            item_path = f"{path}[{index}]"
            node = self._build_node(item_path, str(index), item, annotation=item_type)
            node["editable"] = False
            item_nodes.append(node)
        return item_nodes

    # ── 写入 ──────────────────────────────────────────────────────────

    def write_values(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """批量写入：点号路径 → 值。

        流程：**全部校验 → 一次性落盘 → 逐个生效**。任一项校验失败则整体拒绝
        （不落盘、不改内存）；落盘阶段失败同样整体拒绝——写盘器保证
        「所有补丁要么全写、要么一个不写」。密钥字段留空表示「不修改」，会被跳过。
        """
        if not payload:
            return {"applied": {}, "requires_restart": []}

        pending = [self._resolve_write(path, value) for path, value in payload.items()]
        pending = [target for target in pending if target is not None]
        if not pending:
            return {"applied": {}, "requires_restart": []}

        # 一次性落盘：所有补丁先在内存里算完，全成功才写一次文件
        items: List[Tuple[str, Any]] = []
        for target in pending:
            items.extend(target.persist_items)
        try:
            _persist_write_many(self.write_path, self.write_format, items)
        except Exception as exc:
            raise ConfigError(ERR_VALUE_INVALID, f"写入配置文件失败: {exc}") from exc

        for target in pending:
            self._apply(target)
        self._refresh_source()
        self.generation += 1

        return {
            "applied": {
                target.path: (None if target.path in SECRET_PATHS else _to_json(target.value))
                for target in pending
            },
            "requires_restart": [target.path for target in pending if target.requires_restart],
        }

    def _resolve_write(self, path: str, value: Any) -> Optional[_WriteTarget]:
        """把点号路径解析成落点，并做类型校验。"""
        segments = path.split(".")
        if not segments or any(not segment for segment in segments):
            raise ConfigError(ERR_PATH_INVALID, f"非法配置路径: {path}")
        first_segment = segments[0]
        if first_segment in READ_ONLY_SECTIONS:
            raise ConfigError(ERR_READONLY, f"配置段 {first_segment} 只读，不可修改")
        if path in READ_ONLY_PATHS:
            raise ConfigError(ERR_READONLY, f"配置项 {path} 只读（启动时按启动目录派生），不可修改")
        if path in SECRET_PATHS and value in ("", []):
            # 密钥「留空 = 不修改」
            return None

        top_field = Settings.model_fields.get(first_segment)
        if top_field is None:
            raise ConfigError(ERR_PATH_INVALID, f"未知配置键: {path}")

        owner: Any = self.settings
        annotation: Any = top_field.annotation
        # 先下钻到**父节点**（段列表[:-1]），末段单独处理
        for index in range(len(segments) - 1):
            segment = segments[index]
            if isinstance(owner, BaseModel):
                child_field = type(owner).model_fields.get(segment)
                if child_field is None:
                    raise ConfigError(ERR_PATH_INVALID, f"未知配置键: {path}")
                annotation = child_field.annotation
                owner = getattr(owner, segment)
            elif isinstance(owner, dict):
                value_type = _dict_value_type(annotation)
                if value_type is None or segment not in owner:
                    raise ConfigError(ERR_PATH_INVALID, f"未知配置键: {path}")
                owner = owner[segment]
                annotation = value_type
            else:
                raise ConfigError(ERR_PATH_INVALID, f"配置项 {path} 无法下钻")

        last_segment = segments[-1]
        if isinstance(owner, BaseModel):
            child_field = type(owner).model_fields.get(last_segment)
            if child_field is None:
                raise ConfigError(ERR_PATH_INVALID, f"未知配置键: {path}")
            return self._field_target(owner, last_segment, child_field, value, path)
        if isinstance(owner, dict):
            value_type = _dict_value_type(annotation)
            if value_type is None:
                raise ConfigError(ERR_PATH_INVALID, f"配置项 {path} 不是可下钻的映射")
            return self._container_item_target(owner, last_segment, value_type, value, path)
        raise ConfigError(ERR_PATH_INVALID, f"配置项 {path} 无法下钻")

    def _field_target(self, owner: Any, label: str, field_info: FieldInfo, value: Any, path: str) -> _WriteTarget:
        annotation = field_info.annotation
        base, _nullable = _split_optional(annotation)
        if isinstance(base, type) and issubclass(base, BaseModel):
            # 整段写入会绕过只读字段、毁掉块内注释、还会把密钥写进文件——拒掉。
            raise ConfigError(ERR_PATH_INVALID, f"不支持整段写入 {path}：请逐字段修改")
        validated = self._validate(annotation, value, path)
        value_type = _dict_value_type(annotation)
        if value_type is not None and isinstance(value, dict):
            # 整段字典：按键逐个写（保住每一项里的注释，也避免写进未知键）
            persist_items = [
                (f"{path}.{key}", _to_json(self._validate(value_type, item, f"{path}.{key}")))
                for key, item in value.items()
                if not (isinstance(value_type, type) and issubclass(value_type, BaseModel))
                or key in value_type.model_fields
            ]
        else:
            persist_items = [(path, _to_json(validated))]
        return _WriteTarget(
            path=path,
            kind="field",
            owner=owner,
            key=label,
            value=validated,
            requires_restart=path == "fastapi" or path.startswith("fastapi."),
            persist_items=persist_items,
        )

    def _container_item_target(self, owner: Dict[str, Any], key: str, value_type: Any, value: Any, path: str) -> _WriteTarget:
        """容器项（``sessions.pkuxkx`` 等）：整项写入。

        - **已存在**：把传入的 dict 与现有项**合并**（部分更新不丢同名字段），
          落盘时按传入的键**逐个写**，不冲掉用户写在同一项里的注释；
        - **不存在**：整项写入，落盘时也逐键写（写盘器会补出缺失的父链）。
        """
        if isinstance(value, dict):
            merged_value = value
            if key in owner and isinstance(owner[key], BaseModel):
                merged_value = deep_merge(owner[key].model_dump(mode="json"), value)
            validated = self._validate(value_type, merged_value, path)
            # 只落盘模型认识的键——模型是 extra="ignore"，未知键在内存里会被丢掉，
            # 写进文件就成了永远不生效的垃圾配置。
            known = (
                set(value_type.model_fields)
                if isinstance(value_type, type) and issubclass(value_type, BaseModel)
                else None
            )
            persist_items = [
                (f"{path}.{child_key}", _to_json(child_value))
                for child_key, child_value in value.items()
                if known is None or child_key in known
            ]
        else:
            validated = self._validate(value_type, value, path)
            persist_items = [(path, _to_json(validated))]
        return _WriteTarget(
            path=path,
            kind="item",
            owner=owner,
            key=key,
            value=validated,
            requires_restart=False,
            persist_items=persist_items,
        )

    def _validate(self, annotation: Any, value: Any, path: str) -> Any:
        try:
            return TypeAdapter(annotation).validate_python(value, strict=True)
        except ValidationError as exc:
            if path in SECRET_PATHS:
                # pydantic 的报错里带 input_value——密钥字段不能把提交值带出去
                raise ConfigError(ERR_VALUE_INVALID, f"配置项 {path} 的值类型不合法") from exc
            raise ConfigError(ERR_VALUE_INVALID, f"配置项 {path} 的值类型不合法: {exc}") from exc

    def _apply(self, target: _WriteTarget) -> None:
        """把校验后的值写回生效配置（**就地改**，不替换实例）。"""
        if target.kind == "field":
            old_value = getattr(target.owner, target.key, None)
            if isinstance(old_value, dict) and isinstance(target.value, dict):
                # 字典字段就地换内容：换成新 dict 会让持有旧引用的代码失去联动
                old_value.clear()
                old_value.update(target.value)
            else:
                setattr(target.owner, target.key, target.value)
        else:
            target.owner[target.key] = target.value

    # ── 删除 ──────────────────────────────────────────────────────────

    def delete_value(self, path: str) -> bool:
        """删除一个配置项（只作用于**用户配置层**）。

        被删键若在基线 ``default.yaml`` 里仍存在，内存回落到基线值；
        基线里也没有则回落到模型默认值。返回是否命中并删除。
        """
        target = self._resolve_delete(path)
        try:
            hit = _persist_delete_many(self.write_path, self.write_format, [path])[0]
        except Exception as exc:
            raise ConfigError(ERR_VALUE_INVALID, f"写入配置文件失败: {exc}") from exc
        if not hit:
            return False
        self._apply_delete(target, path)
        self._refresh_source()
        return True

    def _resolve_delete(self, path: str) -> _DeleteTarget:
        segments = path.split(".")
        if not segments or any(not segment for segment in segments):
            raise ConfigError(ERR_PATH_INVALID, f"非法配置路径: {path}")
        if segments[0] not in Settings.model_fields:
            raise ConfigError(ERR_PATH_INVALID, f"未知配置键: {path}")
        # 只读项同样拒删：appinfo 是 frozen 段，db_url / files_root_dir 启动时派生
        if segments[0] in READ_ONLY_SECTIONS:
            raise ConfigError(ERR_READONLY, f"配置段 {segments[0]} 只读，不可修改")
        if path in READ_ONLY_PATHS:
            raise ConfigError(ERR_READONLY, f"配置项 {path} 只读（启动时按启动目录派生），不可修改")
        owner: Any = self.settings
        annotation: Any = Settings.model_fields[segments[0]].annotation
        for index in range(len(segments) - 1):
            segment = segments[index]
            if isinstance(owner, BaseModel):
                child_field = type(owner).model_fields.get(segment)
                if child_field is None:
                    raise ConfigError(ERR_PATH_INVALID, f"未知配置键: {path}")
                annotation = child_field.annotation
                owner = getattr(owner, segment)
            elif isinstance(owner, dict):
                value_type = _dict_value_type(annotation)
                if value_type is None or segment not in owner:
                    raise ConfigError(ERR_PATH_INVALID, f"未知配置键: {path}")
                owner = owner[segment]
                annotation = value_type
            else:
                raise ConfigError(ERR_PATH_INVALID, f"配置项 {path} 无法下钻")

        last_segment = segments[-1]
        if isinstance(owner, BaseModel):
            child_field = type(owner).model_fields.get(last_segment)
            if child_field is None:
                raise ConfigError(ERR_PATH_INVALID, f"未知配置键: {path}")
            return _DeleteTarget(owner=owner, key=last_segment, is_container_item=False, annotation=child_field.annotation)
        if isinstance(owner, dict):
            value_type = _dict_value_type(annotation)
            if value_type is None:
                raise ConfigError(ERR_PATH_INVALID, f"配置项 {path} 不是可下钻的映射")
            return _DeleteTarget(owner=owner, key=last_segment, is_container_item=True, annotation=value_type)
        raise ConfigError(ERR_PATH_INVALID, f"配置项 {path} 无法下钻")

    def _apply_delete(self, target: _DeleteTarget, path: str) -> None:
        found, baseline_value = (False, None)
        if self.source is not None:
            found, baseline_value = dig(self.source.baseline, path)
        if found:
            # 基线里还在 → 内存回落到基线值
            try:
                new_value = TypeAdapter(target.annotation).validate_python(baseline_value)
            except ValidationError:
                new_value = baseline_value
            if target.is_container_item:
                target.owner[target.key] = new_value
            else:
                setattr(target.owner, target.key, new_value)
            return
        if target.is_container_item:
            target.owner.pop(target.key, None)
        else:
            # 模型默认值
            field_info = type(target.owner).model_fields.get(target.key)
            default_value = None
            if field_info is not None:
                try:
                    default_value = field_info.get_default(call_default_factory=True)
                except Exception:
                    default_value = None
            setattr(target.owner, target.key, default_value)

    # ── 重载 ──────────────────────────────────────────────────────────

    def reload(self) -> Dict[str, Any]:
        """重读配置文件 → 深合并 → 校验 → **就地**写回生效配置。

        返回变更的路径列表。配置文件读失败或校验失败时抛
        :class:`ConfigError`（``20037``），内存保持原状。
        """
        user_path = self.source.user_path if self.source is not None else None
        user_dict: Dict[str, Any] = {}
        if user_path is not None and Path(user_path).exists():
            try:
                user_dict = Settings._read_file_to_dict(Path(user_path))
            except Exception as exc:
                raise ConfigError(ERR_CONFIG_FILE, f"读取配置文件失败: {exc}") from exc
        baseline_dict = self.source.baseline if self.source is not None else {}

        merged = deep_merge(baseline_dict, user_dict)
        try:
            new_settings = Settings(**merged)
        except Exception as exc:
            raise ConfigError(ERR_CONFIG_FILE, f"配置校验失败: {exc}") from exc

        changes = self._apply_in_place(new_settings)
        if self.source is not None:
            self.source = replace(self.source, user=user_dict)
        self.generation += 1
        return {"changed": changes}

    def _refresh_source(self) -> None:
        """写盘 / 删除后刷新来源快照——来源徽标要立刻反映「这是用户配置」。"""
        if self.source is None:
            return
        user_path = self.source.user_path
        if user_path is None:
            return
        try:
            user_dict = Settings._read_file_to_dict(Path(user_path))
        except Exception:
            return
        self.source = replace(self.source, user=user_dict)

    def _apply_in_place(self, new_settings: Settings) -> List[str]:
        changes: List[str] = []
        self._apply_model(self.settings, new_settings, "", changes)
        return changes

    def _apply_model(self, target: BaseModel, source: BaseModel, prefix: str, changes: List[str]) -> None:
        for field_name, field_info in type(target).model_fields.items():
            path = f"{prefix}.{field_name}" if prefix else field_name
            if path in READ_ONLY_PATHS:
                # 启动期派生的值（files_root_dir / db_url）不参与重载：
                # 基线里是相对路径，重载一次就会把运行中的路径改掉。
                continue
            new_value = getattr(source, field_name)
            old_value = getattr(target, field_name)
            if isinstance(old_value, BaseModel) and isinstance(new_value, BaseModel) and type(old_value) is type(new_value):
                self._apply_model(old_value, new_value, path, changes)
                continue
            if field_info.frozen:
                continue
            if isinstance(old_value, dict) and isinstance(new_value, dict):
                if old_value != new_value:
                    changes.append(path)
                old_value.clear()
                old_value.update(new_value)
            elif isinstance(old_value, list) and isinstance(new_value, list):
                if old_value != new_value:
                    changes.append(path)
                old_value[:] = new_value
            else:
                if old_value != new_value:
                    changes.append(path)
                setattr(target, field_name, new_value)


def _detect_format(path: Path) -> str:
    """按文件后缀决定写入格式——与 ``_read_file_to_dict`` 的解析规则严格对称。"""
    suffix = path.suffix.lower()
    if suffix in (".yaml", ".yml"):
        return "yaml"
    if suffix in (".json", ".cfg"):
        return "json"
    raise ValueError(f"无法确定配置文件的写入格式: {path}")
