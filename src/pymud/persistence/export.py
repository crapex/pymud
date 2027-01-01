"""导出序列化：把回查事件渲染成 ``ansi`` / ``txt`` / ``json`` 三种文本。

- ``ansi``：保留 ESC 与换行（``server_text`` 原样输出 ``raw``），与前端「复制 ANSI」同粒度；
- ``txt``：去 ANSI 的可见文本；
- ``json``：``[{seq, ts, kind, payload}]`` 结构化。
"""
from __future__ import annotations

import json
import re
from typing import Any

#: 导出格式集合
EXPORT_FORMATS = ("ansi", "txt", "json")

_ANSI_RE = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC
    r"|\x1b\[[0-9;?]*[ -/]*[@-~]"  # CSI
    r"|\x1b[@-Z\\-_]"  # 其它两字节转义
)


def strip_ansi(text: str) -> str:
    """去掉 ANSI 转义序列，只留可见文本。"""
    return _ANSI_RE.sub("", text)


def _value(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, (str, int, float, bool)):
        return str(v)
    try:
        return json.dumps(v, ensure_ascii=False)
    except (TypeError, ValueError):
        return repr(v)


def _info_line(caption: str, message: str) -> str:
    title = f"〔{caption}〕" if caption else ""
    return f"{title}{message}\n"


def _json_text(v: Any) -> str:
    """组合对象 → 紧凑 JSON 文本。

    与前端终端显示（``JSON.stringify``）保持同一形态：同样的内容、同样的字节，
    导出文本与屏幕内容可直接比对。
    """
    try:
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return repr(v)


def item_to_ansi(item: dict[str, Any]) -> str:
    """单条事件 → 保留 ANSI 的文本。"""
    kind = item.get("kind")
    payload = item.get("payload") or {}
    if kind == "server_text":
        return str(payload.get("raw") or "")
    if kind == "client_input":
        return f"{payload.get('text', '')}\n"
    if kind == "info":
        return _info_line(str(payload.get("caption") or ""), str(payload.get("message") or ""))
    if kind == "server_gmcp":
        return f"〔GMCP〕{payload.get('name', '')}: {_value(payload.get('data'))}\n"
    if kind in ("server_msdp", "server_mssp"):
        # 组合对象载荷：整个 data 字典转成 JSON 整块显示
        prefix = "MSDP" if kind == "server_msdp" else "MSSP"
        return f"〔{prefix}〕{_json_text(payload.get('data') or {})}\n"
    if kind == "watcher_fired":
        delta = payload.get("delta")
        delta_text = f" ({delta})" if delta is not None else ""
        group = f"[{payload.get('group')}] " if payload.get("group") else ""
        message = (
            f"{group}{payload.get('watcher_id', '?')} {payload.get('key', '?')} "
            f"{payload.get('change', '')} {_value(payload.get('old_value'))}→"
            f"{_value(payload.get('new_value'))}{delta_text}"
        )
        return _info_line("WATCHER", message)
    if kind == "connection_opened":
        detail = " ".join(
            part
            for part in (
                f"local={payload.get('local_addr')}" if payload.get("local_addr") else "",
                f"proxy={payload.get('proxy')}" if payload.get("proxy") else "",
            )
            if part
        )
        return _info_line("连接", detail)
    if kind == "connection_closed":
        reason = payload.get("reason") or ""
        clean = bool(payload.get("clean"))
        return _info_line("断开", f"reason={reason} clean={str(clean).lower()}")
    if kind == "logger_log":
        content = str(payload.get("content") or "")
        return content if content.endswith("\n") else content + "\n"
    return json.dumps(payload, ensure_ascii=False) + "\n"


def item_to_text(item: dict[str, Any]) -> str:
    """单条事件 → 去 ANSI 的可见文本。"""
    kind = item.get("kind")
    payload = item.get("payload") or {}
    if kind == "server_text" and payload.get("plain") is not None:
        raw = str(payload.get("plain") or "")
        # plain 已去 ANSI；补回是否带行尾的语义：保留 raw 的换行（plain 由正则替换后仍保留 \n）
        return raw
    return strip_ansi(item_to_ansi(item))


def render_export(items: list[dict[str, Any]], fmt: str) -> tuple[str, str, str]:
    """渲染导出内容；返回 ``(content, media_type, extension)``。

    ``fmt`` 取值见 :data:`EXPORT_FORMATS`，非法时抛 ``ValueError``。
    """
    if fmt not in EXPORT_FORMATS:
        raise ValueError(f"format 非法：{fmt}")
    if fmt == "json":
        content = json.dumps(items, ensure_ascii=False, indent=2)
        return content, "application/json", "json"
    if fmt == "ansi":
        content = "".join(item_to_ansi(item) for item in items)
        return content, "text/plain; charset=utf-8", "ansi"
    content = "".join(item_to_text(item) for item in items)
    return content, "text/plain; charset=utf-8", "txt"


#: 结构化数据源（服务端日志 / 广播历史）支持的导出格式
STRUCTURED_EXPORT_FORMATS = ("json", "txt")


def render_logs_export(items: list[dict[str, Any]], fmt: str) -> tuple[str, str, str]:
    """渲染服务端日志导出内容；仅支持 json / txt。"""
    if fmt not in STRUCTURED_EXPORT_FORMATS:
        raise ValueError(f"format 非法：{fmt}")
    if fmt == "json":
        return json.dumps(items, ensure_ascii=False, indent=2), "application/json", "json"
    lines: list[str] = []
    for item in items:
        ts = item.get("created_at") or ""
        level = item.get("level") or ""
        logger = item.get("logger") or ""
        message = item.get("message") or ""
        suffix = f" (request_id={item.get('request_id')})" if item.get("request_id") else ""
        lines.append(f"[{ts}] {level} {logger}: {message}{suffix}\n")
        exc = item.get("exc_text")
        if exc:
            lines.append(str(exc).rstrip("\n") + "\n")
    return "".join(lines), "text/plain; charset=utf-8", "txt"


def render_broadcast_export(items: list[dict[str, Any]], fmt: str) -> tuple[str, str, str]:
    """渲染广播历史导出内容；仅支持 json / txt。"""
    if fmt not in STRUCTURED_EXPORT_FORMATS:
        raise ValueError(f"format 非法：{fmt}")
    if fmt == "json":
        return json.dumps(items, ensure_ascii=False, indent=2), "application/json", "json"
    lines: list[str] = []
    for item in items:
        ts = item.get("timestamp") or ""
        panel = item.get("panel") or ""
        session = item.get("session") or ""
        text = item.get("text") or ""
        lines.append(f"[{ts}] [{panel}] {session}: {text}\n")
    return "".join(lines), "text/plain; charset=utf-8", "txt"
