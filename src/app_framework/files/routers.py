"""文件管理 REST 路由。

启动期装配：
  本模块对外暴露 ``FilesProvider``（``RouterProvider`` 的具体子类），
  业务侧通过 ``FrameworkApp.use_providers(FilesProvider(settings, hub=...))``
  挂载，默认挂到 ``/api/v1/files`` 下。

业务无关性：
  FilesProvider 不依赖任何具体业务上下文（不使用具体业务模块名），是框架的
  通用文件管理能力。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app_framework.auth.dependencies import get_current_user
from app_framework.config.settings import Settings
from app_framework.core.router_provider import RouterProvider
from app_framework.files.locks import FileLocked, LockManager, NotLockOwner
from app_framework.files.storage import (
    BinaryFileError,
    FileNotFound,
    FileStorage,
    FileTargetExists,
    PathError,
    QuotaExceededError,
    SizeLimitError,
)
from app_framework.i18n import t
from app_framework.persistence.engine import get_db_session
from app_framework.persistence.models import User
from app_framework.response import fail, ok

if TYPE_CHECKING:
    from app_framework.files.ws import FilesEventHub

# 文件域业务码（复用现有分段）
FILE_PARAM_ERROR = 20101        # 路径非法（框架文件功能 201xx）
FILE_TYPE_REJECTED = 20103      # 非文本类型（框架文件功能 201xx）
FILE_SIZE_LIMIT = 20104         # 超过单文件上限（框架文件功能 201xx）
FILE_QUOTA_EXCEEDED = 20105     # 超过目录配额（框架文件功能 201xx）
FILE_NOT_FOUND = 20102          # 文件不存在（框架文件功能 201xx）
FILE_LOCKED = 20106             # 文件已被他人锁定（409 语义）
FILE_LOCK_OWNER_ERROR = 20107   # 非锁持有者操作
FILE_DELETE_ERROR = 20108       # 删除失败
FILE_RENAME_ERROR = 20109       # 重命名失败（409 语义）

# 错误类型 -> (业务码, i18n key)
_ERROR_MAP: dict[type[Exception], tuple[int, str]] = {
    PathError: (FILE_PARAM_ERROR, "files.path_error"),
    BinaryFileError: (FILE_TYPE_REJECTED, "files.type_rejected"),
    SizeLimitError: (FILE_SIZE_LIMIT, "files.size_limit"),
    QuotaExceededError: (FILE_QUOTA_EXCEEDED, "files.quota_exceeded"),
    FileNotFound: (FILE_NOT_FOUND, "files.not_found"),
    FileLocked: (FILE_LOCKED, "files.locked"),
    NotLockOwner: (FILE_LOCK_OWNER_ERROR, "files.lock_owner_error"),
    FileTargetExists: (FILE_RENAME_ERROR, "files.target_exists"),
}


class FilesProvider(RouterProvider):
    """框架自带文件管理 REST 端点（RouterProvider 的具体子类）。

    挂在 ``/api/v1/files`` 下：
      - ``GET  /api/v1/files/root``      获取沙箱根目录
      - ``POST /api/v1/files/upload``    上传文本文件
      - ``GET  /api/v1/files/list``      列出沙箱内全部文件
      - ``GET  /api/v1/files/content``   读取文本文件
      - ``PUT  /api/v1/files/content``   保存文本文件（需持有锁）
      - ``DELETE /api/v1/files/content`` 删除文件或目录
      - ``POST /api/v1/files/rename``    重命名或移动文件、目录
      - ``POST /api/v1/files/lock``      独占锁定文件
      - ``POST /api/v1/files/unlock``    解锁文件（仅持有者）

    全部端点经 ``get_current_user`` JWT 守卫保护；错误统一以 ``{code, message, data}``
    信封返回：
      - 路径/类型/大小/配额 → 201xx 框架文件功能段
      - 文件不存在/锁冲突/重命名 → 201xx 框架文件功能段（409 语义）

    构造参数：
      - ``settings``: 框架配置（提供沙箱根目录与限额参数）。
      - ``hub``: 可选的事件中心（``FilesEventHub``）；传 ``None`` 时不广播。

    业务无关性：
      本类不依赖任何具体业务上下文，是框架的通用文件管理能力。
    """

    def __init__(
        self,
        settings: Settings,
        hub: "FilesEventHub | None" = None,
    ) -> None:
        # 关键顺序：先存额外参数，再调 super().__init__() —— 基类 __init__ 末尾
        # 会自动调用 self.register_endpoints()，register_endpoints() 需要读取
        # self._settings / self._hub / self.storage / self.locks，因此这些属性
        # 必须在 super 之前就位。
        self._settings = settings
        self._hub = hub
        # 构造期缓存 storage / locks 实例（不再每 request 走 app.state 懒创建）
        self.storage = FileStorage(
            root_dir=settings.files_root_dir,
            max_file_size_bytes=settings.files_max_file_size_bytes,
            quota_bytes=settings.files_quota_bytes,
            extra_text_extensions=settings.files_extra_text_extensions,
        )
        self.locks = LockManager()
        # 元数据走 super 注入；基类 __init__ 末尾会自动调用 register_endpoints()
        super().__init__(prefix="/api/v1/files", tags=["files"])

    @staticmethod
    def _err(code: int, key: str, **kwargs: Any) -> JSONResponse:
        """统一错误响应：HTTP 200 + {code, message, data} 信封。

        支持 ``t()`` 的占位符参数化：调用方把当前文件名、配额等动态值
        通过 ``**kwargs`` 传入，渲染本地化文案。
        例：``_err(FILE_NOT_FOUND, "files.not_found", name=path)``
        """
        return JSONResponse(
            status_code=200,
            content=fail(code=code, message=t(key, **kwargs)).model_dump(),
        )

    def register_endpoints(self) -> None:
        """把文件管理端点注册到 ``self.router``。"""
        settings = self._settings
        hub = self._hub
        storage = self.storage
        locks = self.locks
        router = self.router

        @router.get("/root")
        async def root_directory(user: User = Depends(get_current_user)):
            """返回沙箱根目录及展示名称。"""
            path = str(storage.root)
            return ok(data={"path": path, "name": storage.root.name or path})

        @router.post("/upload")
        async def upload(
            request: Request,
            file: UploadFile = File(...),
            path: str = Form(...),
            user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
        ):
            """上传文本文件到沙箱内指定路径。"""
            try:
                data = await file.read()
                storage.write(path, data)
            except tuple(_ERROR_MAP) as exc:
                code, key = _ERROR_MAP[type(exc)]
                return FilesProvider._err(code, key)
            if hub is not None:
                hub.publish("upload", path, user.username)
            return ok(data={"path": path, "size": len(data)})

        @router.get("/list")
        async def list_files(
            request: Request,
            user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
        ):
            """列出沙箱内全部文件（含子目录）。"""
            return ok(data=storage.list_tree())

        @router.get("/content")
        async def read_content(
            request: Request,
            path: str,
            user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
        ):
            """读取文本文件内容。"""
            try:
                content = storage.read(path)
            except tuple(_ERROR_MAP) as exc:
                code, key = _ERROR_MAP[type(exc)]
                # 参数化示例：files.not_found 把当前文件名拼进文案
                # → zh-CN: "文件 readme.md 不存在"
                # → en-US: "File readme.md not found"
                return FilesProvider._err(code, key, name=path)
            return ok(data={"path": path, "content": content})

        @router.put("/content")
        async def save_content(
            request: Request,
            payload: dict,
            user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
        ):
            """保存文本文件内容（要求当前用户持有该文件的锁）。"""
            path = payload.get("path", "")
            content = payload.get("content", "")
            # 锁检查：未加锁或非持有者均拒绝
            owner = locks.owner_of(path)
            if owner is None:
                return FilesProvider._err(FILE_LOCKED, "files.lock_required")
            if owner != user.username:
                return FilesProvider._err(FILE_LOCKED, "files.locked")
            try:
                storage.write(path, content.encode("utf-8"))
            except tuple(_ERROR_MAP) as exc:
                code, key = _ERROR_MAP[type(exc)]
                return FilesProvider._err(code, key)
            if hub is not None:
                hub.publish("save", path, user.username)
            return ok(data={"path": path})

        @router.delete("/content")
        async def delete_content(
            path: str,
            user: User = Depends(get_current_user),
        ):
            """删除文件或目录，先释放当前用户自己的锁。"""
            owner = locks.owner_of(path)
            if owner is not None and owner != user.username:
                return FilesProvider._err(FILE_LOCKED, "files.locked")
            try:
                if owner is not None:
                    locks.release(path, user.username)
                storage.delete(path)
            except tuple(_ERROR_MAP) as exc:
                code, key = _ERROR_MAP[type(exc)]
                return FilesProvider._err(code, key, name=path)
            except OSError:
                return FilesProvider._err(FILE_DELETE_ERROR, "files.delete_error")
            if hub is not None:
                hub.publish("delete", path, user.username)
            return ok(data={"path": path})

        @router.post("/rename")
        async def rename_content(
            payload: dict,
            user: User = Depends(get_current_user),
        ):
            """重命名或移动文件、目录，先释放当前用户自己的锁。"""
            from_path = payload.get("from")
            to_path = payload.get("to")
            if (
                not isinstance(from_path, str) or not from_path
                or not isinstance(to_path, str) or not to_path
            ):
                return FilesProvider._err(FILE_PARAM_ERROR, "files.path_error")
            owner = locks.owner_of(from_path)
            if owner is not None and owner != user.username:
                return FilesProvider._err(FILE_LOCKED, "files.locked")
            try:
                if owner is not None:
                    locks.release(from_path, user.username)
                storage.rename(from_path, to_path)
            except tuple(_ERROR_MAP) as exc:
                code, key = _ERROR_MAP[type(exc)]
                return FilesProvider._err(code, key, name=from_path)
            except OSError:
                return FilesProvider._err(FILE_RENAME_ERROR, "files.rename_error")
            if hub is not None:
                hub.publish("rename", to_path, user.username)
            return ok(data={"from": from_path, "to": to_path})

        @router.post("/lock")
        async def lock_file(
            request: Request,
            payload: dict,
            user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
        ):
            """锁定文件开始编辑（独占）。"""
            path = payload.get("path", "")
            try:
                locks.acquire(path, user.username)
            except FileLocked:
                return FilesProvider._err(FILE_LOCKED, "files.locked")
            if hub is not None:
                hub.publish("lock", path, user.username)
            return ok(data={"path": path, "locked_by": user.username})

        @router.post("/unlock")
        async def unlock_file(
            request: Request,
            payload: dict,
            user: User = Depends(get_current_user),
            session: AsyncSession = Depends(get_db_session),
        ):
            """解锁文件（仅持有者可操作）。"""
            path = payload.get("path", "")
            try:
                locks.release(path, user.username)
            except FileLocked:
                return FilesProvider._err(FILE_LOCKED, "files.not_locked")
            except NotLockOwner:
                return FilesProvider._err(FILE_LOCK_OWNER_ERROR, "files.lock_owner_error")
            if hub is not None:
                hub.publish("unlock", path, user.username)
            return ok(data={"path": path})
