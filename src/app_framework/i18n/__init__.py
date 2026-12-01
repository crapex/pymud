"""国际化（i18n）消息体系。

提供按语言翻译消息键的能力，并通过 LocaleMiddleware 依据 accept-language
自动解析当前请求语言，使响应文案本地化。

P2 建议-5：清理 t() 函数内的 `text = text` no-op 语句。

使用示例（占位符参数化）
------------------------
消息文案使用 ``%(name)s`` 命名占位符（与 ``str % kwargs`` 一致），
通过 kwargs 注入当前业务值：

    # 1) 在错误处理里把当前用户名拼进消息
    raise HTTPException(
        status_code=401,
        detail=t("auth.user_not_found", username=payload.get("sub")),
    )
    # → zh-CN: 用户 ghost 不存在
    # → en-US: User not found: ghost

    # 2) 文件相关错误带文件名
    raise HTTPException(
        status_code=404,
        detail=t("files.not_found", name=filename),
    )

使用示例（通过 Python dict 注册翻译）
------------------------------------
业务模块在 ``__init__`` 里用 Python dict 定义翻译表，IDE 可跳转、可重构，
不必为每个 key 都开一个 JSON 文件：

    from app_framework.i18n import register_messages

    # 在业务模块启动时注册一次
    register_messages("zh-CN", {
        "biz.welcome": "欢迎 %(user)s",
        "biz.balance": "余额 %(amount)d 元",
    })
    register_messages("en-US", {
        "biz.welcome": "Welcome %(user)s",
        "biz.balance": "Balance: %(amount)d",
    })

    # 后续 t() 调用即可命中
    t("biz.welcome", locale="zh-CN", user="tom")   # → 欢迎 tom

``register_messages`` 既会合并进已有语言，也会为全新语言创建缓存项，
并使 ``get_supported_locales()`` 把它列为受支持语言。

使用示例（注册业务包自带的 messages 目录）
------------------------------------------
框架默认只读自己的 ``i18n/messages/`` 目录。业务包若自带
``<pkg>/i18n/messages/*.json``，用 :func:`register_messages_dir` 把该目录挂进来，
框架的 ``t()`` / :func:`get_supported_locales` 就会跨目录查找：

    # 在业务包 i18n 模块里注册一次（传 messages 目录或其父目录都行）
    register_messages_dir(Path(__file__).parent / "messages")

    t("Module.load.ok", locale="zh-CN", module="demo")  # → 模块 demo 加载成功

**合并优先级**：后注册的目录按 key 覆盖先注册的目录（业务可覆盖框架文案），
某个目录缺的 key 不会遮蔽其它目录里已有的同名 key。
"""
from __future__ import annotations

import json
import re
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Mapping

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

__all__ = [
    "DEFAULT_LOCALE",
    "LocaleMiddleware",
    "get_supported_locales",
    "parse_accept_language",
    "register_messages",
    "register_messages_dir",
    "t",
]

# 默认语言
DEFAULT_LOCALE = "zh-CN"
# 消息目录列表（首个是框架自带的，与本模块同级）；业务包可用 register_messages_dir 追加
_MESSAGES_DIRS: list[Path] = [Path(__file__).resolve().parent / "messages"]
# 请求级当前语言（由 LocaleMiddleware 在每次请求中设置）
_current_locale: ContextVar[str] = ContextVar("af_current_locale", default=DEFAULT_LOCALE)
# 缓存：locale -> {消息键: 文案}
_cache: dict[str, dict[str, str]] = {}

# 无转换说明符的命名占位符（如 "%(name)"）：``str %`` 会直接抛 ValueError，
# 用它在 t() 的兜底路径上做字面替换，避免未替换的占位符泄漏给用户。
_BARE_NAMED_RE = re.compile(r"%\((\w+)\)(?![srd%])")


def register_messages_dir(path: str | Path) -> None:
    """把一个业务包的消息目录追加到框架的消息搜索路径。

    参数:
        path: ``messages`` 目录本身，或它的父目录（父目录下存在 ``messages``
              子目录时自动下钻一级）。

    行为:
        - 路径经 ``resolve()`` 归一化后**去重**，可安全重复调用。
        - **清空消息缓存**，已加载过的语言会按新目录列表重新合并。
        - 合并顺序即注册顺序：**后注册的目录按 key 覆盖先注册的目录**，
          业务包因此可以覆盖框架内置文案。

    示例::

        register_messages_dir(Path(__file__).parent / "messages")
    """
    resolved = Path(path).expanduser().resolve()
    # 宽容：传了 messages 的父目录就自动下钻一级（父目录下没有 messages 才保持原样）
    nested = resolved / "messages"
    if nested.is_dir():
        resolved = nested
    if resolved in _MESSAGES_DIRS:
        return
    _MESSAGES_DIRS.append(resolved)
    # 已缓存的语言需要按新的目录列表重新合并，否则看不到新注册的文案
    _cache.clear()


def get_supported_locales() -> list[str]:
    """返回支持的语言代码列表。

    包含三类来源：
      - **所有已注册目录**下的 JSON 文件名（如 ``zh-CN.json`` → ``zh-CN``）。
      - 通过 :func:`register_messages` 在运行时注册的 locale（无对应 JSON 文件）。
    """
    locales: set[str] = set()
    for directory in _MESSAGES_DIRS:
        if directory.is_dir():
            for p in directory.glob("*.json"):
                locales.add(p.stem)
    # 把运行时通过 Python dict 注册的语言也纳入
    locales.update(_cache.keys())
    if not locales:
        # 至少保留默认语言，避免空列表
        locales.add(DEFAULT_LOCALE)

    return sorted(locales)


def register_messages(locale: str, messages: Mapping[str, str]) -> None:
    """把 Python 格式的翻译表合并进指定语言的缓存。

    与 ``dict.update`` 语义一致：相同 key 会被覆盖，新增 key 会追加。
    对一个尚未加载过的 locale 调用时，会自动创建空缓存后再合并。

    业务场景：业务模块在 ``__init__`` / 启动钩子里用 Python dict 定义翻译，
    让消息与代码一起演进；也可用于运行时灰度替换某个 key 的文案。

    参数:
        locale:   目标语言代码，如 ``"zh-CN"``、``"en-US"``、``"ja-JP"``。
        messages: ``{消息键: 模板文案}`` 字典。模板中可用 ``%(name)s`` 占位符。

    示例:

        register_messages("zh-CN", {"biz.welcome": "欢迎 %(user)s"})
        t("biz.welcome", locale="zh-CN", user="tom")  # → 欢迎 tom
    """
    if not locale:
        raise ValueError("locale 不能为空")
    bucket = _cache.get(locale)
    if bucket is None:
        # 该语言从未加载过（包括 JSON 文件），先按需加载 JSON 再合并
        bucket = _load_messages(locale)
    bucket.update(messages)


def _load_messages(locale: str) -> dict[str, str]:
    """加载指定语言的消息表（带缓存）。

    按 :data:`_MESSAGES_DIRS` 的注册顺序**依次合并**所有目录下的
    ``{locale}.json``：后注册的目录按 key 覆盖先注册的目录；某个目录没有的 key
    不会遮蔽其它目录里已有的同名 key。任一文件解析失败只跳过该文件，不影响其余。
    """
    if locale in _cache:
        return _cache[locale]
    messages: dict[str, str] = {}
    for directory in _MESSAGES_DIRS:
        path = directory / f"{locale}.json"
        if not path.is_file():
            continue
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            # 解析失败则跳过该目录（调用方会走 key 回退）
            continue
        if isinstance(loaded, dict):
            messages.update(loaded)
    _cache[locale] = messages
    return messages


def _substitute_bare_placeholders(text: str, kwargs: Mapping[str, Any]) -> str:
    """把无转换说明符的 ``%(name)`` 占位符替换成 ``str(kwargs[name])``。

    ``str %`` 无法处理 ``%(name)``（缺转换说明符会抛 ValueError），但把它原样
    返回给用户等于泄漏内部模板。kwargs 里没有的名字保持原样（沿用不抛
    KeyError的契约）；值无法转成字符串时也保持原样。
    """
    def _replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in kwargs:
            return match.group(0)
        try:
            return str(kwargs[name])
        except Exception:  # pragma: no cover - __str__ 抛异常的极端情况
            return match.group(0)

    return _BARE_NAMED_RE.sub(_replace, text)


def t(key: str, locale: str | None = None, **kwargs: Any) -> str:
    """按语言翻译消息键。

    参数:
        key:    消息键，如 'auth.invalid_credentials'。
        locale: 目标语言；为空时取请求级当前语言（默认 DEFAULT_LOCALE）。
        kwargs: 用于 % 格式化消息中的 ``%(name)s`` 命名占位符。
                例：``t("auth.user_not_found", username="ghost")`` →
                ``"用户 ghost 不存在"``。

    返回:
        翻译后的文案；若各级均无对应文案，则回退到 key 本身。
        kwargs 缺失时保留模板原样（不抛 KeyError）。
    本函数**不会向外抛异常**：``%`` 格式化失败（如模板写成缺说明符的
    ``%(name)``）时降级为对无说明符占位符的字面替换，仍无法替换才回退原文。
    """
    effective = locale or _current_locale.get()
    messages = _load_messages(effective)
    text = messages.get(key)
    if text is None:
        # 先回退到默认语言，再缺失则回退到 key 本身
        if effective != DEFAULT_LOCALE:
            text = _load_messages(DEFAULT_LOCALE).get(key)
        if text is None:
            text = key
    if kwargs:
        # 允许消息中携带命名占位符，如 "用户 %(name)s 不存在"
        try:
            text = text % kwargs
        except (KeyError, TypeError, ValueError):
            # 模板写法异常时降级为字面替换，避免把未替换的 %(name) 泄漏给用户；
            # 没有可替换的名字就保留原文（仍不抛异常）
            text = _substitute_bare_placeholders(text, kwargs)
    return text


def parse_accept_language(
    header: str | None, default_locale: str = DEFAULT_LOCALE
) -> str:
    """从 Accept-Language 头解析出最匹配的内置语言。

    参数:
        header:         原始 Accept-Language 头字符串。
        default_locale: 无法匹配时的默认语言。
    返回:
        内置支持的语言代码（精确匹配优先，其次按语言段匹配）。
    """
    supported = set(get_supported_locales())
    if not header:
        return default_locale
    # 解析 q 质量值并排序（q 越大优先级越高）
    candidates: list[tuple[float, str]] = []
    for part in header.split(","):
        part = part.strip()
        if not part:
            continue
        seg = part.split(";")
        lang = seg[0].strip().lower()
        q = 1.0
        for extra in seg[1:]:
            extra = extra.strip()
            if extra.startswith("q="):
                try:
                    q = float(extra[2:])
                except ValueError:
                    q = 1.0
        candidates.append((q, lang))
    candidates.sort(key=lambda x: x[0], reverse=True)
    for _q, lang in candidates:
        # 精确匹配（如 en-US == en-US）
        if lang in supported:
            return lang
        # 语言段匹配（如 en 命中 en-US）
        base = lang.split("-")[0]
        for sup in supported:
            if sup.split("-")[0] == base:
                return sup
    return default_locale


class LocaleMiddleware(BaseHTTPMiddleware):
    """依据 Accept-Language 解析当前请求语言并写入请求上下文。

    中间件在每次请求中解析语言，存入 request.state.locale 与请求级
    ContextVar，使路由处理函数中调用 t() 时无需显式传 locale。
    """

    def __init__(self, app: Any, default_locale: str = DEFAULT_LOCALE) -> None:
        super().__init__(app)
        self.default_locale = default_locale

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        # 解析当前请求语言（Accept-Language -> 内置语言）
        locale = parse_accept_language(
            request.headers.get("accept-language"), self.default_locale
        )
        request.state.locale = locale
        token = _current_locale.set(locale)
        try:
            response = await call_next(request)
        finally:
            # 请求结束重置 ContextVar，避免污染后续请求
            _current_locale.reset(token)
        return response
