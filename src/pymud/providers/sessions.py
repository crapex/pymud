"""会话管理 REST 端点。

挂在 ``/api/v1/session`` 下的会话详情路由统一归于本文件：
- 已实现：会话参数 / 连接状态 / 历史 / 补全
- 501 骨架：事件回查 / 脚本清单 / 脚本重载（TODO v0.2 议题）

全部端点受 ``Depends(get_current_user)`` 守卫（未登录 401）。
"""
from __future__ import annotations

import asyncio
import logging
import json
from itertools import islice
from typing import TYPE_CHECKING, Annotated, Any, Dict, Optional

from fastapi import Body, Depends, HTTPException, Query

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.models import User
from app_framework.response import ApiResponse, fail, ok

from pymud.core.completion import (
    merge_history_items,
    normalize_predictor_output,
    resolve_completion_policy,
)
from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.i18n import t
from pymud.models.completion import CompletionResponse, CompletionResult
from pymud.models.sessions import SessionParamsResponse, TriggerTestRequest
from pymud.models.settings import Settings

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp


class SessionProvider(RouterProvider):
    """会话详情 REST 端点（挂载在 /api/v1/session）。"""

    def __init__(self, app: PymudFastAPIApp, settings: Settings) -> None:
        # 必须先赋额外参数再 super().__init__()：基类 __init__ 末尾会调
        # register_endpoints()，端点体里会读 self.fastapi / self.settings
        self.fastapi = app
        self.settings = settings
        self.pymud = app.pymud
        # 元数据走 super 注入
        super().__init__(prefix="/api/v1/session", tags=["session"])

    def register_endpoints(self) -> None:
        """把会话管理端点注册到 ``self.router``。"""
        router = self.router

        @router.get("/{name}/params", response_model=ApiResponse[SessionParamsResponse])
        async def get_session_params(name: str, user: User = Depends(get_current_user)) -> ApiResponse:
            """读取会话连接参数，不暴露登录凭据。"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            ctx = session.context
            return ok(SessionParamsResponse(
                name=ctx.name or name,
                host=ctx.server.host,
                port=ctx.server.port,
                encoding=ctx.server.encoding,
                encoding_errors=ctx.server.encoding_errors,
                scripts=list(ctx.scripts),
                client=ctx.client,
                address=ctx.address,
            ))

        @router.get("/{name}/connected", response_model=ApiResponse[bool])
        async def is_session_connected(name: str, user: User = Depends(get_current_user)) -> ApiResponse:
            """读取会话当前的连接状态（true=已连上服务器）。"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            return ok(session.connected)

        @router.get("/{name}/history", response_model=ApiResponse[Dict[str, Any]])
        async def get_session_history(
            name: str,
            limit: Optional[int] = None,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """读取命令行历史：新→旧，缺省条数由客户端配置决定。"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            count = session.context.client.history_popup_records if limit is None else limit
            # commandHistory 是定容 FIFO（RingBuffer）：reversed() 为新→旧。
            # 用 islice 只取前 count 条，避免把整份历史物化成 list。
            items = list(islice(reversed(session.commandHistory), count)) if count > 0 else []
            return ok({"items": items})

        @router.post("/{name}/history/remove", response_model=ApiResponse[Dict[str, Any]])
        async def remove_session_history_item(
            name: str,
            payload: Dict[str, Any] = Body(...),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """按条目文本从命令历史移除，匹配到的全部移除（历史可能有重复）。

            只动本端点：/history 与 /complete 的路径、方法、返回结构保持不变。
            """
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                )

            text = str(payload.get("text") or "")
            # commandHistory 是 RingBuffer（定容 FIFO），没有 __setitem__ ——
            # 用 clear + extend 原地重建（对 list 假身同样成立）。
            history = session.commandHistory
            before = len(history)
            kept = [cmd for cmd in history if cmd != text]
            history.clear()
            history.extend(kept)
            return ok({"removed": before - len(history)})

        @router.get(
            "/{name}/complete",
            response_model=ApiResponse[CompletionResponse],
            response_model_exclude_none=True,
        )
        async def complete_session_command(
            name: str,
            prefix: str = "",
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """命令补全：预测函数优先，历史前缀匹配在后，按 text 去重。

            行为策略（auto_show / digit_select）由预测函数的 ``CompletionResult``
            决定，缺省回落到 ``Settings.client.frontend.completion``：
            优先级链 = 预测函数显式值 > Settings > 兜底。
            """
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            defaults = self.settings.client.frontend.completion

            if not prefix:
                # 空输入没有可补的东西，预测函数不调用；但策略照常下发。
                return ok(
                    CompletionResponse(
                        items=[],
                        auto_show=defaults.auto_show,
                        digit_select=defaults.digit_select,
                    )
                )

            predictor = session._exhandlers.get("completion", None)
            result = CompletionResult()
            if predictor is not None:
                try:
                    # 预测函数是同步的，放线程池执行，避免阻塞事件循环。
                    raw = await asyncio.to_thread(predictor, prefix)
                except Exception:
                    logging.getLogger(__name__).exception(
                        "会话 %s 的补全预测函数执行失败", name
                    )
                else:
                    result = normalize_predictor_output(raw)

            policy = resolve_completion_policy(result, defaults)

            items = list(result.items)
            if policy.include_history:
                items = merge_history_items(items, session.commandHistory, prefix)

            return ok(
                CompletionResponse(
                    items=items,
                    auto_show=policy.auto_show,
                    digit_select=policy.digit_select,
                )
            )

        @router.get("/{name}/events")
        async def list_session_events(
            name: str,
            since: str | None = None,
            until: str | None = None,
            type: str | None = None,
            user: User = Depends(get_current_user),
        ) -> None:
            """按时间窗 + 事件类型回查该会话的 DB 事件日志。

            TODO v0.2 议题 #2：since/until 的时间格式（ISO 串 vs seq）未定——
            当前按 ISO 时间串占位；type 复用 EventType 三值。
            """
            # TODO v0.2 议题 #10：分页 / 上限策略（与「重连 last-seen-seq 增量同步」共享语义）
            raise HTTPException(status_code=501, detail="TODO v0.2 议题 #2 / #10")

        @router.get("/{name}/scripts", response_model = ApiResponse[list[str]])
        async def list_session_scripts(
            name: str, user: User = Depends(get_current_user)
        ) -> None:
            """列出该会话已加载的脚本/插件清单（§8.4 展示基线）。"""
            
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            return ok(json.dumps(list(session._modules.keys())))
            

        @router.post("/{name}/scripts/{script_name}/reload")
        async def reload_session_script(
            name: str, script_name: str, user: User = Depends(get_current_user)
        ) -> None:
            """热重载：重新加载模块，相当于原来的#reload xxx操作"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            session.reload_module(script_name)
            return ok({"module": script_name})

        @router.post("/{name}/scripts/{script_name}/unload")
        async def unload_session_script(
            name: str, script_name: str, user: User = Depends(get_current_user)
        ) -> None:
            """卸载模块，相当于#unload xxx"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            session.unload_module(script_name)
            return ok({"module": script_name})

        @router.post("/{name}/trigger_test", response_model=ApiResponse[None])
        async def trigger_test_session(
            name: str,
            req: TriggerTestRequest,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """测试触发器命中情况，结果通过 WebSocket session_view 推送。"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session=name),
                )

            if req.mode not in {"show", "test", "echo"}:
                return fail(
                    ErrorCode.ERR_TRIGGER_TEST_MODE_INVALID,
                    t(ErrorMessage.ERR_TRIGGER_TEST_MODE_INVALID, mode=req.mode),
                )

            # 按 \n 拆行后交给 trigger_test —— 与 handle_test 的调用方式一致
            # （trigger_test 收的是 List[str]，收到 str 会退化成逐字符遍历）。
            lines = req.text.split("\n")
            payload = session.trigger_test(req.mode, lines)
            session.publishSessionView(payload)
            return ok()

        @router.get("/{name}/triggers")
        async def get_session_trigger(
            name: str,
            user: User = Depends(get_current_user),
            ids: Annotated[Optional[list[str]], Query(alias = "id")] = None,
        ) -> ApiResponse:
            """获取会话的指定触发器

            返回 ``{触发器id: {group, patterns}}`` —— 字段名与 server_text 载荷里的
            ``triggered`` 元素对齐，前端一套字段渲染快照与查询结果两处。
            """
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            triggers: dict[str, dict] = {}
            for trigger_id in (ids or []):
                trigger = session._triggers.get(trigger_id)
                if trigger is None:
                    return fail(
                        ErrorCode.ERR_TRIGGER_NOT_FOUND,
                        t(ErrorMessage.ERR_TRIGGER_NOT_FOUND, trigger = trigger_id),
                    )
                triggers[trigger_id] = {
                    "group": str(getattr(trigger, "group", "")),
                    "patterns": str(getattr(trigger, "patterns", "")),
                }

            return ok(triggers)
