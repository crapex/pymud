"""Vue dist/ 静态资源挂载 + SPA fallback 辅助。

本项目不入框架（homepage 特有），负责把前端构建产物挂到 FastAPI 应用上，
并在未匹配的 GET 请求时回退到 index.html，实现前端路由（/login 等）可直达。

注意：`app.app.mount(mount_path, ...)` 会"吃掉"该路径下的所有请求；
SPA fallback 必须在 mount 之后通过 404 异常处理器注册，才能兜住
StaticFiles 未命中（如前端路由路径）的请求。
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from pathlib import Path

from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse, Response

from pymud.static_mime import MimeSafeStaticFiles, asset_media_type, patch_mimetypes

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp

logger = logging.getLogger(__name__)

# SPA fallback 需要排除的路径前缀/路径：这些走真实的 API/框架路由
# （注意：/api 与 /fonts 都按前缀排除 —— /fonts/default/xxx.ttf 缺文件时必须
#  回 404，落到 SPA 兜底会让用户下载到一整个 index.html）
_SPA_EXCLUDED_PREFIXES = (
    "/api",
    "/fonts",
    "/help",
)

_SPA_EXCLUDED_PATHS = {
    "/docs",
    "/openapi.json",
    "/redoc",
    "/healthz",
}

# 前端未构建时兜底响应（503 + 提示），保证服务可起、客户端能感知
# ⚠️ 文案里的目录名**不能写死**：被 APP_SPA_DIST_DIR 切到其它目录时，写死
#    "cd frontend-web" 会把用户引到错误的目录去构建。
_DIST_MISSING_MSG = "前端尚未构建，请先在 {dist_dir} 下执行 npm run build"


def _dist_missing_msg(dist_dir: Path) -> str:
    """未构建提示语 —— 指向**实际**的构建目录（可被 APP_SPA_DIST_DIR 切走）。"""
    return _DIST_MISSING_MSG.format(dist_dir=dist_dir)

# 入口 HTML 的缓存指令：必须每次回源校验（no-cache 允许 304，但不许直接用缓存）。
# 带 hash 的 assets 文件名就是内容指纹，可长缓存，不受影响。
_INDEX_CACHE_CONTROL = "no-cache"

class _NoCacheHtmlStaticFiles(MimeSafeStaticFiles):
    """只给 HTML 入口加 ``Cache-Control: no-cache``。

    StaticFiles 默认不发 Cache-Control，浏览器会按 Last-Modified 启发式缓存
    index.html —— 而入口 HTML 决定加载哪一版 bundle，缓存住它等于用户看不到新
    构建的界面（2026-10-06 事故）。资源文件（带 hash）保持浏览器默认的长缓存。

    MIME 由父类（``MimeSafeStaticFiles``）按扩展名强制，不依赖系统 MIME 库；
    HTML 判定同样**按扩展名**做 —— 靠 ``media_type`` 判断的话，在注册表被污染
    的机器上 media_type 就是 ``text/plain``，缓存策略会静默失效。
    """

    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        if asset_media_type(args[0]) == "text/html":
            response.headers["Cache-Control"] = _INDEX_CACHE_CONTROL
        return response


def mount_fonts(
    app: PymudFastAPIApp,
    *,
    default_dir: Path,
    local_dir: Path,
) -> dict[str, bool]:
    """把字体目录按来源挂到 ``/fonts/<source>/`` 子路径。

    Starlette 同一路径只能挂一个 app，所以默认字体与运行目录字体不能都挂
    ``/fonts``，改用子路径区分：

    - ``default_dir``（仓库自带字体）→ ``/fonts/default/*``
    - ``local_dir``（``files_root_dir/fonts``，运行目录）→ ``/fonts/local/*``

    目录不存在时**跳过挂载**（不报错、不创建目录），只存在一个也照常挂另一个。

    **必须在 ``mount_spa`` 之前调用**：``Mount("/")`` 按注册顺序匹配，后挂的
    ``/fonts/*`` 会先被 SPA 的 ``/`` 吃掉。

    返回各来源是否真的挂上了。
    """
    fastapi_app = app.app
    mounted: dict[str, bool] = {}
    # 字体也走静态挂载：Windows 注册表可能把 .ttf/.woff2 判成 text/plain，
    # 终端字体会加载失败。这里做一次全局 MIME 兜底（幂等）。
    patch_mimetypes()
    for source, directory in (("default", default_dir), ("local", local_dir)):
        if not directory.is_dir():
            logger.info(
                "字体 目录不存在，跳过挂载：%s（%s）",
                directory,
                source,
            )
            mounted[source] = False
            continue

        fastapi_app.mount(
            f"/fonts/{source}",
            MimeSafeStaticFiles(directory=directory),
            name=f"fonts-{source}",
        )
        mounted[source] = True
    return mounted



def mount_spa(
    app: PymudFastAPIApp,
    dist_dir: Path,
    *,
    mount_path: str = "/",
) -> None:
    """把 Vue dist/ 挂载到 mount_path，并注册 SPA fallback。

    参数:
        app: 封装后的 FrameworkApp 实例（其原始 FastAPI 实例为 ``app.app``）。
        dist_dir: 前端构建产物目录（含 index.html）。
        mount_path: 静态资源挂载路径，默认 "/"。

    优先级（必须按此顺序注册）:
        1) /docs、/openapi.json、/redoc —— framework 已注册，不动
        2) /api/v1/* —— business routes，不动
        3) /healthz —— health check，不动
        4) /fonts/default/*、/fonts/local/* —— mount_fonts 注册，**必须在本函数之前**
        5) StaticFiles(dist_dir) 挂 mount_path 下（mount_path="/" 会吃掉之后注册的一切）
        6) SPA fallback：未匹配的 GET（非 /api、/fonts、/docs、/openapi.json、/healthz、/redoc）
           返回 index.html

    若 dist_dir 不存在（开发期前端还没构建），仅打 warning，
    但仍注册 404 兜底（对非 API 路径返回 503 + 提示），
    保证 FastAPI 服务可正常启动、客户端能明确感知"前端未构建"。
    """
    # 取封装实例下的原始 FastAPI 应用（FrameworkApp 面向对象封装，mount 在底层）
    fastapi_app = app.app

    # 全局 MIME 兜底：Windows 上 Python 的 mimetypes 会照抄注册表（.js → text/plain），
    # Starlette 据此发 Content-Type，浏览器会拒绝加载 ES module（黑屏）。
    # 详见 pymud/static_mime.py 模块文档。幂等，可重复调用。
    patch_mimetypes()

    index_html: Path | None = None
    if dist_dir.is_dir():
        # 5) 挂载静态资源（html=True 使 StaticFiles 直接响应 index.html 等静态文件）
        fastapi_app.mount(
            mount_path,
            _NoCacheHtmlStaticFiles(directory=dist_dir, html=True),
            name="spa",
        )
        index_html = dist_dir / "index.html"
    else:
        logger.warning(
            "静态资源目录不存在，跳过 SPA 挂载：%s（开发期请先在该目录执行 npm run build）",
            dist_dir,
        )

    @fastapi_app.exception_handler(StarletteHTTPException)
    async def spa_fallback(request, exc: StarletteHTTPException) -> Response:
        # 非 404 的 HTTPException（如 401/405/422）交给默认处理器，
        # 避免覆盖全局异常语义（例如 auth 守卫的 401 必须保留为 401）
        if exc.status_code != 404:
            return await http_exception_handler(request, exc)

        path = request.url.path
        # 6) SPA fallback：命中排除清单的路径一律返回普通 404，不回退到前端
        if path in _SPA_EXCLUDED_PATHS or path.startswith(_SPA_EXCLUDED_PREFIXES):
            return JSONResponse({"detail": "Not Found"}, status_code=404)

        # 未匹配的 GET 路径 → 回退到前端入口（单页应用路由直达）
        if index_html is not None and index_html.exists():
            return Response(
                index_html.read_text(),
                media_type="text/html",
                headers={"Cache-Control": _INDEX_CACHE_CONTROL},
            )

        # 前端未构建：返回 503 + 明确提示（指向实际构建目录）
        return JSONResponse({"detail": _dist_missing_msg(dist_dir)}, status_code=503)
