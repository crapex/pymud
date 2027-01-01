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
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple, Union, get_args, get_origin

from pydantic import BaseModel, TypeAdapter, ValidationError
from pydantic.fields import FieldInfo, PydanticUndefined

from pymud.core.config_merge import deep_merge, dig
from pymud.core.config_writer import delete_values as _persist_delete_many
from pymud.core.config_writer import write_document as _persist_write_document
from pymud.core.config_writer import write_values as _persist_write_many
from pymud.errorcode import ErrorCode
from pymud.models.settings import (
    FASTAPI_FIELD_DESCRIPTIONS,
    TUPLE_FIELD_LABELS,
    TUPLE_SECRET_POSITIONS,
    Settings,
    SettingsSource,
)

__all__ = ["CONFIG_TARGET_FILENAMES", "ConfigError", "ConfigStore"]


#: 配置文件格式转换的**固定目标文件名**：只允许 ``pymud.yaml`` 与 ``pymud.cfg``。
#: 源文件名仍兼容旧别名（``pymud.yml`` / ``pymud.json``），但转换产物永远用这里。
CONFIG_TARGET_FILENAMES: Dict[str, str] = {
    "yaml": "pymud.yaml",
    "json": "pymud.cfg",
}

#: 启动目录下全部候选用户配置文件名（与 ``create_app`` 的 VALID_CONFIGS 一致）。
CONFIG_FILENAMES = ("pymud.yaml", "pymud.yml", "pymud.cfg", "pymud.json")


# ── 错误码（统一从 pymud.errorcode 引用，禁止在本模块重复定义）──────────
ERR_PATH_INVALID = ErrorCode.ERR_CONFIG_PATH_INVALID
ERR_VALUE_INVALID = ErrorCode.ERR_CONFIG_VALUE_INVALID
ERR_READONLY = ErrorCode.ERR_CONFIG_ITEM_READONLY
ERR_CONFIG_FILE = ErrorCode.ERR_CONFIG_FILE_INVALID


#: 只读的顶层段：
#:
#: - ``appinfo`` —— 字段是 frozen，物理上不可写；
#: - ``default`` —— 「MUD 服务器默认参数」是**代码内置**的新建会话初始值，
#:   页面既不显示也不改；它的值改由「新增一项」预填（见 :data:`ITEM_DEFAULTS_PROVIDER`）；
#: - ``language`` —— 界面语言固定 ``zh-CN``（i18n 支持留待下一正式版本），
#:   配置页隐藏且配置接口不可改写。
READ_ONLY_SECTIONS = frozenset({"appinfo", "default", "language"})

#: **不在页面上显示**的顶层段（与「只读」是两回事：只读是能看不能改，
#: 这里是不给看——它的值只作为「新增一项」的初始值来源）。
#:
#: - ``default`` —— 「MUD 服务器默认参数」是代码内置的新建会话初始值，
#:   页面既不显示也不改；它的值改由「新增一项」预填（见 :data:`ITEM_DEFAULTS_PROVIDER`）。
#: - ``appinfo`` —— 「应用信息」是只读的常量信息，改由「关于」面板展示
#:   （见 ``providers/pymud.py`` 的 ``GET /about``），配置页不再重复显示。
#: - ``language`` —— 界面语言固定 ``zh-CN``，配置页不再提供语言选项；
#:   原先只有它属于「基础」分类，隐藏后「基础」分类整个消失。
HIDDEN_SECTIONS = frozenset({"default", "appinfo", "language"})

#: 只读的叶子路径：启动时 ``create_app`` 会按启动目录**覆写**这两个值，
#: 用户改它们没有意义（下次启动就被改回去）。
READ_ONLY_PATHS = frozenset({"fastapi.db_url", "fastapi.files_root_dir"})

#: 密钥字段：**只写不读**——回显会泄露，留空 = 不修改。
SECRET_PATHS = frozenset({"fastapi.jwt_secret", "fastapi.service_tokens"})

#: 「新增一项」的初始值来源（键 = 容器段路径，值 = 提供初始值的段名）。
#:
#: ``sessions``（已配置的 MUD 服务器）新增一项时，各字段的初始值取自
#: ``default`` 段（MUD 服务器默认参数 = 新建会话的初始值）。
ITEM_DEFAULTS_PROVIDER = {"sessions": "default"}

#: 「新增一项」时**必填**的字段（键 = 容器段路径，值 = 字段名列表）。
#:
#: 缺了它们这一项就没有意义——MUD 服务器至少要知道连哪台机器、哪个端口。
#: 页面据此标必填并在提交前拦一道；**其余字段留空 = 不写进配置文件**，
#: 加载时由 pydantic 补模型默认值（见 :meth:`ConfigStore._container_item_target`）。
REQUIRED_ITEM_FIELDS: Dict[str, List[str]] = {
    "sessions": ["host", "port"],
    "preset_servers": ["host", "port"],
}

#: 终端主题预设名列表（动态枚举的取值来源）。
#:
#: 放在 :data:`DYNAMIC_ENUM_PATHS` 的说明注释**之前**：那段注释讲的是
#: 「动态枚举路径表」这个机制本身，插在中间会让注释与它描述的对象脱节。
def _theme_options() -> List[str]:
    from pymud.core.terminal_themes import THEME_PRESETS
    return list(THEME_PRESETS.keys())


#: **动态枚举**路径表：点号路径 → 选项提供函数。
#:
#: 适用于「取值集合在运行时才确定」的字段——它们没法用 ``Literal[...]`` 声明
#: （那会把可选值钉死在类型里）。典型例子是 ``terminal.theme``（主题预设名）：
#: 合法取值来自内置主题目录（``terminal_themes.THEME_PRESETS``）。
#:
#: 命中路径的节点会被补上 ``options``，展示 ``type`` 改为 ``enum``——
#: 前端复用既有的 ``el-select`` 分支即可，**不需要改前端**。
#:
#: 注意：这只约束 **UI**。写入校验仍按 pydantic 注解，下拉框不收紧 API 契约。
DYNAMIC_ENUM_PATHS: Dict[str, Callable[[], List[str]]] = {
    "terminal.theme": _theme_options,
}

#: 需要**颜色选择器**控件的字段（点号路径集合）。
#:
#: 这些字段的值是 ANSI 转义序列（形如 ``\x1b[48;5;22m\x1b[38;5;252m``，
#: 即「背景色 + 前景色」的 256 色索引），页面上不该让用户手敲转义码——
#: 后端在这里声明「这个字段用颜色控件」，前端按 ``widget`` 选控件
#: （见 ``docs/design/config-page-design.md`` §4.2 的类型→控件映射表）。
#:
#: ``terminal.clr_style`` 是**复位序列**（``\x1b[0m``），不是颜色 → 不在此列。
COLOR_WIDGET_PATHS = frozenset({
    "terminal.info_style",
    "terminal.warn_style",
    "terminal.err_style",
    "terminal.cmd_style",
})

#: 特殊控件声明（点号路径 → widget 名）。前端只认 widget，不认具体字段名。
WIDGET_PATHS = {
    "terminal.theme": "terminal_theme",
    "terminal.theme_custom.colors": "color_map",
    "terminal.theme_custom.foreground": "color",
    "terminal.theme_custom.background": "color",
}

#: 数值字段的**前端控件范围 / 步进**元数据（点号路径 → {min, max, step}）。
#:
#: 与后端校验（pydantic Field 的 ge/le）配套：后端负责拒绝越界值；这里把同一
#: 口径额外暴露给配置页，让数字控件直接限制可调范围与步进。
NUMERIC_UI_HINTS: Dict[str, Dict[str, float]] = {
    "terminal.split_ratio": {"min": 0.2, "max": 0.8, "step": 0.05},
    "terminal.padding.left": {"min": 0, "max": 64, "step": 1},
    "terminal.padding.right": {"min": 0, "max": 64, "step": 1},
    "terminal.padding.top": {"min": 0, "max": 64, "step": 1},
    "terminal.padding.bottom": {"min": 0, "max": 64, "step": 1},
}

#: 顶层段 → 页面分类（前端按段渲染左栏）。
#: 界面语言固定 zh-CN、appinfo 改去「关于」面板，二者均已隐藏；
#: 没有可显示段落在「基础」分类，因此左栏不再出现该分页。
SECTION_CATEGORY = {
    "fastapi": "服务器",
    "terminal": "终端",
    "client": "客户端",
    "network": "网络",
    "sessions": "会话服务器",
    "preset_servers": "会话服务器",
    "default": "会话服务器",
    "auto_chars": "会话服务器",
    "persistence": "持久化",
    "mcp": "服务器",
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
        if origin is tuple:
            # 元组型值（角色信息 = 登录名 / 密码 / 脚本）——按位置拆开展示
            return "tuple"
        if origin in (list, List):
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


def _tuple_args(annotation: Any) -> Optional[Tuple[Any, ...]]:
    """元组型注解的**位置类型**；不是元组返回 ``None``。"""
    annotation, _nullable = _split_optional(annotation)
    annotation = _strip_annotated(annotation)
    if get_origin(annotation) is tuple:
        return get_args(annotation)
    return None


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
    """类型名 → 页面用的「种类」（scalar / list / mapping / model / tuple）。"""
    return {
        "dict": "mapping",
        "list": "list",
        "model": "model",
        "tuple": "tuple",
    }.get(type_name, "scalar")


def _tuple_field_name(path: str, *, item: bool = False) -> str:
    """元组值所属的配置字段名。

    - 容器路径（``sessions.X.chars``）→ 末段就是字段名；
    - 容器项路径（``sessions.X.chars.hero``）→ 倒数第二段是字段名。
    """
    if not item:
        return path.rsplit(".", 1)[-1] if "." in path else path
    parent_path = path.rsplit(".", 1)[0] if "." in path else ""
    return parent_path.rsplit(".", 1)[-1] if parent_path else ""


def _item_kind_of(value_type: Any) -> str:
    """容器项的种类：``model`` / ``tuple`` / ``scalar``——前端据此选编辑器。"""
    if value_type is None:
        return "scalar"
    if _tuple_args(value_type) is not None:
        return "tuple"
    if isinstance(value_type, type) and issubclass(value_type, BaseModel):
        return "model"
    return "scalar"


def _tuple_positions(annotation: Any) -> List[Tuple[int, Any]]:
    """元组注解的 ``(位置下标, 位置类型)`` 列表。

    变长元组（``Tuple[str, ...]``）按**单位置**处理——页面上给一个输入框。
    """
    args = _tuple_args(annotation) or ()
    if not args:
        return []
    if len(args) == 2 and args[1] is Ellipsis:
        return [(0, args[0])]
    return list(enumerate(args))


def _mask_chars(chars: Dict[str, Any]) -> Dict[str, Any]:
    """把角色信息里的**密码位**抹掉（``chars`` 的值是 ``(登录名, 密码, 脚本)``）。

    与项目既有约定一致：``models/settings.py`` 的 ``CharInfoResponseType``
    用 ``_extract_first`` 专门剥掉密码，``MudServerSettingsResponse.chars``
    就是用它——配置页不能绕过这条约定把密码吐出去。
    """
    result: Dict[str, Any] = {}
    for name, entry in chars.items():
        if isinstance(entry, (list, tuple)):
            result[name] = _mask_tuple(entry)
        else:
            result[name] = entry
    return result


def _mask_tuple(entry: Any) -> List[Any]:
    """抹掉元组型值里的「只写不读」位置（角色信息的密码位）。"""
    masked = list(entry)
    for index in TUPLE_SECRET_POSITIONS.get("chars", ()):
        if index < len(masked):
            masked[index] = None
    return masked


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
            return _mask_tuple(data)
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
                         for path in Settings.model_fields
                         if path not in HIDDEN_SECTIONS],
            "meta": {
                "write_path": str(self.write_path),
                "write_format": self.write_format,
                "baseline_path": str(self.source.baseline_path) if self.source else None,
                "user_path": str(self.source.user_path) if self.source and self.source.user_path else None,
                "formats": dict(CONFIG_TARGET_FILENAMES),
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
            "requires_restart": path == "fastapi"
            or path.startswith("fastapi.")
            or path == "memory"
            or path.startswith("memory."),
            "secret": secret,
            "source": self.source_of(path),
            "value": None if secret else _mask_secrets(_to_json(value), path),
            "default": None if secret else _mask_secrets(self._default_value(field_info), path),
        }
        if type_name == "model" and isinstance(value, BaseModel):
            node["children"] = self._build_model_children(path, value)
        elif type_name == "dict" and isinstance(value, dict):
            node["children"] = self._build_container_children(path, value, annotation)
            value_type = _dict_value_type(annotation)
            item_kind = _item_kind_of(value_type)
            node["item_kind"] = item_kind
            if item_kind == "model":
                # 「新增一项」要按值模型的字段清单渲染表单
                node["item_fields"] = self._model_field_descriptors(value_type)
            elif item_kind == "tuple":
                # 元组型容器（角色信息）：按位置渲染表单
                node["item_fields"] = self._tuple_field_descriptors(path, value_type)
            node["item_defaults"] = self._item_defaults(path, value_type)
            # 「新增一项」时必填的字段（页面据此标必填并拦提交）
            node["item_required"] = list(REQUIRED_ITEM_FIELDS.get(path, []))
        elif type_name == "list" and isinstance(value, (list, tuple)):
            node["items"] = self._build_list_items(path, value, annotation)
        elif type_name == "tuple" and isinstance(value, (list, tuple)):
            # 用**掩码后**的值拆位置——密码位在页面上是空的
            node["fields"] = self._build_tuple_fields(path, annotation, node["value"])
        options = _enum_options(annotation)
        if options:
            node["options"] = options
        # 动态枚举：取值集合在运行时才确定（如界面语言 = 已注册的 i18n 语言）
        if path in DYNAMIC_ENUM_PATHS:
            node["options"] = self._dynamic_options(path, node.get("value"))
            node["type"] = "enum"
        # 特殊控件声明（如 ANSI 样式字段 → 颜色选择器）
        if path in COLOR_WIDGET_PATHS:
            node["widget"] = "ansi_color"
        if path in WIDGET_PATHS:
            node["widget"] = WIDGET_PATHS[path]
        if path in NUMERIC_UI_HINTS:
            node.update(NUMERIC_UI_HINTS[path])
        # list[Literal[...]]：把元素枚举选项外露给前端 multi_select
        if type_name == "list":
            item_annotation = get_args(_strip_annotated(_split_optional(annotation)[0]))
            item_ann = item_annotation[0] if item_annotation else None
            item_options = _enum_options(item_ann) if item_ann is not None else None
            if item_options:
                node["options"] = item_options
        return node

    def _dynamic_options(self, path: str, current_value: Any) -> List[str]:
        """动态枚举字段的选项列表。

        除了提供函数给出的选项，还要**兜住当前值**：用户配置里可能留着
        一个已经不被支持的旧值（或手写值）——不把它放进选项，下拉框会显示空白，
        用户看不出当前是什么。
        """
        provider = DYNAMIC_ENUM_PATHS[path]
        options = [str(item) for item in provider()]
        current = current_value if isinstance(current_value, str) else ""
        if current and current not in options:
            options.append(current)
        return options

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
            # 值类型要带上：``Dict[str, Tuple[...]]``（角色信息）必须按位置拆开，
            # 否则只能看到一整个数组。
            children.append(self._build_node(child_path, str(key), item, annotation=value_type))
        return children

    def _tuple_field_descriptors(self, path: str, annotation: Any, *, item: bool = False) -> List[Dict[str, Any]]:
        """元组型值的**位置字段清单**（角色信息 = 登录名 / 密码 / 脚本）。

        「新增一项」要按这个清单渲染表单——和模型型容器用 ``item_fields`` 一个路子。
        """
        field_name = _tuple_field_name(path, item=item)
        labels = TUPLE_FIELD_LABELS.get(field_name, {})
        secrets = TUPLE_SECRET_POSITIONS.get(field_name, ())
        fields: List[Dict[str, Any]] = []
        for index, arg in _tuple_positions(annotation):
            descriptor: Dict[str, Any] = {
                "name": str(index),
                "label": labels.get(index) or f"第 {index + 1} 项",
                "type": _type_name(arg),
                "optional": _split_optional(arg)[1],
                "secret": index in secrets,
                "default": None,
            }
            options = _enum_options(arg)
            if options:
                descriptor["options"] = options
            fields.append(descriptor)
        return fields

    def _build_tuple_fields(self, path: str, annotation: Any, value: Any) -> List[Dict[str, Any]]:
        """元组型值的**位置字段**（带当前值）——值已掩码，密码位是空的。"""
        descriptors = self._tuple_field_descriptors(path, annotation, item=True)
        values = value if isinstance(value, list) else []
        for descriptor in descriptors:
            index = int(descriptor["name"])
            descriptor["value"] = values[index] if index < len(values) else None
        return descriptors

    def _item_defaults(self, path: str, value_type: Any) -> Dict[str, Any]:
        """「新增一项」时各字段的**初始值**。

        模型型容器优先取「默认参数段」的值（``sessions`` 新增一项 → 取 ``default``
        段，即新建会话的初始值），没覆盖到的字段回落到模型默认值。
        """
        if not (isinstance(value_type, type) and issubclass(value_type, BaseModel)):
            return {}
        values: Dict[str, Any] = {}
        provider = ITEM_DEFAULTS_PROVIDER.get(path)
        if provider:
            source = getattr(self.settings, provider, None)
            if isinstance(source, BaseModel):
                dump = source.model_dump(mode="json")
                for name in value_type.model_fields:
                    if name in dump:
                        values[name] = dump[name]
        for name, field_info in value_type.model_fields.items():
            if name not in values:
                values[name] = self._default_value(field_info)
        return _mask_secrets(values, path)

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
            existing_container = getattr(owner, label, None)
            known_keys = (
                set(value_type.model_fields)
                if isinstance(value_type, type) and issubclass(value_type, BaseModel)
                else None
            )
            persist_items = []
            for key, item in value.items():
                if known_keys is not None and key not in known_keys:
                    continue
                child_path = f"{path}.{key}"
                if isinstance(existing_container, dict):
                    # 元组型容器项（角色信息）：密码位留空 = 保留原值
                    item = self._merge_tuple_secrets(existing_container, key, item, child_path)
                persist_items.append((child_path, _to_json(self._validate(value_type, item, child_path))))
        else:
            persist_items = [(path, _to_json(validated))]
        return _WriteTarget(
            path=path,
            kind="field",
            owner=owner,
            key=label,
            value=validated,
            requires_restart=path == "fastapi"
            or path.startswith("fastapi.")
            or path == "memory"
            or path.startswith("memory."),
            persist_items=persist_items,
        )

    def _container_item_target(self, owner: Dict[str, Any], key: str, value_type: Any, value: Any, path: str) -> _WriteTarget:
        """容器项（``sessions.pkuxkx`` 等）：整项写入。

        - **已存在**：把传入的 dict 与现有项**合并**（部分更新不丢同名字段），
          落盘时按传入的键**逐个写**，不冲掉用户写在同一项里的注释；
        - **不存在**：整项写入，落盘时也逐键写（写盘器会补出缺失的父链）。

        **只写用户填了的字段**：提交体里没有的键不落盘——加载时由 pydantic
        补模型默认值（配置页的「新增一项」允许留空，留空即「用默认值」）。
        新增项若一个字段都没填，落盘成**空块**（``sessions.x: {}``）——
        否则文件里没有这个键，重启后该项直接消失。
        """
        if isinstance(value, dict):
            merged_value = value
            is_new = key not in owner
            if not is_new and isinstance(owner[key], BaseModel):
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
            if is_new and not persist_items:
                # 一项都没填：留个空块，保证这一项在文件里存在
                persist_items = [(path, {})]
        else:
            merged_value = self._merge_tuple_secrets(owner, key, value, path)
            validated = self._validate(value_type, merged_value, path)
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

    def _merge_tuple_secrets(
        self,
        container: Dict[str, Any],
        key: str,
        value: Any,
        path: str,
    ) -> Any:
        """元组型容器项的「只写不读」位置：提交空值 = **保留原值**。

        角色信息 = ``(登录名, 密码, 脚本)``：密码位页面永远回显为空，
        用户改登录名时会把密码位一起提交——留空必须表示「不改」，
        而不是把密码抹成空串。
        """
        field_name = _tuple_field_name(path, item=True)
        secrets = TUPLE_SECRET_POSITIONS.get(field_name, ())
        if not secrets or not isinstance(value, (list, tuple)):
            return value
        existing = container.get(key) if isinstance(container, dict) else None
        if not isinstance(existing, (list, tuple)):
            return value
        merged = list(value)
        for index in secrets:
            if index >= len(merged):
                continue
            if merged[index] in ("", None) and index < len(existing) and existing[index] not in ("", None):
                merged[index] = existing[index]
        return merged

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

    # ── 格式转换 ──────────────────────────────────────────────────────

    def convert_format(self, target_format: str) -> Dict[str, Any]:
        """把用户配置文件在 YAML（``pymud.yaml``）与 JSON（``pymud.cfg``）之间转换。

        语义：

        - 读取当前落盘文件（不存在时视为空映射 ``{}``），按目标格式整份写出；
        - 目标文件名固定为 :data:`CONFIG_TARGET_FILENAMES` 里的名字——
          ``pymud.yml`` / ``pymud.json`` 只能作为源，不会成为目标；
        - 成功后移除同目录下其余候选配置文件（原格式文件与旧别名）；
        - **生效配置保持不变**，只把后续落盘目标切到新文件，并刷新来源快照。
        """
        fmt = str(target_format or "").strip().lower()
        if fmt not in CONFIG_TARGET_FILENAMES:
            raise ConfigError(
                ERR_VALUE_INVALID,
                f"不支持的目标格式: {target_format}（仅支持 yaml / json）",
            )
        directory = self.write_path.parent
        target_path = directory / CONFIG_TARGET_FILENAMES[fmt]
        if target_path.resolve() == self.write_path.resolve():
            raise ConfigError(
                ERR_VALUE_INVALID,
                f"配置文件已经是目标格式（{CONFIG_TARGET_FILENAMES[fmt]}），无需转换",
            )

        source_path = self.write_path
        try:
            if source_path.exists():
                data = Settings._read_file_to_dict(source_path)
            else:
                data = {}
        except Exception as exc:
            raise ConfigError(ERR_CONFIG_FILE, f"读取配置文件失败: {exc}") from exc
        if not isinstance(data, dict):
            raise ConfigError(ERR_CONFIG_FILE, "配置文件根节点必须是映射")

        try:
            _persist_write_document(target_path, fmt, data)
        except Exception as exc:
            raise ConfigError(ERR_VALUE_INVALID, f"写入配置文件失败: {exc}") from exc

        removed: List[Path] = []
        for name in CONFIG_FILENAMES:
            candidate = directory / name
            if candidate.resolve() == target_path.resolve() or not candidate.exists():
                continue
            try:
                candidate.unlink()
            except OSError as exc:
                raise ConfigError(
                    ERR_VALUE_INVALID,
                    f"已写入 {target_path.name}，但移除旧配置 {candidate.name} 失败: {exc}",
                ) from exc
            removed.append(candidate)

        self.write_path = target_path
        self.write_format = fmt
        if self.source is not None:
            # 来源快照同步指向新文件：后续重载 / 来源徽标都基于新路径
            self.source = replace(self.source, user_path=target_path, user=data)
        self.generation += 1
        return {
            "write_path": str(target_path),
            "write_format": fmt,
            "removed": [str(item) for item in removed],
            "generation": self.generation,
        }

    # ── 重载 ──────────────────────────────────────────────────────────

    def reload(self) -> Dict[str, Any]:
        """重读配置文件 → 深合并 → 校验 → **就地**写回生效配置。

        返回变更的路径列表。配置文件读失败或校验失败时抛
        :class:`ConfigError`（``23505``），内存保持原状。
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
