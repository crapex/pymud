"""认证路由：注册 / 登录 / 刷新 / 登出 / 改密。

设计：
  - 注册：公开端点（受 ``settings.register_enabled`` 控制），创建普通用户。
  - 登录：同时支持 OAuth2 表单与 JSON body（兼容层，按 Content-Type 解析）。
  - 刷新：用合法 refresh_token 换取新的 access_token（并轮转 refresh）。
  - 登出：吊销当前 refresh_token。
所有响应统一为 {code, message, data} 信封。

启动期装配：
  本模块对外暴露 ``AuthProvider``（``RouterProvider`` 的具体子类），
  业务侧通过 ``FrameworkApp.use_providers(AuthProvider(settings))`` 挂载，
  默认挂到 ``/api/v1/auth`` 下，提供 ``/register /login /refresh /logout /password
  /default-account`` 端点（``/register`` 受开关控制，``/password`` 需登录，
  ``/default-account`` 只对默认账号生效）。
  业务侧可通过继承扩展（典型场景：在保留父类登录端点的同时加业务专属端点；
  例如实现 ``MyAppAuthProvider(AuthProvider)``，把父类端点 include 到
  ``/auth`` 子路径并加新端点），或直接 ``use_providers(AuthProvider())``
  复用框架默认行为。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app_framework.auth.dependencies import get_current_user, get_current_user_optional
from app_framework.auth.jwt import (
    InvalidToken,
    create_access_token,
    create_refresh_token,
    decode_token,
)
from app_framework.config.settings import Settings
from app_framework.core.router_provider import RouterProvider
from app_framework.i18n import t
from app_framework.persistence.engine import get_db_session
from app_framework.persistence.models import User
from app_framework.persistence.repositories import (
    DefaultAccountRepository,
    UserRepository,
)
from app_framework.persistence.schemas import (
    DefaultAccountReset,
    PasswordChange,
    UserCreate,
)
from app_framework.persistence.security import hash_password, verify_password
from app_framework.response import fail, ok

# 令牌在响应中的位置键名
ACCESS_KEY = "access_token"
REFRESH_KEY = "refresh_token"


class RefreshTokenRequest(BaseModel):
    """刷新 / 登出端点的请求体（仅含 refresh_token）。

    独立成 Pydantic 模型，让 OpenAPI schema 自动渲染字段，使 Swagger UI
    上 ``/refresh`` ``/logout`` 出现 refresh_token 输入框。
    """

    refresh_token: str


def _settings(request: Request) -> Settings:
    """从 app.state 读取框架配置。"""
    return getattr(request.app.state, "settings")


def _refresh_expiry(settings: Settings) -> datetime:
    """计算 refresh 令牌过期时间（基于配置天数，去除时区信息以匹配 ORM DateTime）。"""
    return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(
        days=settings.jwt_refresh_expire_days
    )


class AuthProvider(RouterProvider):
    """框架自带认证端点（RouterProvider 的具体子类）。

    提供开箱即用的登录/刷新/登出/改密端点，挂在 ``/api/v1/auth`` 下：
      - ``POST /api/v1/auth/register`` 公开注册普通用户（受 ``settings.register_enabled`` 控制）
      - ``POST /api/v1/auth/login``    OAuth2 表单 + JSON body 双兼容
      - ``POST /api/v1/auth/refresh``  refresh 轮转（吊销旧 refresh，签发新双令牌）
      - ``POST /api/v1/auth/logout``   吊销当前 refresh_token
      - ``PUT  /api/v1/auth/password`` 修改当前登录用户自己的密码（需 access 令牌）
      - ``PUT  /api/v1/auth/default-account`` 重设**默认账号**的用户名 / 密码
        （受 ``settings.create_default_admin`` 控制；只对默认账号生效）

    所有响应统一为 ``{code, message, data}`` 信封；密码错误返回 401，
    refresh 缺失/无效/已吊销分别返回对应的 4xxxx 业务码。

    业务侧扩展：
      通过继承并在 ``__init__`` 内调用 ``self.include_parent_endpoints(...)``
      即可在保留父类端点的前提下加新端点（例如实现
      ``MyAppAuthProvider(AuthProvider)``：构造 ``self.router = APIRouter()``，
      用 ``self.include_parent_endpoints(AuthProvider(), sub_prefix="/auth")``
      复用父类端点，再在 ``register_endpoints()`` 里追加业务专属端点），
      或直接 ``use_providers(AuthProvider())`` 复用框架默认行为。

    校验钩子：
      ``verify_user(user, password)`` 与 ``parse_credentials(request)`` 是两个
      **可 override 的实例方法**——子类重写即可替换密码校验算法与请求体解析方式，
      端点本身无需改动（``/login`` 与 ``PUT /password`` 都走 ``self.verify_user``）。

    注册开关：
      ``settings.register_enabled`` 为 ``False`` 时**不注册** ``/register`` 端点
      （启动期生效，返回 404，OpenAPI 也不显示）。因此 prefix 冲突的继承写法
      必须把 settings 透传给父类构造函数
      （``AuthProvider(settings)``），父类才会关闭该端点。

    默认账号开关：
      ``settings.create_default_admin`` 为 ``False`` 时**不注册**
      ``/default-account`` 端点（启动期生效，返回 404，OpenAPI 也不显示）——
      框架不注入默认账号，自然没有可重设的对象。

    业务无关性：
      本类不依赖任何具体业务上下文（与具体业务模块名解耦），是框架的通用
      认证能力。业务名词应出现在业务侧的子类里，而非此处。
    """

    def __init__(self, settings: Settings | None = None) -> None:
        # 先存 settings 再调 super：基类 __init__ 末尾会调 register_endpoints()，
        # 而端点注册需要读取 settings.register_enabled（子类的额外参数同理）。
        self.settings = settings
        # settings 省略（旧的 `AuthProvider()` 调用方式）时视为注册开启，保持向后兼容
        self.register_enabled = getattr(settings, "register_enabled", True)
        # 默认账号重设端点：仅在框架会注入默认账号时才注册
        # （create_default_admin 关闭 → 库里根本没有默认账号可重设）
        self.default_account_enabled = getattr(settings, "create_default_admin", True)
        # 元数据走 super 注入；基类 __init__ 末尾会自动调用 register_endpoints()
        super().__init__(prefix="/api/v1/auth", tags=["auth"])

    async def parse_credentials(self, request: Request) -> tuple[str, str]:
        """解析用户名/密码（默认实现支持 JSON body）。

        **override 钩子**——业务侧可替换请求体解析方式（自定义 header、mTLS 等）。

        注意：本方法仅被 ``/login`` 端点在"非表单 Content-Type"分支调用（见
        ``register_endpoints`` 中 ``/login`` 的解析顺序）；表单登录直接读
        ``request.form()``，不进入本钩子。业务子类若需要"既支持表单又支持
        自定义 header"，应 override ``parse_credentials`` 把表单分支也覆盖进来。

        返回:
            (username, password)
        异常:
            HTTPException 422: 无法解析或字段缺失。
        """
        ctype = request.headers.get("Content-Type", "")
        if "application/json" in ctype:
            body = await request.json()
            username = body.get("username")
            password = body.get("password")
        else:
            # 非 JSON 也非表单：留给子类 override 处理
            raise HTTPException(status_code=422, detail="缺少 username 或 password")
        if not username or not password:
            raise HTTPException(status_code=422, detail="缺少 username 或 password")
        return str(username), str(password)

    def verify_user(self, user: User, password: str) -> bool:
        """校验用户密码（默认 bcrypt）。

        **override 钩子**——业务侧可替换校验算法（本地配置账号、SSO、LDAP 等）。
        ``/login`` 与 ``PUT /password`` 两处都走本方法。
        """
        return verify_password(password, user.password_hash)

    @staticmethod
    def _fail(code: int, key: str, status: int = 200) -> JSONResponse:
        """统一失败响应：HTTP ``status`` + {code, message, data} 信封。"""
        return JSONResponse(
            status_code=status,
            content=fail(code=code, message=t(key)).model_dump(),
        )

    def register_endpoints(self) -> None:
        """把认证端点注册到 ``self.router``。"""
        router = self.router

        # 公开注册（受 settings.register_enabled 开关控制；关闭则端点根本不注册）
        if self.register_enabled:

            @router.post(
                "/register",
                # 显式声明 Request body，让 OpenAPI schema 渲染 UserCreate 字段
                openapi_extra={
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/UserCreate"}
                            }
                        },
                        "required": True,
                    }
                },
            )
            async def register(
                request: Request,
                session: AsyncSession = Depends(get_db_session),
            ):
                """公开注册：创建普通用户（无守卫，创建的账号不具备任何特权）。"""
                try:
                    # 手动解析并校验：FastAPI 自动校验只会返回 detail，
                    # 拿不到统一信封的业务码（10216 / 10217 / 10218），故在此拦截。
                    payload = UserCreate.model_validate(await request.json())
                except (ValueError, ValidationError):
                    return AuthProvider._fail(
                        10216, "auth.register_invalid", status=422
                    )

                try:
                    await UserRepository.create_user(
                        session,
                        username=payload.username,
                        password=payload.password,
                        email=payload.email,
                    )
                    await session.commit()
                except IntegrityError:
                    # username UNIQUE 冲突：回滚后返回 409
                    await session.rollback()
                    return AuthProvider._fail(
                        10222, "auth.user_exists", status=409
                    )

                return ok(
                    message=t("auth.register_success"),
                    data={"username": payload.username, "email": payload.email},
                )

        @router.post(
            "/login",
            # OAuth2PasswordRequestForm 让 OpenAPI 自动声明 username/password 字段，
            # Swagger UI 上 /login 出现可交互的"用户名/密码"输入框。
            # tokenUrl 指向本端点（OAuth2 password flow 语义）。
            openapi_extra={
                "requestBody": {
                    "content": {
                        "application/x-www-form-urlencoded": {
                            "schema": {
                                "$ref": "#/components/schemas/OAuth2PasswordRequestForm"
                            }
                        }
                    },
                    "required": True,
                }
            },
        )
        async def login(
            request: Request,
            session: AsyncSession = Depends(get_db_session),
        ):
            """登录：签发 access + refresh 双令牌（支持表单与 JSON）。

            解析顺序（保持向后兼容 + 业务 override 钩子可用）：
              1. 若 ``Content-Type: application/x-www-form-urlencoded``，
                 直接从 ``request.form()`` 取 username/password；
              2. 否则走 ``self.parse_credentials(request)``，由业务 override
                 决定如何解析（默认实现支持 JSON）。
            """
            ctype = request.headers.get("Content-Type", "")
            if "application/x-www-form-urlencoded" in ctype:
                form = await request.form()
                username = form.get("username")
                password = form.get("password")
                if not username or not password:
                    raise HTTPException(status_code=422, detail="缺少 username 或 password")
                username, password = str(username), str(password)
            else:
                # JSON / 自定义格式：走 override 钩子（业务侧可替换）
                username, password = await self.parse_credentials(request)
            user = await UserRepository.get_user_by_username(session, username)
            if user is None or not self.verify_user(user, password):
                # 认证失败：HTTP 401 + 统一信封（code>0）
                return AuthProvider._fail(
                    10201, "auth.invalid_credentials", status=401
                )

            settings = _settings(request)
            access = create_access_token(settings, subject=user.username)
            refresh = create_refresh_token(settings, subject=user.username)

            # refresh 落库（支持吊销/轮转）
            await UserRepository.create_refresh_token(
                session,
                user_id=user.id,
                token=refresh,
                expires_at=_refresh_expiry(settings),
            )
            await session.commit()

            return ok(data={ACCESS_KEY: access, REFRESH_KEY: refresh})

        @router.post(
            "/refresh",
            openapi_extra={
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/RefreshTokenRequest"}
                        }
                    },
                    "required": True,
                }
            },
        )
        async def refresh(
            request: Request,
            session: AsyncSession = Depends(get_db_session),
        ):
            """刷新：用 refresh_token 换取新 access（并轮转 refresh）。"""
            body = await request.json()
            old_refresh = body.get(REFRESH_KEY)
            if not old_refresh:
                return AuthProvider._fail(10207, "auth.refresh_token_missing", status=400)

            settings = _settings(request)
            try:
                payload = decode_token(old_refresh, settings.jwt_secret)
            except InvalidToken:
                return AuthProvider._fail(10208, "auth.refresh_token_invalid", status=401)

            if payload.get("type") != "refresh":
                return AuthProvider._fail(10209, "auth.token_type_error", status=400)

            # 校验库中是否存在且未吊销
            rt = await UserRepository.get_refresh_token(session, old_refresh)
            if rt is None or rt.revoked:
                return AuthProvider._fail(10210, "auth.refresh_token_revoked", status=401)

            username = payload.get("sub")
            user = await UserRepository.get_user_by_username(session, username)
            if user is None:
                return AuthProvider._fail(10211, "auth.user_not_found", status=401)

            new_access = create_access_token(settings, subject=user.username)
            new_refresh = create_refresh_token(settings, subject=user.username)

            # 轮转：吊销旧令牌，写入新令牌
            rt.revoked = True
            await UserRepository.create_refresh_token(
                session,
                user_id=user.id,
                token=new_refresh,
                expires_at=_refresh_expiry(settings),
            )
            await session.commit()

            return ok(data={ACCESS_KEY: new_access, REFRESH_KEY: new_refresh})

        @router.post(
            "/logout",
            openapi_extra={
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/RefreshTokenRequest"}
                        }
                    },
                    "required": True,
                }
            },
        )
        async def logout(
            request: Request,
            session: AsyncSession = Depends(get_db_session),
        ):
            """登出：吊销当前 refresh_token。"""
            body = await request.json()
            old_refresh = body.get(REFRESH_KEY)
            if not old_refresh:
                return fail(code=10207, message=t("auth.refresh_token_missing"))

            revoked = await UserRepository.revoke_refresh_token(session, old_refresh)
            await session.commit()
            if not revoked:
                return AuthProvider._fail(10210, "auth.refresh_token_revoked", status=400)
            return ok(data={"logged_out": True})

        @router.put(
            "/password",
            openapi_extra={
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {"$ref": "#/components/schemas/PasswordChange"}
                        }
                    },
                    "required": True,
                }
            },
        )
        async def change_password(
            request: Request,
            user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
        ):
            """修改当前登录用户自己的密码（需携带 access 令牌）。"""
            try:
                # 手动解析并校验：FastAPI 自动校验只会返回 detail，
                # 拿不到统一信封的业务码（10216 / 10217 / 10218），故在此拦截。
                payload = PasswordChange.model_validate(await request.json())
            except (ValueError, ValidationError):
                return AuthProvider._fail(
                    10217, "auth.password_change_invalid", status=422
                )

            if not self.verify_user(user, payload.old_password):
                return AuthProvider._fail(10212, "auth.old_password_wrong", status=401)

            # 用户行已由 get_current_user 载入同一会话，update_password_hash 必然命中
            await UserRepository.update_password_hash(
                session, user.id, hash_password(payload.new_password)
            )
            await session.commit()
            return ok(message=t("auth.password_changed"), data={"changed": True})

        # 默认账号重设：只对「默认账号」生效（框架首启注入的那一个运维账号）
        if self.default_account_enabled:

            @router.put(
                "/default-account",
                openapi_extra={
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/DefaultAccountReset"
                                }
                            }
                        },
                        "required": True,
                    }
                },
            )
            async def reset_default_account(
                request: Request,
                session: AsyncSession = Depends(get_db_session),
                token_user: User | None = Depends(get_current_user_optional),
            ):
                """重设**默认账号**的用户名 / 密码（可只改其一，也可一并重设）。

                授权（两条通道，任一即可）：
                  1. 请求体携带当前凭据 ``current_username`` + ``current_password``；
                  2. 携带默认账号自己的 access 令牌（``Authorization: Bearer ***``）。

                作用范围：仅默认账号（``default_account`` 标记表指向的用户）——
                普通注册用户调用返回 403。

                副作用：用户名是 JWT 的 ``sub``，改名后旧 access / refresh 令牌
                必然失效；本端点吊销旧 refresh 并**换发新双令牌**（响应 data 内）。
                """
                try:
                    # 手动解析并校验：FastAPI 自动校验只会返回 detail，
                    # 拿不到统一信封的业务码（10216 / 10217 / 10218），故在此拦截。
                    payload = DefaultAccountReset.model_validate(await request.json())
                except (ValueError, ValidationError):
                    return AuthProvider._fail(
                        10218, "auth.default_account_invalid", status=422
                    )

                target = await DefaultAccountRepository.get_default_user(session)
                if target is None:
                    # 从未注入默认账号，或默认账号已被删除（标记悬空）
                    return AuthProvider._fail(
                        10223, "auth.default_account_not_found", status=404
                    )

                # 授权：请求体凭据优先；否则看令牌是否属于默认账号
                if payload.current_username is not None:
                    if (
                        payload.current_username != target.username
                        or payload.current_password is None
                        or not self.verify_user(target, payload.current_password)
                    ):
                        return AuthProvider._fail(
                            10201, "auth.invalid_credentials", status=401
                        )
                elif token_user is not None:
                    if token_user.id != target.id:
                        return AuthProvider._fail(
                            10213, "auth.default_account_only", status=403
                        )
                else:
                    return AuthProvider._fail(10202, "auth.token_missing", status=401)

                new_username = payload.new_username or target.username

                # 用户名唯一性预检（先查后改，避免脏写后再回滚）
                if payload.new_username and payload.new_username != target.username:
                    clash = await UserRepository.get_user_by_username(
                        session, payload.new_username
                    )
                    if clash is not None:
                        return AuthProvider._fail(10222, "auth.user_exists", status=409)

                # 换发新令牌：JWT 的 sub 是用户名，改名后旧令牌必然失效。
                # 令牌签发放在数据库写入之前：纯计算失败时不产生任何状态变更。
                settings = _settings(request)
                access = create_access_token(settings, subject=new_username)
                refresh = create_refresh_token(settings, subject=new_username)

                # ⚠️ 单事务（2026-12-25 修复）：改名/改密、吊销旧 refresh、
                #   写入新 refresh 必须在**同一个**事务里一次 commit。
                #   旧实现分两次 commit → 第二阶段异常时旧 refresh 已被吊销、
                #   新令牌又没写回 → 客户端后续刷新拿到 10210 被迫登出。
                try:
                    if payload.new_username and payload.new_username != target.username:
                        await UserRepository.update_username(
                            session, target.id, payload.new_username
                        )
                    if payload.new_password:
                        await UserRepository.update_password_hash(
                            session, target.id, hash_password(payload.new_password)
                        )
                    # 旧 refresh 全部吊销（改名 / 改密后旧会话立即失效）
                    await UserRepository.revoke_user_refresh_tokens(session, target.id)
                    await UserRepository.create_refresh_token(
                        session,
                        target.id,
                        token=refresh,
                        expires_at=_refresh_expiry(settings),
                    )
                    await session.commit()
                except IntegrityError:
                    # 并发下用户名撞车（预检与写入之间的竞态）
                    await session.rollback()
                    return AuthProvider._fail(10222, "auth.user_exists", status=409)
                except Exception:
                    # 任意写入 / 换发异常都整体回滚：旧凭据与旧 refresh 保持可用，
                    # 异常继续交给全局处理器返回 500/10901（非终局错误，不触发登出）。
                    await session.rollback()
                    raise

                return ok(
                    message=t("auth.default_account_reset"),
                    data={
                        "username": new_username,
                        "password_changed": bool(payload.new_password),
                        ACCESS_KEY: access,
                        REFRESH_KEY: refresh,
                    },
                )
