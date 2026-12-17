"""落库前的裁剪 / 脱敏 / 编码纯函数。"""
from __future__ import annotations

import fnmatch
import json
import pickle
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from pymud.models.trace import ClientInput, ServerText, Trace, jsonable

#: 变量 preview 列的最大长度（仅供人类/编辑器查看，不参与恢复）
_PREVIEW_MAX = 200


def encode_trace(
    trace: Trace,
    *,
    store_display: bool,
    exclude_kinds: Iterable[str],
    password: str | None,
) -> tuple[int, int, str, str] | None:
    """把 Trace 编码成 ``(seq, ts_ns, kind, payload_json)``；被排除的 kind 返回 None。

    - ``store_display=False``：裁掉 ``ServerText.display``（trigger 改写 / beautify
      结果不留存，按 raw 重算 ``plain``）；
    - ``password`` 非空：``ClientInput.text`` 中出现的密码替换为 ``***``
      （自动登录命令会把密码写进 trace）。
    """
    payload = trace.payload
    kind = payload.kind
    if exclude_kinds and kind in exclude_kinds:
        return None

    if isinstance(payload, ServerText) and not store_display:
        payload = payload.model_copy(update={"display": None})

    if isinstance(payload, ClientInput) and password and password in payload.text:
        payload = payload.model_copy(update={"text": payload.text.replace(password, "***")})

    return (trace.seq, trace.timestamp_ns, kind, payload.model_dump_json())


def encode_variable(value: Any) -> tuple[bytes, str]:
    """变量值编码：pickle BLOB（保类型）+ 可读 preview 文本。"""
    blob = pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)
    try:
        preview = json.dumps(jsonable(value), ensure_ascii=False)
    except Exception:  # noqa: BLE001 - preview 只是展示，失败退回 repr
        preview = repr(value)
    if len(preview) > _PREVIEW_MAX:
        preview = preview[: _PREVIEW_MAX - 3] + "..."
    return blob, preview


def filter_variables(
    variables: Mapping[str, Any], patterns: Sequence[str] | None
) -> dict[str, Any]:
    """按变量名通配黑名单过滤（如 ``*password*``）。"""
    pats = [p for p in (patterns or ()) if p]
    if not pats:
        return dict(variables)
    return {
        key: value
        for key, value in variables.items()
        if not any(fnmatch.fnmatchcase(key, pattern) for pattern in pats)
    }
