"""命令补全的领域逻辑：预测结果归一化、策略解析、历史候选合并。

本模块只放纯函数（无 IO、无 FastAPI 依赖），便于单独测试；
端点编排见 ``providers/sessions.py``。

**导入方向约束**：本模块被 ``providers`` 与 ``core.session`` 引用，但它 import
``pymud.models``（契约 Model）——而 ``pymud.models.settings`` 又 import
``pymud.core.constants``。因此本模块**不得**在 ``pymud/core/__init__.py`` 里
被 eager 导入（否则形成 ``core.__init__ → core.completion → models.settings →
core.constants → core.__init__`` 的导入环）。需要时用
``from pymud.core.completion import ...`` 直接引用。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence

from pydantic import ValidationError

from pymud.models.completion import CompletionItem, CompletionResult
from pymud.models.settings import CompletionSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CompletionPolicy:
    """解析后的补全行为策略（三个字段都是确定值）。"""

    auto_show: bool
    digit_select: bool
    include_history: bool


def _coerce_item(candidate: Any) -> Optional[CompletionItem]:
    """把预测函数返回的单条候选归一化成 CompletionItem；非法条目返回 None。"""
    if isinstance(candidate, CompletionItem):
        return candidate
    if isinstance(candidate, str):
        return CompletionItem(text=candidate)
    if isinstance(candidate, dict):
        try:
            return CompletionItem.model_validate(candidate)
        except ValidationError as exc:
            logger.warning("补全预测函数返回非法条目: %r (%s)", candidate, exc)
            return None
    logger.warning("补全预测函数返回非法条目: %r", candidate)
    return None


def normalize_predictor_output(raw: Any) -> CompletionResult:
    """把预测函数的各种返回形态归一化成 CompletionResult。

    - ``CompletionResult`` → 原样返回（策略字段保持三态）
    - ``list`` → 逐条归一化成候选，非法条目跳过（warning），按 text 去重
    - 其它类型 → 记 error 日志并降级为空结果（调用方据此回落到"只并历史"）

    策略字段在 list 形态下全部为 ``None``（未指定），由端点按优先级链解析。
    """
    if isinstance(raw, CompletionResult):
        return raw

    if isinstance(raw, list):
        items: List[CompletionItem] = []
        seen: set[str] = set()
        for candidate in raw:
            item = _coerce_item(candidate)
            if item is None or item.text in seen:
                continue
            seen.add(item.text)
            items.append(item)
        return CompletionResult(items=items)

    logger.error(
        "补全预测函数返回值非法：期望 CompletionResult 或列表，实际为 %s",
        type(raw).__name__,
    )
    return CompletionResult()


def resolve_completion_policy(
    result: CompletionResult, defaults: CompletionSettings
) -> CompletionPolicy:
    """按优先级链解析策略：预测函数显式值 > Settings > 兜底。

    预测函数的策略字段是三态，``None`` 表示"未指定"，此时落到 Settings。
    """
    return CompletionPolicy(
        auto_show=(
            defaults.auto_show if result.auto_show is None else result.auto_show
        ),
        digit_select=(
            defaults.digit_select
            if result.digit_select is None
            else result.digit_select
        ),
        include_history=(
            defaults.include_history
            if result.include_history is None
            else result.include_history
        ),
    )


def merge_history_items(
    items: Sequence[CompletionItem],
    history: Sequence[str],
    prefix: str,
) -> List[CompletionItem]:
    """把历史前缀匹配项追加到预测候选之后（按 text 去重）。

    ``history`` 是会话的命令历史容器 —— 定容 FIFO（``RingBuffer[str]``）：
    正序为旧→新，``reversed()`` 为新→旧，与 ``/history`` 端点的「新→旧」口径一致。
    历史项一律标记 ``source="history"``。
    """
    merged: List[CompletionItem] = list(items)
    seen = {item.text for item in merged}
    for cmd in reversed(history):
        if cmd.startswith(prefix) and cmd not in seen:
            seen.add(cmd)
            merged.append(
                CompletionItem(text=cmd, replace_from=0, source="history")
            )
    return merged
