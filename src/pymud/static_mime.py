"""静态资源 MIME 类型兜底（Windows 注册表污染免疫层）。

背景
----
Windows 上 Python 的 ``mimetypes`` 会从注册表读「扩展名 → MIME」映射，而且
**注册表里的值会覆盖 Python 内置的默认值**。老系统（Windows Server 2012 等）
里 ``HKCR\\.js`` 常带 ``PerceivedType=text``（或缺失 ``Content Type``），于是::

    mimetypes.guess_type("index-xxx.js")  ->  ("text/plain", None)

Starlette 的 ``FileResponse`` 直接拿 ``mimetypes.guess_type()`` 决定
``Content-Type``，ES module 就被发成 ``text/plain``；浏览器按 HTML 规范做严格
MIME 检查，直接拒绝加载（页面黑屏）::

    Failed to load module script: Expected a JavaScript-or-Wasm module script
    but the server responded with a MIME type of "text/plain".

改注册表能治标（还要管理员权限、且下次装软件可能再被改回去）；代码里
**不信任注册表**才是治本：静态资源自带一张与平台无关的 MIME 表，由
``MimeSafeStaticFiles`` 在响应时强制改写 ``Content-Type``。

用法::

    from pymud.static_mime import MimeSafeStaticFiles, patch_mimetypes

    patch_mimetypes()                              # 全局兜底（可选，但建议）
    app.mount("/assets", MimeSafeStaticFiles(directory=dist))
"""
from __future__ import annotations

import mimetypes
import os
from typing import TYPE_CHECKING

from starlette.responses import Response
from starlette.staticfiles import StaticFiles

if TYPE_CHECKING:
    from starlette.types import Scope

# 与平台无关的静态资源 MIME 表。
#
# 只收录 Web 前端构建产物 / 终端字体会用到的扩展名 —— 不做全量 MIME 库，
# 也不追求覆盖所有类型：不在表里的扩展名继续走 Starlette 的兜底行为
# （guess_type 失败 → application/octet-stream），不会因此报错。
WEB_ASSET_MIME_TYPES: dict[str, str] = {
    # 脚本与样式：ES module 必须是非 text/plain 的 JavaScript MIME，
    # 否则浏览器按规范直接拒绝加载（黑屏根因）。
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    # 数据与文档
    ".json": "application/json",
    ".map": "application/json",
    ".webmanifest": "application/manifest+json",
    ".html": "text/html",
    ".htm": "text/html",
    ".txt": "text/plain",
    ".xml": "application/xml",
    ".wasm": "application/wasm",
    # 图片与图标
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".ico": "image/x-icon",
    # 字体（终端字体经 /fonts/* 静态挂载下发）
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".eot": "application/vnd.ms-fontobject",
}


def asset_media_type(path: str | os.PathLike[str]) -> str | None:
    """按扩展名返回与平台无关的 MIME 类型；不在表里返回 ``None``。

    只看扩展名，不读文件、不碰系统 MIME 库，因此结果在任何操作系统上一致。
    """
    suffix = os.path.splitext(os.fspath(path))[1].lower()
    if not suffix:
        return None
    return WEB_ASSET_MIME_TYPES.get(suffix)


def asset_content_type(path: str | os.PathLike[str]) -> str | None:
    """同 :func:`asset_media_type`，但补上 ``charset``（text/* 必须带）。

    返回值可直接作为 HTTP ``Content-Type`` 头值；扩展名不在表里时返回 ``None``。
    """
    media_type = asset_media_type(path)
    if media_type is None:
        return None
    if media_type.startswith("text/"):
        return f"{media_type}; charset=utf-8"
    return media_type


def patch_mimetypes() -> None:
    """把平台无关的 MIME 表写回全局 ``mimetypes``（幂等）。

    这是第二道防线：Starlette 内部（以及任何直接用 ``FileResponse`` 的代码）
    拿到的都是修正后的类型，不只限于我们自己的 StaticFiles 子类。

    顺序很关键：**先** ``init()`` 让平台默认值（含 Windows 注册表）加载完，
    **再**用我们自己的表覆盖 —— 否则注册表里的旧值会反过来盖掉我们。
    """
    mimetypes.init()
    for ext, media_type in WEB_ASSET_MIME_TYPES.items():
        mimetypes.add_type(media_type, ext, strict=True)


class MimeSafeStaticFiles(StaticFiles):
    """按扩展名强制发 ``Content-Type`` 的 ``StaticFiles``。

    Starlette 的 ``FileResponse`` 用 ``mimetypes.guess_type()`` 决定
    ``Content-Type``，而 Windows 上这个结果来自注册表（见模块文档）。
    本类不信任它：命中我们自己的 MIME 表就改写响应头，其余情况保持原样。
    """

    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        # 304 响应只保留 cache-control / etag 等头，不该再补 content-type
        if response.status_code == 304:
            return response
        content_type = asset_content_type(full_path)
        if content_type is not None:
            response.media_type = content_type
            response.headers["content-type"] = content_type
        return response
