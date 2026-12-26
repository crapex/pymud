"""通用用户配置接口，不约束配置值的业务结构。"""
from datetime import datetime, timezone
import json
import re
from typing import Any

from fastapi import Depends, Header
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession
from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.engine import get_db_session
from app_framework.persistence.models import User
from app_framework.response import ApiResponse, fail, ok
from pymud.errorcode import ErrorCode, ErrorMessage
from pymud.i18n import t
from pymud.models.userprefs import DevicePref, UserPref


class PrefValue(BaseModel):
    """单个配置值，显式允许 JSON null。"""

    value: Any


class PrefValues(BaseModel):
    """按配置名映射的批量写入请求。"""

    values: dict[str, Any]


def _validate_key(key: str) -> ApiResponse | None:
    """限制配置名长度和字符，禁止空名称与控制字符。"""
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", key) is None:
        return fail(ErrorCode.ERR_USER_PREF_KEY_INVALID, t(ErrorMessage.ERR_USER_PREF_KEY_INVALID))


def _validate_device_id(device_id: str | None) -> ApiResponse | None:
    """校验可选的客户端设备标识头；`None` 表示旧式用户级配置路径。"""
    if device_id is None:
        return None
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{7,63}", device_id) is None:
        return fail(ErrorCode.ERR_USER_DEVICE_ID_INVALID, t(ErrorMessage.ERR_USER_DEVICE_ID_INVALID))
    return None


def _serialize(key: str, value: Any) -> str | ApiResponse:
    """写库前校验名称与 JSON 字符长度，中文按字符计数。"""
    error = _validate_key(key)
    if error is not None:
        return error
    serialized = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if len(serialized) > 65536:
        return fail(ErrorCode.ERR_USER_PREF_VALUE_TOO_LARGE, t(ErrorMessage.ERR_USER_PREF_VALUE_TOO_LARGE))
    return serialized


def _timestamp(pref: UserPref | DevicePref) -> int:
    """SQLite 读出的时间不带时区，须恢复 UTC 后转毫秒。"""
    dt = pref.updated_at
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def _data(pref: UserPref | DevicePref) -> dict:
    """还原 JSON 类型并输出前端可直接比较的时间。"""
    return {"key": pref.key, "value": json.loads(pref.value), "updated_at": _timestamp(pref)}


def _scope_filters(user_id: int, key: str | None, device_id: str | None) -> tuple[type[UserPref | DevicePref], list]:
    """按设备标识选择存储表与过滤条件；``None`` = 旧式用户级配置。"""
    if device_id is not None:
        model = DevicePref
        conditions = [DevicePref.user_id == user_id, DevicePref.device_id == device_id]
        if key is not None:
            conditions.append(DevicePref.key == key)
        return model, conditions
    conditions = [UserPref.user_id == user_id]
    if key is not None:
        conditions.append(UserPref.key == key)
    return UserPref, conditions


async def _get_pref(
    session: AsyncSession, user_id: int, key: str, device_id: str | None = None
) -> UserPref | DevicePref | ApiResponse:
    """仅在当前用户（及当前设备）范围查找，避免泄露其他用户或其它设备的配置。"""
    error = _validate_key(key)
    if error is not None:
        return error
    model, conditions = _scope_filters(user_id, key, device_id)
    pref = await session.scalar(select(model).where(*conditions))
    if pref is None:
        return fail(ErrorCode.ERR_USER_PREF_NOT_FOUND, t(ErrorMessage.ERR_USER_PREF_NOT_FOUND))
    return pref


async def _upsert(
    session: AsyncSession, user_id: int, values: dict[str, Any], device_id: str | None = None
) -> list[dict] | ApiResponse:
    """全部校验完成才执行写入，并以单个事务提交整批配置（按设备作用域分流）。"""
    serialized = {}
    for key, value in values.items():
        item = _serialize(key, value)
        if isinstance(item, ApiResponse):
            return item
        serialized[key] = item
    result = []
    for key, value in serialized.items():
        now = datetime.now(timezone.utc)
        if device_id is not None:
            statement = insert(DevicePref).values(
                user_id=user_id, device_id=device_id, key=key, value=value, updated_at=now
            )
            statement = statement.on_conflict_do_update(
                index_elements=[DevicePref.user_id, DevicePref.device_id, DevicePref.key],
                set_={"value": statement.excluded.value, "updated_at": statement.excluded.updated_at},
            ).returning(DevicePref)
        else:
            statement = insert(UserPref).values(
                user_id=user_id, key=key, value=value, updated_at=now
            )
            statement = statement.on_conflict_do_update(
                index_elements=[UserPref.user_id, UserPref.key],
                set_={"value": statement.excluded.value, "updated_at": statement.excluded.updated_at},
            ).returning(UserPref)
        pref = (await session.scalars(statement)).one()
        result.append(_data(pref))
    await session.commit()
    return result


class UserPrefsProvider(RouterProvider):
    """当前用户的配置元信息、读写与删除接口。"""

    def __init__(self) -> None:
        super().__init__(prefix="/api/v1/user", tags=["user"])

    def register_endpoints(self) -> None:
        """所有端点均复用框架鉴权及数据库会话依赖。"""
        @self.router.get("/prefs")
        async def list_prefs(
            user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
            device_id: str | None = Header(default=None, alias="X-Pymud-Client-Id"),
        ):
            """只列出本用户（按设备头时为当前设备）的配置元信息，按名称排序。"""
            error = _validate_device_id(device_id)
            if error is not None:
                return error
            model, conditions = _scope_filters(user.id, None, device_id)
            prefs = await session.scalars(select(model).where(*conditions).order_by(model.key))
            return ok(data=[
                {"key": pref.key, "updated_at": _timestamp(pref), "size": len(pref.value)}
                for pref in prefs
            ])

        @self.router.get("/prefs/{key}")
        async def get_pref(
            key: str, user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
            device_id: str | None = Header(default=None, alias="X-Pymud-Client-Id"),
        ):
            """读取当前用户（当前设备）的一项配置。"""
            error = _validate_device_id(device_id)
            if error is not None:
                return error
            pref = await _get_pref(session, user.id, key, device_id)
            if isinstance(pref, ApiResponse):
                return pref
            return ok(data=_data(pref))

        @self.router.put("/prefs/{key}")
        async def put_pref(
            key: str, body: PrefValue, user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
            device_id: str | None = Header(default=None, alias="X-Pymud-Client-Id"),
        ):
            """创建或覆盖当前用户（当前设备）的一项配置。"""
            error = _validate_device_id(device_id)
            if error is not None:
                return error
            result = await _upsert(session, user.id, {key: body.value}, device_id)
            if isinstance(result, ApiResponse):
                return result
            return ok(data=result[0])

        @self.router.put("/prefs")
        async def put_prefs(
            body: PrefValues, user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
            device_id: str | None = Header(default=None, alias="X-Pymud-Client-Id"),
        ):
            """原子创建或覆盖当前用户（当前设备）的多项配置。"""
            error = _validate_device_id(device_id)
            if error is not None:
                return error
            result = await _upsert(session, user.id, body.values, device_id)
            if isinstance(result, ApiResponse):
                return result
            return ok(data=result)

        @self.router.delete("/prefs/{key}")
        async def delete_pref(
            key: str, user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
            device_id: str | None = Header(default=None, alias="X-Pymud-Client-Id"),
        ):
            """删除当前用户（当前设备）的一项配置，不存在时返回业务错误。"""
            error = _validate_device_id(device_id)
            if error is not None:
                return error
            pref = await _get_pref(session, user.id, key, device_id)
            if isinstance(pref, ApiResponse):
                return pref
            await session.delete(pref)
            await session.commit()
            return ok(data=None)
