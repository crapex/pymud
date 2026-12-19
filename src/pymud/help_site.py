"""内置 Sphinx 帮助站点（dirhtml）挂载。

文档由 ``docs/help`` 的 Sphinx 工程构建为 dirhtml：
- 开发/源码树：优先使用 ``<repo_root>/docs/help/_build/dirhtml``；
- wheel 安装：回落到包内 ``pymud/_data/help``（由构建钩子打包）。

挂载顺序必须早于 SPA 的 ``/``（由 app.py 保证），否则 SPA fallback 会吞掉
``/help/*``。``/help`` 也在 SPA fallback 排除前缀里，缺失资源不会回落到前端路由。
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from pymud.static_mime import MimeSafeStaticFiles, patch_mimetypes

if TYPE_CHECKING:
    from pymud.app import PymudFastAPIApp

logger = logging.getLogger(__name__)

# 包根 = src/pymud/（测试可 monkeypatch）
_PACKAGE_DIR = Path(__file__).resolve().parent
_DATA_DIRNAME = "_data"
_BUILD_REL = Path("docs/help/_build/dirhtml")
_PACKAGED_REL = Path(f"{_DATA_DIRNAME}/help")

_HELP_MISSING_MSG = "帮助文档尚未构建或未随包安装"


def resolve_help_dir() -> Path:
    """返回帮助文档根目录（源码树构建产物优先，包内数据回落）。"""
    source = _PACKAGE_DIR.parent.parent / _BUILD_REL
    if (source / "index.html").is_file():
        return source.resolve()

    packaged = _PACKAGE_DIR / _PACKAGED_REL
    if (packaged / "index.html").is_file():
        return packaged.resolve()

    # 都不存在时返回源码树候选（便于日志/排障）
    return source.resolve()


def _missing_help_app() -> Starlette:
    async def missing(_request) -> Response:
        return JSONResponse({"detail": _HELP_MISSING_MSG}, status_code=503)

    # 同时覆盖 /help 与 /help/...
    return Starlette(routes=[Route("/", missing), Route("/{path:path}", missing)])


def mount_help(app: PymudFastAPIApp, help_dir: Path | None = None) -> bool:
    """把 dirhtml 帮助站点挂到 ``/help``。

    返回是否真正挂载了静态目录。目录缺失时仍挂载 503 stub，避免落到 SPA。
    """
    fastapi_app = app.app
    patch_mimetypes()
    root = (help_dir or resolve_help_dir()).resolve()
    index_html = root / "index.html"

    if index_html.is_file():
        fastapi_app.mount(
            "/help",
            MimeSafeStaticFiles(directory=root, html=True, check_dir=True),
            name="help",
        )
        logger.info("帮助文档已挂载：%s", root)
        return True

    logger.warning("帮助文档目录不存在或缺少 index.html，/help 将返回 503：%s", root)
    fastapi_app.mount("/help", _missing_help_app(), name="help-missing")
    return False
