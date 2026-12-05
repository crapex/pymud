from __future__ import annotations

import os
import logging
import platform
from typing import TYPE_CHECKING, Union, Dict, Optional, Any, get_args

from fastapi import Body, Depends, HTTPException, Response, WebSocket
from pydantic import BaseModel, RootModel, TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app_framework.response.errors import BusinessError
from app_framework.response import ApiResponse, ok, fail, from_error
from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.engine import get_db_session
from app_framework.persistence.models import User
from app_framework.persistence.repositories import UserRepository
from app_framework.response import ok, fail, ApiResponse
from app_framework.websocket.auth import make_ws_auth_hook

from pymud.i18n import t
from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.core.helper import Helper

from pymud.models.settings import Settings, MudServerSettingsResponse, MudServerSettings
from pymud.models.sessions import SessionCreateByConfigModel, SessionCreateByInputModel, SessionCreatePayload, SessionContext, SessionCreateModelBase, SessionStateList

from pymud.ws.handler import MudWSHandler

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp


# 配置写入禁区：这三段由框架/启动参数托管，不能通过接口改写
不可写配置段 = ("fastapi", "appinfo", "default")


def save_settings_to_file(settings: Settings) -> None:
    """把配置写回加载来源的 yaml/cfg 文件。

    本轮只保留接口：内存态已生效，落盘留待后续实现。
    """
    return None


def _解析写入目标(settings: Settings, key: str, value: Any) -> tuple[Any, str, Any]:
    """点号路径定位到 (父对象, 字段名, 校验后的值)，非法路径/类型抛 ValueError。"""
    parts = [part.strip() for part in key.split(".")]
    if not parts or any(not part for part in parts):
        raise ValueError(f"非法配置键: {key}")
    if parts[0] in 不可写配置段:
        raise ValueError(f"配置段 {parts[0]} 不可修改")
    首字段 = Settings.model_fields.get(parts[0])
    if 首字段 is None:
        raise ValueError(f"未知配置键: {key}")

    parent: Any = settings
    annotation: Any = 首字段.annotation
    for part in parts[:-1]:
        if isinstance(parent, BaseModel):
            字段 = type(parent).model_fields.get(part)
            if 字段 is None:
                raise ValueError(f"未知配置键: {key}")
            annotation = 字段.annotation
            parent = getattr(parent, part)
        elif isinstance(parent, dict) and part in parent and get_args(annotation):
            # sessions / proxies 等 dict 的中间层是键，值类型取 Dict[K, V] 的 V
            annotation = get_args(annotation)[1]
            parent = parent[part]
        else:
            raise ValueError(f"未知配置键: {key}")

    字段名 = parts[-1]
    if isinstance(parent, BaseModel):
        字段 = type(parent).model_fields.get(字段名)
        if 字段 is None:
            raise ValueError(f"未知配置键: {key}")
        annotation = 字段.annotation
    elif isinstance(parent, dict) and 字段名 in parent and get_args(annotation):
        annotation = get_args(annotation)[1]
    else:
        raise ValueError(f"未知配置键: {key}")

    # strict=True：bool 字段不接受 "true"/"yes" 这类字符串
    try:
        校验值 = TypeAdapter(annotation).validate_python(value, strict=True)
    except ValidationError as exc:
        raise ValueError(f"配置键 {key} 的值类型不合法: {exc}") from exc
    return parent, 字段名, 校验值


class PyMudProvider(RouterProvider):
    """
    与原PyMudApp交互有关的管理。

    依赖显式注入（app + 全量 Settings），不使用全局注册器：
    - ``app``：:meth:`_ws_endpoint` 构造 MudWSHandler 时需要
    - ``settings``：读 sessions / network / appinfo
    """
    def __init__(self, app: PymudFastAPIApp, settings: Settings) -> None:
        # 必须先赋额外参数再 super().__init__()：基类 __init__ 末尾会调
        # register_endpoints()，端点体里会读 self.fastapi / self.settings
        self.fastapi = app
        self.settings = settings
        self.pymud = app.pymud
        # 元数据走 super 注入
        super().__init__(prefix="/api/v1/pymud", tags=["pymud"])   

    def register_endpoints(self) -> None:
        """把会话生命周期端点注册到 ``self.router``。"""
        router = self.router

        @router.get("/preset/sessions", response_model = ApiResponse[Dict[str, MudServerSettingsResponse]])
        async def get_preset_sessions(user: User = Depends(get_current_user)) -> ApiResponse:
            """获取配置中的sessions字段的有关信息"""
            return ok(self.settings.sessions)

        @router.get("/config", response_model=ApiResponse[Dict[str, Any]])
        async def get_config(keys: Optional[str] = None, user: User = Depends(get_current_user)) -> ApiResponse:
            """按点号路径读取配置；只暴露 styles.* / client.*，未知键静默跳过。"""
            exposed = {
                f"{section}.{name}": value
                for section in ("styles", "client")
                for name, value in getattr(self.settings, section).model_dump().items()
            }
            if keys is None:
                return ok(exposed)
            return ok(
                {key: exposed[key] for key in (k.strip() for k in keys.split(",")) if key in exposed}
            )

        @router.post("/config", response_model=ApiResponse[Dict[str, Any]])
        async def set_config(
            response: Response,
            payload: Dict[str, Any] = Body(...),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """按点号路径写入配置；fastapi/appinfo/default 段不可修改。"""
            try:
                # 先全部校验，避免多键写入中途失败留下半套配置
                待写 = [_解析写入目标(self.settings, key, value) for key, value in payload.items()]
            except ValueError as exc:
                response.status_code = 400
                return fail(10001, str(exc))  # 10001：输入校验错误码

            for parent, name, value in 待写:
                setattr(parent, name, value)
            save_settings_to_file(self.settings)
            return ok({key: item[2] for key, item in zip(payload, 待写)})

        @router.get("/preset/iplist")
        async def get_preset_iplist(incIPv6: bool = False, user: User = Depends(get_current_user)) -> ApiResponse:
            """获取配置中的ip配置有关信息"""
            iplist = []
            if self.settings.network.local_addr == "auto":
                ipv4, ipv6 = Helper.getIPList2()
                iplist.extend(ipv4)
                if incIPv6:
                    iplist.extend(ipv6)
            else:
                iplist.extend(self.settings.network.ip_list)
            return ok(iplist)

        @router.get("/about")
        async def get_appinfo() -> ApiResponse:
            "获取与PyMUD有关的信息"
            about = self.settings.appinfo
            return ok(about)

        @router.get("/systeminfo")
        async def get_system_info(user: User = Depends(get_current_user)) -> ApiResponse:
            "获取与系统有关系的信息"
            payload = {}

            payload["system"]   = platform.system()
            payload["node"]     = platform.node()
            payload["release"]  = platform.release()
            payload["version"]  = platform.version()
            payload["machine"]  = platform.machine()
            payload["python"]   = platform.python_version()

            return ok(payload)

        @router.post("/session")
        async def create_session(payload: SessionCreatePayload, user: User = Depends(get_current_user)) -> ApiResponse:
            """创建会话：注册 Session 实例 + 建 MUD TCP 连接 + 加载 variables（§3.2）。"""

            data = payload.root

            logger = logging.getLogger(f"pymud.{__name__}")
            logger.info(f"Common config - address_index: {data.address_index}, proxy: {data.proxy}")
            

            if data.name in self.pymud.sessions.keys():
                logger.info("重复的session名称")
                return from_error(BusinessError(
                    ErrorCode.ERR_SESSION_NAME_DUPLICATED, 
                    t(ErrorMessage.ERR_SESSION_NAME_DUPLICATED, name = data.name)
                    ))
            else:
                if isinstance(data, SessionCreateByConfigModel):
                    # 从默认加载的配置来创建会话
                    logger.info(f"你选择了 {data.group} 组的 {data.name} 配置来创建会话")
                    session = self.pymud.create_session_from_config(data.group, data.name)
                    if session:
                        return ok({"name": session.name}, t("pymud.session.create.success", name = session.name))

                    return fail({"group": data.group, "name": data.name}, t("pymud.session.create.invalid.group.or.name", group = data.group, name = data.name))

                elif isinstance(data, SessionCreateByInputModel):
                    # 从输入参数创建会话
                    logger.info(f"输入的参数包括： name: {data.name}, host: {data.host}, port: {data.port}, encoding: {data.encoding}, encoding_error: {data.encoding_error}")
                    
                    session = self.pymud.create_session_from_param(data.name, data.host, data.port, data.encoding, data.encoding_error, data.address_index, data.local_addr, data.proxy)
                    return ok({"name": session.name}, t("pymud.session.create.success", name = session.name))

        @router.get("/session")
        async def list_sessions(user: User = Depends(get_current_user)) -> ApiResponse:
            """会话列表：列出 ``PymudApp.sessions`` 的全部会话标识。"""
            # TODO v0.2 议题 #2：列表项字段（session_id / server / character / 连接状态）
            sessions = self.pymud.sessions
            payload = SessionStateList.model_validate([{"name": name, "connected": session.connected} for name, session in sessions.items()])
            return ok(payload)

        # 挂载 WS 路由；使用与 REST 相同的 access token 认证契约。
        # 阶段 4 迁移：框架工厂自带 type=sub=access 校验 + 用户存在性校验
        @router.websocket("/ws")
        async def mud_ws(websocket: WebSocket):
            handler = MudWSHandler(
                websocket,
                self.fastapi,
                # 直接传 hook 本身（Callable[[WebSocket], bool]），不能包一层 0 参 lambda：
                # handler 以 hook(websocket) 调用，且 lambda 返回 hook 对象会恒真导致放行
                authenticate = make_ws_auth_hook(secret = self.settings.fastapi.jwt_secret)
            )
            await handler.run()
