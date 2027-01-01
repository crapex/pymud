"""MCP Prompts：面向脚本编写 / 输出分析 / 触发器调试的提示词模板。"""
from __future__ import annotations

from typing import Any

from pymud.mcp.resources import read_help_text
from pymud.mcp.runtime import McpRuntime


def register_prompts(server: Any, runtime: McpRuntime) -> None:
    """把提示词模板注册到 MCPServer。"""

    @server.prompt(
        name="analyze_session_output",
        description="分析指定会话（或给定文本）的最近输出，定位问题与下一步操作",
    )
    async def analyze_session_output(
        session_name: str | None = None, focus: str = ""
    ) -> str:
        context = ""
        if session_name:
            session = runtime.app.pymud.sessions.get(session_name)
            if session is not None:
                data = runtime.read_output(session, lines=100)
                context = "\n".join(data["lines"])
        focus_line = f"请重点关注：{focus}\n" if focus else ""
        return (
            "你是 PyMUD 会话分析助手。请基于以下终端输出，概括当前状态、"
            "指出异常或待处理的提示，并给出下一步可执行的 MUD 命令建议。\n"
            f"{focus_line}\n--- 会话输出 ---\n{context or '(无可用输出)'}\n"
        )

    @server.prompt(
        name="write_pymud_script",
        description="编写 PyMUD 脚本（自动注入对应帮助文档片段作为上下文）",
    )
    async def write_pymud_script(topic: str = "scripting/execution-api") -> str:
        try:
            doc = read_help_text(topic)
        except Exception:  # noqa: BLE001 - 文档缺失时仍给出通用提示
            doc = "(对应帮助文档不可用)"
        return (
            "你是 PyMUD 脚本编写助手。请根据以下帮助文档片段，"
            "使用 PyMUD 的装饰器 / 对象 API 编写可运行的脚本，并说明如何加载与验证。\n"
            f"帮助主题：{topic}\n\n--- 文档片段 ---\n{doc}\n"
        )

    @server.prompt(
        name="debug_trigger",
        description="调试触发器 / 正则匹配（给出模式与样例文本，定位匹配问题）",
    )
    async def debug_trigger(pattern: str, sample: str) -> str:
        return (
            "你是 PyMUD 触发器调试助手。请分析下面的匹配模式与样例文本，"
            "说明是否匹配、捕获组是什么，并给出修正建议与可用的 PyMUD Trigger 写法。\n"
            f"模式：{pattern}\n样例文本：\n{sample}\n"
        )
