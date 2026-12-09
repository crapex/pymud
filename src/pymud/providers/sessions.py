"""会话管理 REST 端点。

挂在 ``/api/v1/session`` 下的会话详情路由统一归于本文件：
- 已实现：会话参数 / 连接状态 / 历史 / 补全
- 501 骨架：事件回查 / 脚本清单 / 脚本重载（TODO v0.2 议题）

全部端点受 ``Depends(get_current_user)`` 守卫（未登录 401）。
"""
from __future__ import annotations

import logging
import json
from typing import TYPE_CHECKING, Annotated, Any, Dict, Optional

from fastapi import Body, Depends, HTTPException, Query

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.models import User
from app_framework.response import ApiResponse, fail, ok

from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.i18n import t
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
            items = list(reversed(session.commandHistory))[:count] if count > 0 else []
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
            # commandHistory 属性直接返回 _command_history 本体，原地切片赋值即生效
            history = session.commandHistory
            before = len(history)
            history[:] = [cmd for cmd in history if cmd != text]
            return ok({"removed": before - len(history)})

        @router.get("/{name}/complete", response_model=ApiResponse[Dict[str, Any]])
        async def complete_session_command(
            name: str,
            prefix: str = "",
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """命令补全：预测函数优先，历史前缀匹配在后，按 text 去重。"""
            session = self.pymud.sessions.get(name)
            if session is None:
                return fail(
                    ErrorCode.ERR_SESSION_NOT_FOUND,
                    t(ErrorMessage.ERR_SESSION_NOT_FOUND, session = name),
                )

            if not prefix:
                return ok({"items": []})

            items: list[Dict[str, Any]] = []
            seen: set[str] = set()
            predictor = session._exhandlers.get("completion", None)
            if predictor is not None:
                predicted: list[Dict[str, Any]] = []
                predicted_seen: set[str] = set()
                try:
                    candidates = predictor(prefix)
                    if not isinstance(candidates, list):
                        raise TypeError(
                            f"补全预测函数返回值必须是 list，实际为 {type(candidates).__name__}"
                        )
                    for candidate in candidates:
                        if isinstance(candidate, str):
                            item: Dict[str, Any] = {"text": candidate, "replace_from": 0}
                        elif isinstance(candidate, dict) and isinstance(candidate.get("text"), str):
                            item = {
                                "text": candidate["text"],
                                "replace_from": candidate.get("replace_from", 0),
                            }
                            if "display" in candidate:
                                item["display"] = candidate["display"]
                        else:
                            logging.getLogger(__name__).warning(
                                "补全预测函数返回非法条目: %r", candidate
                            )
                            continue
                        if item["text"] in predicted_seen:
                            continue
                        predicted_seen.add(item["text"])
                        predicted.append(item)
                except Exception:
                    logging.getLogger(__name__).exception("会话 %s 的补全预测函数执行失败", name)
                else:
                    seen.update(predicted_seen)
                    items.extend(predicted)

            for cmd in reversed(session.commandHistory):
                if cmd.startswith(prefix) and cmd not in seen:
                    seen.add(cmd)
                    items.append({"text": cmd, "replace_from": 0})

            return ok({"items": items})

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
