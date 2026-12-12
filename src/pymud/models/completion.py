"""命令补全契约：候选项、预测函数返回类型、REST 响应负载。

三方角色（详见 ``pymud/AGENTS.md``「命令补全契约」）：

- **脚本作者**通过 ``Session.setCompletionPredictor`` 注册预测函数，返回
  ``CompletionResult``（候选 + 行为策略），或简写形态 ``list[str]`` /
  ``list[dict]`` / ``list[CompletionItem]``。
- **服务端端点**（``providers/sessions.py`` 的 ``/complete``）消费预测结果、
  合并历史候选、解析出最终策略后下发 ``CompletionResponse``。
- **前端**只消费 ``CompletionResponse``：候选列表 + 两个行为开关。

``CompletionResult`` 与 ``CompletionResponse`` 刻意分成两个类：前者是预测函数
表达的**意图**（策略字段可能"未指定"），后者是端点解析后的**决议**（策略字段
一定是确定值）。合并成一个类会让前端拿到 ``None`` 策略、再自己兜一层默认值。

策略字段三态（``None`` = 未指定）用于支撑优先级链::

    预测函数显式值 > Settings.client.frontend.completion.* > 框架兜底
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field


class CompletionItem(BaseModel):
    """一条补全候选。"""

    model_config = ConfigDict(extra="ignore")

    text: str = Field(..., description="选中后写入输入框的文本")
    replace_from: int = Field(
        0, description="替换起点（相对输入行起点的下标，0 = 整行替换）"
    )
    display: Optional[str] = Field(None, description="面板显示文本；缺省用 text")
    source: Literal["predict", "history"] = Field(
        "predict", description="候选来源：预测函数产出 / 历史命令匹配"
    )


class CompletionResult(BaseModel):
    """补全预测函数的返回：候选 + 行为策略。

    三个策略字段都是三态（``None`` = 未指定），端点按优先级链解析成确定值：

    - ``include_history``：是否并入历史前缀匹配（``False`` = 只给预测候选）
    - ``auto_show``：前端是否**自动弹出**候选面板
    - ``digit_select``：数字键 1-9 是否被候选占用（``False`` = 数字正常进输入框）
    """

    model_config = ConfigDict(extra="ignore")

    items: List[CompletionItem] = Field(default_factory=list, description="预测候选")
    include_history: Optional[bool] = Field(
        None, description="是否并入历史前缀匹配；None = 用默认"
    )
    auto_show: Optional[bool] = Field(
        None, description="前端是否自动弹出候选面板；None = 用默认"
    )
    digit_select: Optional[bool] = Field(
        None, description="数字键 1-9 是否被候选占用；None = 用默认"
    )

    @classmethod
    def disabled(cls) -> "CompletionResult":
        """完全禁用本次补全：不给候选、不并历史、不自动弹、不抢数字键。"""
        return cls(
            items=[], include_history=False, auto_show=False, digit_select=False
        )

    @classmethod
    def passive(
        cls,
        items: Optional[List[CompletionItem]] = None,
        *,
        include_history: Optional[bool] = None,
        auto_show: Optional[bool] = None,
    ) -> "CompletionResult":
        """候选照给，但数字键不抢占——面板只作预览，数字正常进输入框。"""
        return cls(
            items=list(items or []),
            include_history=include_history,
            auto_show=auto_show,
            digit_select=False,
        )


class CompletionResponse(BaseModel):
    """``GET /api/v1/session/{name}/complete`` 的响应负载。

    只暴露前端真正要消费的两个行为开关；``include_history`` 是纯后端内部决策，
    不下发——前端判断"是否来自历史"靠候选项上的 ``source``。
    """

    items: List[CompletionItem] = Field(default_factory=list, description="补全候选")
    auto_show: bool = Field(True, description="前端是否自动弹出候选面板")
    digit_select: bool = Field(
        True, description="数字键 1-9 是否被候选占用（False = 数字正常进输入框）"
    )


# 预测函数的合法返回形态：CompletionResult 或三种列表简写。
CompletionPredictorInput = Union[
    CompletionResult,
    List[CompletionItem],
    List[Dict[str, Any]],
    List[str],
]
