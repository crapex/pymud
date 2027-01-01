from __future__ import annotations

import asyncio
import logging
import platform
from datetime import datetime, timezone
import re
from typing import TYPE_CHECKING, Dict, Optional, Any, get_args

from fastapi import Body, Depends, Query, Response, WebSocket
from pydantic import BaseModel, TypeAdapter, ValidationError

from app_framework.response.errors import BusinessError
from app_framework.response import ApiResponse, ok, fail, from_error
from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.engine import get_db_session
from app_framework.persistence.models import User
from app_framework.websocket.auth import make_ws_auth_hook

from pymud.i18n import t
from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.core.helper import Helper
from pymud.core.config_store import ConfigError
from pymud.core.dep_info import collect_python_dependencies
from pymud.core.update_check import UpdateCheckError, check_for_update

from pymud.models.settings import (
    Settings,
    MudServerSettingsResponse,
    NetworkListsResponse,
    PresetServerSettings,
    ProxyInfo,
)
from pymud.models.sessions import (
    SessionCreateByConfigModel,
    SessionCreateByInputModel,
    SessionCreatePayload,
    SessionCreateModelBase,
    SessionStateList,
    RegexGroup,
    RegexTestRequest,
    RegexTestResult,
)

from pymud.models.broadcast import BroadcastHistoryPage
from pymud.models.connections import ConnectionListResponse
from pymud.models.persistence import PersistedSessionInfo
from pymud.models.update import UpdateCheckResponse
from pymud.persistence.broadcast import (
    clear_broadcast_history as clear_broadcast_history_db,
    delete_broadcast_history as delete_broadcast_history_db,
    has_broadcast_filters,
    list_broadcast_facets,
    query_broadcast_history,
)
from pymud.persistence.paths import sessions_root
from pymud.persistence.store import list_persisted_sessions as list_session_dbs
from pymud.ws.handler import MudWSHandler

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp


# 配置写入禁区：这些段由框架/启动参数托管，或固定不可改（language 固定 zh-CN），
# 不能通过接口改写
NON_WRITABLE_CONFIG_SECTIONS = ("fastapi", "appinfo", "default", "language")


def _parse_broadcast_ns(text: Optional[str], field: str) -> Optional[int]:
    """把 ISO8601 时间串解析成纳秒时间戳；空值返回 None，非法抛 ValueError。"""
    if text is None or not str(text).strip():
        return None
    raw = str(text).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"{field} 必须是 ISO8601 时间串") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1_000_000_000)


def _clean_optional_text(value: Optional[str]) -> Optional[str]:
    """空串 / 纯空白视作未传，其余去掉首尾空白。"""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def save_settings_to_file(settings: Settings) -> None:
    """把配置写回加载来源的 yaml/cfg 文件。

    **遗留通道**——只服务旧的 ``POST /api/v1/pymud/config``（前端「视图→显示」
    的几个开关），那条路**只改内存、不落盘**。

    配置页（``/config``）走的是 :class:`pymud.core.config_store.ConfigStore`
    那条新通道：校验 → 落盘 → 生效 → 广播，**真的写回用户配置文件**。
    """
    return None


def _resolve_write_target(settings: Settings, key: str, value: Any) -> tuple[Any, str, Any]:
    """点号路径定位到 (父对象, 字段名, 校验后的值)，非法路径/类型抛 ValueError。"""
    parts = [part.strip() for part in key.split(".")]
    if not parts or any(not part for part in parts):
        raise ValueError(f"非法配置键: {key}")
    if parts[0] in NON_WRITABLE_CONFIG_SECTIONS:
        raise ValueError(f"配置段 {parts[0]} 不可修改")
    first_field = Settings.model_fields.get(parts[0])
    if first_field is None:
        raise ValueError(f"未知配置键: {key}")

    parent: Any = settings
    annotation: Any = first_field.annotation
    for part in parts[:-1]:
        if isinstance(parent, BaseModel):
            field = type(parent).model_fields.get(part)
            if field is None:
                raise ValueError(f"未知配置键: {key}")
            annotation = field.annotation
            parent = getattr(parent, part)
        elif isinstance(parent, dict) and part in parent and get_args(annotation):
            # sessions / proxies 等 dict 的中间层是键，值类型取 Dict[K, V] 的 V
            annotation = get_args(annotation)[1]
            parent = parent[part]
        else:
            raise ValueError(f"未知配置键: {key}")

    field_name = parts[-1]
    if isinstance(parent, BaseModel):
        field = type(parent).model_fields.get(field_name)
        if field is None:
            raise ValueError(f"未知配置键: {key}")
        annotation = field.annotation
    elif isinstance(parent, dict) and field_name in parent and get_args(annotation):
        annotation = get_args(annotation)[1]
    else:
        raise ValueError(f"未知配置键: {key}")

    # strict=True：bool 字段不接受 "true"/"yes" 这类字符串
    try:
        validated_value = TypeAdapter(annotation).validate_python(value, strict=True)
    except ValidationError as exc:
        raise ValueError(f"配置键 {key} 的值类型不合法: {exc}") from exc
    return parent, field_name, validated_value


def _regex_groups(m: re.Match) -> list[RegexGroup]:
    """把一次匹配展开成捕获组列表（组 0 = 整个匹配）。

    未参与匹配的组：``m.group(i)`` 是 None，此时 ``m.span(i)`` 给的是 (-1, -1)
    —— 那是「不存在」而不是「真实下标」，所以 text/start/end 全部给 None。
    """
    name_map = {index: name for name, index in m.re.groupindex.items()}
    group_list: list[RegexGroup] = []
    for index in range(m.re.groups + 1):
        content = m.group(index)
        if content is None:
            group_list.append(RegexGroup(index=index, name=name_map.get(index)))
            continue
        start, end = m.span(index)
        group_list.append(RegexGroup(index=index, name=name_map.get(index), text=content, start=start, end=end))
    return group_list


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

        @router.get(
            "/broadcast/history",
            response_model=ApiResponse[BroadcastHistoryPage],
        )
        async def get_broadcast_history(
            response: Response,
            session_name: Optional[str] = Query(None, alias="session"),
            panel: Optional[str] = None,
            since: Optional[str] = None,
            until: Optional[str] = None,
            q: Optional[str] = None,
            before_id: Optional[int] = None,
            limit: int = 100,
            db=Depends(get_db_session),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """查询 app.db 中的 APP_MESSAGE 广播历史（倒序游标分页，含筛选总数）。"""
            try:
                since_ns = _parse_broadcast_ns(since, "since")
                until_ns = _parse_broadcast_ns(until, "until")
            except ValueError as exc:
                response.status_code = 400
                return fail(10001, str(exc))
            page = await query_broadcast_history(
                db,
                session_name=_clean_optional_text(session_name),
                panel=_clean_optional_text(panel),
                since_ns=since_ns,
                until_ns=until_ns,
                q=_clean_optional_text(q),
                before_id=before_id,
                limit=limit,
            )
            return ok(page)

        @router.get(
            "/broadcast/facets",
            response_model=ApiResponse[Dict[str, list[str]]],
        )
        async def get_broadcast_facets(
            response: Response,
            panel: Optional[str] = None,
            session_name: Optional[str] = Query(None, alias="session"),
            db=Depends(get_db_session),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """SELECT DISTINCT 广播历史中出现过的会话名与面板名（筛选下拉用）。

            ``panel`` / ``session`` 可选：收窄另一维候选项（历史弹窗按面板取会话）。
            """
            try:
                facets = await list_broadcast_facets(
                    db,
                    panel=_clean_optional_text(panel),
                    session_name=_clean_optional_text(session_name),
                )
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception("读取广播历史筛选项失败")
                response.status_code = 500
                return fail(
                    ErrorCode.ERR_BROADCAST_OPERATION_FAILED,
                    t(ErrorMessage.ERR_BROADCAST_OPERATION_FAILED),
                )
            return ok(facets)

        @router.delete(
            "/broadcast/history",
            response_model=ApiResponse[Dict[str, Any]],
        )
        async def delete_broadcast_history(
            response: Response,
            session_name: Optional[str] = Query(None, alias="session"),
            panel: Optional[str] = None,
            since: Optional[str] = None,
            until: Optional[str] = None,
            q: Optional[str] = None,
            db=Depends(get_db_session),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """按筛选条件删除 app.db 中的广播历史（至少一个条件）。

            删除前先 flush 异步写入队列：否则队列里尚未落库的旧记录会在删除后
            被补写回来。内存广播缓存（pending/recent）不在此端点处理范围内。
            """
            clean_session = _clean_optional_text(session_name)
            clean_panel = _clean_optional_text(panel)
            clean_q = _clean_optional_text(q)
            try:
                since_ns = _parse_broadcast_ns(since, "since")
                until_ns = _parse_broadcast_ns(until, "until")
            except ValueError as exc:
                response.status_code = 400
                return fail(10001, str(exc))
            if not has_broadcast_filters(
                session_name=clean_session,
                panel=clean_panel,
                since_ns=since_ns,
                until_ns=until_ns,
                q=clean_q,
            ):
                response.status_code = 400
                return fail(
                    ErrorCode.ERR_BROADCAST_DELETE_NO_FILTER,
                    t(ErrorMessage.ERR_BROADCAST_DELETE_NO_FILTER),
                )
            try:
                await self.fastapi.broadcast_history.flush()
                deleted = await delete_broadcast_history_db(
                    db,
                    session_name=clean_session,
                    panel=clean_panel,
                    since_ns=since_ns,
                    until_ns=until_ns,
                    q=clean_q,
                )
            except Exception:  # noqa: BLE001 - 统一转业务错误，不泄露内部异常
                logging.getLogger(__name__).exception("删除广播历史失败")
                response.status_code = 500
                return fail(
                    ErrorCode.ERR_BROADCAST_OPERATION_FAILED,
                    t(ErrorMessage.ERR_BROADCAST_OPERATION_FAILED),
                )
            return ok({"deleted": deleted})

        @router.delete(
            "/broadcast/history/all",
            response_model=ApiResponse[Dict[str, Any]],
        )
        async def clear_broadcast_history(
            response: Response,
            db=Depends(get_db_session),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """清空全部广播历史；同样先 flush 写入队列，且不触碰内存广播缓存。"""
            try:
                await self.fastapi.broadcast_history.flush()
                deleted = await clear_broadcast_history_db(db)
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception("清空广播历史失败")
                response.status_code = 500
                return fail(
                    ErrorCode.ERR_BROADCAST_OPERATION_FAILED,
                    t(ErrorMessage.ERR_BROADCAST_OPERATION_FAILED),
                )
            return ok({"deleted": deleted})

        @router.get("/preset/sessions", response_model = ApiResponse[Dict[str, MudServerSettingsResponse]])
        async def get_preset_sessions(user: User = Depends(get_current_user)) -> ApiResponse:
            """获取配置中的sessions字段的有关信息"""
            return ok(self.settings.sessions)

        @router.get("/config", response_model=ApiResponse[Dict[str, Any]])
        async def get_config(keys: Optional[str] = None, user: User = Depends(get_current_user)) -> ApiResponse:
            """按点号路径读取配置；只暴露 terminal.* / client.*，未知键静默跳过。"""
            exposed = {
                f"{section}.{name}": value
                for section in ("terminal", "client")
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
            """按点号路径写入配置；fastapi/appinfo/default/language 段不可修改。"""
            try:
                # 先全部校验，避免多键写入中途失败留下半套配置
                pending_writes = [_resolve_write_target(self.settings, key, value) for key, value in payload.items()]
            except ValueError as exc:
                response.status_code = 400
                return fail(10001, str(exc))  # 10001：输入校验错误码

            for parent, name, value in pending_writes:
                setattr(parent, name, value)
            save_settings_to_file(self.settings)
            return ok({key: item[2] for key, item in zip(payload, pending_writes)})

        # ---- 配置页专用端点（``/config`` 页面）----
        #
        # 与上面那条旧端点**并存但语义不同**：旧端点只服务前端「视图→显示」的
        # 几个开关（只改内存）；这里这一组是配置页的读写通道——
        # 校验 → 落盘 → 生效 → 广播，支持增 / 改 / 删 / 重载。

        @router.get("/config/schema", response_model=ApiResponse[Dict[str, Any]])
        async def get_config_schema(user: User = Depends(get_current_user)) -> ApiResponse:
            """返回配置字段元数据树：类型、当前值、默认值、来源、可写性。"""
            return ok(self.fastapi.config_store.schema())

        @router.get("/config/value", response_model=ApiResponse[Any])
        async def get_config_value(
            response: Response,
            path: str,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """按点号路径读单个值（调试 / 前端校验用）。"""
            try:
                value = self.fastapi.config_store.read_value(path)
            except ConfigError as exc:
                response.status_code = 400
                return fail(exc.code, exc.message)
            return ok(value)

        @router.post("/config/values", response_model=ApiResponse[Dict[str, Any]])
        async def post_config_values(
            response: Response,
            payload: Dict[str, Any] = Body(...),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """批量写入配置（点号路径 → 值）：校验 → 落盘 → 生效 → 广播。

            - 任一项校验失败则**整体拒绝**（不落盘、不改内存）；
            - 容器（``sessions`` / ``preset_servers``）支持**新增项**；
            - ``fastapi`` 段的改动要重启才生效，响应里回 ``requires_restart``。
            """
            store = self.fastapi.config_store
            try:
                result = store.write_values(payload)
            except ConfigError as exc:
                response.status_code = 400
                return fail(exc.code, exc.message)
            await self.fastapi.ws.publish_config_reload(
                changed=list(result["applied"].keys()),
                requires_restart=bool(result["requires_restart"]),
                generation=store.generation,
            )
            return ok(result)

        @router.delete("/config/value", response_model=ApiResponse[Dict[str, Any]])
        async def delete_config_value(
            response: Response,
            path: str,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """删除一个配置项（只作用于用户配置层）。

            被删键若在基线 ``default.yaml`` 里仍存在，内存回落到基线值；
            基线里也没有则回落到模型默认值。
            """
            store = self.fastapi.config_store
            try:
                found = store.delete_value(path)
            except ConfigError as exc:
                response.status_code = 400
                return fail(exc.code, exc.message)
            if not found:
                response.status_code = 404
                return fail(
                    ErrorCode.ERR_CONFIG_ITEM_NOT_FOUND,
                    t(ErrorMessage.ERR_CONFIG_ITEM_NOT_FOUND, path=path),
                )
            await self.fastapi.ws.publish_config_reload(
                changed=[path], generation=store.generation
            )
            return ok({"path": path, "generation": store.generation})

        @router.post("/config/reload", response_model=ApiResponse[Dict[str, Any]])
        async def post_config_reload(
            response: Response,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """重新加载配置：重读用户配置文件 → 深合并 → 校验 → 就地写回内存 → 广播。

            校验失败则**整体拒绝**，内存保持原状。
            """
            store = self.fastapi.config_store
            try:
                result = store.reload()
            except ConfigError as exc:
                response.status_code = 400
                return fail(exc.code, exc.message)
            await self.fastapi.ws.publish_config_reload(
                changed=result["changed"], generation=store.generation
            )
            return ok(result)

        @router.post("/config/convert", response_model=ApiResponse[Dict[str, Any]])
        async def post_config_convert(
            response: Response,
            payload: Dict[str, Any] = Body(...),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """配置文件格式转换：YAML（``pymud.yaml``）↔ JSON（``pymud.cfg``）。

            - ``payload.format`` 为目标格式：``yaml`` 或 ``json``；
            - 转换后所有配置值保持不变，原格式配置文件被移除；
            - 后续写入落到新格式文件，并向其它页面广播配置重载（空变更）。
            """
            store = self.fastapi.config_store
            try:
                result = store.convert_format(str(payload.get("format") or ""))
            except ConfigError as exc:
                response.status_code = 400
                return fail(exc.code, exc.message)
            await self.fastapi.ws.publish_config_reload(
                changed=[], generation=store.generation
            )
            return ok(result)

        @router.get("/preset/iplist", response_model=ApiResponse[NetworkListsResponse])
        async def get_preset_iplist(user: User = Depends(get_current_user)) -> ApiResponse:
            """世界菜单的网络列表：本地地址 + 代理服务器。

            - 本地地址：``network.local_addr`` 为 ``auto`` 时自动探测（``network.ipv6``
              决定含不含 IPv6），为 ``preset`` 时直接用 ``network.ip_list``
            - 代理服务器：``network.proxy`` 为真才有内容（值取 ``network.proxies``，
              键是菜单显示名）
            - ``multiport``：出口选择总开关（``network.multiport``）——关时前端
              不展开世界菜单的出口项，但**列表照常下发**（弹窗与 API 仍可选）
            """
            network = self.settings.network
            return ok(NetworkListsResponse(
                ip_list=Helper.getLocalAddrList(network),
                proxy_list=[
                    ProxyInfo(name=entry.name, url=entry.url)
                    for entry in Helper.getProxyList(network)
                ],
                multiport=network.multiport,
            ))

        @router.get("/preset/servers", response_model=ApiResponse[Dict[str, PresetServerSettings]])
        async def get_preset_servers(user: User = Depends(get_current_user)) -> ApiResponse:
            """预设服务器列表：键 = 显示名（MudServerName），值 = 主机 / 端口 / 编码。"""
            return ok(self.settings.preset_servers)

        @router.get("/about")
        async def get_appinfo() -> ApiResponse:
            "获取与PyMUD有关的信息"
            about = self.settings.appinfo
            return ok(about)

        @router.get("/update/check", response_model=ApiResponse[UpdateCheckResponse])
        async def check_for_update_endpoint(
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """检查 PyPI 是否有新版本（只探查并返回版本页链接，不执行自动更新）。"""
            cfg = self.settings.update
            if not cfg.enabled:
                return fail(
                    ErrorCode.ERR_UPDATE_CHECK_FAILED,
                    t(ErrorMessage.ERR_UPDATE_CHECK_FAILED),
                )
            try:
                result = await asyncio.to_thread(
                    check_for_update,
                    pypi_url=cfg.pypi_url,
                    timeout=cfg.timeout,
                    include_prerelease=cfg.include_prerelease,
                )
            except UpdateCheckError:
                return fail(
                    ErrorCode.ERR_UPDATE_CHECK_FAILED,
                    t(ErrorMessage.ERR_UPDATE_CHECK_FAILED),
                )
            except Exception:  # noqa: BLE001 - 兜底不泄露内部异常
                logging.getLogger(__name__).exception("更新检查失败")
                return fail(
                    ErrorCode.ERR_UPDATE_CHECK_FAILED,
                    t(ErrorMessage.ERR_UPDATE_CHECK_FAILED),
                )
            return ok(UpdateCheckResponse.model_validate(result))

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

        @router.get("/about/packages")
        async def get_about_packages(user: User = Depends(get_current_user)) -> ApiResponse:
            """本项目**声明过的** Python 依赖：包名 / 版本 / LICENSE。

            分 ``runtime``（运行时依赖）、``dev``（``extra == "dev"``）与
            ``optional``（其他可选 extra，如 ``mcp``）三组。
            只列 pyproject 明确声明的依赖，不列全部已安装包——
            详见 ``core/dep_info.py`` 的口径说明。
            """
            return ok(collect_python_dependencies())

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
                    # 地址参数必须带：世界菜单点四级（网络项）时选中的出口地址 / 代理
                    # 就靠它落到会话上；点三级（角色）时它是默认值（-1 / None / None）。
                    addr = SessionCreateModelBase(
                        address_index=data.address_index,
                        local_addr=data.local_addr,
                        proxy=data.proxy,
                    )
                    session = self.pymud.create_session_from_config(data.group, data.name, addr)
                    if session:
                        return ok({"name": session.name}, t("pymud.session.create.success", name = session.name))

                    # 组名/角色名不存在 = 资源不存在（23102），走业务错误码。
                    # ⚠ fail(code, message, data) 的参数顺序不能写反 —— 写反了
                    # code 会变成一个 dict，pydantic 校验失败 → 500。
                    return fail(
                        ErrorCode.ERR_SESSION_NOT_FOUND,
                        t("pymud.session.create.invalid.group.or.name", group = data.group, name = data.name),
                        {"group": data.group, "name": data.name},
                    )

                elif isinstance(data, SessionCreateByInputModel):
                    # 从输入参数创建会话
                    logger.info(f"输入的参数包括： name: {data.name}, host: {data.host}, port: {data.port}, encoding: {data.encoding}, encoding_error: {data.encoding_error}")
                    
                    session = self.pymud.create_session_from_param(data.name, data.host, data.port, data.encoding, data.encoding_error, data.address_index, data.local_addr, data.proxy)
                    return ok({"name": session.name}, t("pymud.session.create.success", name = session.name))

        @router.get("/connections", response_model=ApiResponse[ConnectionListResponse])
        async def list_connections(
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """当前活跃 WebSocket 客户端连接信息（只读，供状态栏提示）。"""
            items = self.fastapi.ws.list_connections()
            return ok(ConnectionListResponse(total=len(items), connections=items))

        @router.get("/session")
        async def list_sessions(user: User = Depends(get_current_user)) -> ApiResponse:
            """会话列表：列出 ``PymudApp.sessions`` 的全部会话标识。"""
            # TODO v0.2 议题 #2：列表项字段（session_id / server / character / 连接状态）
            sessions = self.pymud.sessions
            payload = SessionStateList.model_validate([
                {
                    "name": name,
                    "connected": session.connected,
                    "ignore": bool(getattr(session, "ignore", False)),
                }
                for name, session in sessions.items()
            ])
            return ok(payload)

        @router.get("/sessions/persisted", response_model=ApiResponse[list[PersistedSessionInfo]])
        async def list_persisted_sessions(user: User = Depends(get_current_user)) -> ApiResponse:
            """历史会话库列表：扫描持久化目录下的会话库 *.db（回放页下拉用）。"""
            cfg = self.settings.persistence
            if not cfg.enabled:
                return ok([])
            root = sessions_root(self.settings.fastapi.files_root_dir, cfg.dir)
            try:
                items = await asyncio.to_thread(list_session_dbs, root)
            except Exception:  # noqa: BLE001 - 兜底不泄露内部异常
                logging.getLogger(__name__).exception("历史会话库列表读取失败：%s", root)
                return fail(
                    ErrorCode.ERR_PERSISTENCE_UNKNOWN,
                    t(ErrorMessage.ERR_PERSISTENCE_UNKNOWN),
                )
            return ok([PersistedSessionInfo.model_validate(item) for item in items])

        @router.post("/reloadscript")
        async def reload_script(
            path: str = Body(..., embed=True),
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """重新加载脚本：按文件的相对路径找到已加载的脚本模块并重载。

            参数 path：当前编辑的 .py 文件相对于沙箱根目录的路径，带前导 /
            （与 ModuleInfo.relativeFilename 的格式一致）。

            实现：用 path 查 Session.findModuleByFilePath(path) 找到模块后调用模块重载。
            """
            # v0.2 议题：脚本重载实现由用户人工完成
            reloads = []
            for session in self.pymud.sessions.values():
                module = session.findModuleByFilePath(path)
                if module:
                    # 找到模块后再调用模块重载
                    module.reload()
                    reloads.append(session.name)

            return ok(reloads)

        @router.post("/regex_test", response_model=ApiResponse[RegexTestResult])
        async def regex_test(
            req: RegexTestRequest,
            user: User = Depends(get_current_user),
        ) -> ApiResponse:
            """正则匹配测试：辅助用户写触发器用的正则。

            **只判这个正则本身能不能命中手头的文本** —— 不碰触发器、不建会话、
            不触发回调、不改会话状态、不发 WS，纯同步返回。

            匹配语义与 ``core/objects.py`` 的 ``Trigger.match`` 对齐：
            ``re.match`` 左端锚定（**不是** search / fullmatch），可选 ``re.I``。

            文本**原样匹配**：ANSI 序列原样参与匹配（不做 getPlainText）——
            要测纯文本就传纯文本，要测 ANSI 就传 ANSI 且正则里自己写好匹配。
            不拆行：单行测试，多行由用户自行逐行测。

            正则语法错误回 ``matched=False`` + ``error`` 文本（re.error 原文），
            不抛 500 —— 正则写错是用户输入问题，不是服务端故障。
            """
            flag = re.I if req.ignore_case else 0
            try:
                rx = re.compile(req.pattern, flag)
            except (re.error, OverflowError) as exc:
                # OverflowError：重复次数过大（a{99999999999}）时 Python 抛的不是 re.error
                return ok(RegexTestResult(matched=False, error=str(exc)))

            m = rx.match(req.text)
            if m is None:
                return ok(RegexTestResult(matched=False))

            begin, end = m.span(0)
            return ok(
                RegexTestResult(
                    matched=True,
                    matched_text=m.group(0),
                    start=begin,
                    end=end,
                    groups=_regex_groups(m),
                )
            )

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
