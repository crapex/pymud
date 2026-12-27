# Configuration file for the Sphinx documentation builder.
# PyMUD user help docs (Sphinx source).
#
# 两种发布形态共用本工程：
#   1) 公开静态站（readthedocs / 官网）：sphinx-build -b html . _build/html
#   2) 随包内置，由后端挂到 /help：sphinx-build -b dirhtml . _build/dirhtml
#      （dirhtml 生成 <page>/index.html，便于挂载到任意子路径；正文链接请保持相对路径）

import importlib.metadata
import os
import re
from pathlib import Path

project = "PyMUD"
copyright = "2023-2026, pymud.cn"
author = "crapex"


def _read_project_version() -> str:
    """从最近的 pyproject.toml 读取版本号（ReadTheDocs 环境未安装 pymud 时兜底）。"""
    for parent in Path(__file__).resolve().parents[:3]:
        pyproject = parent / "pyproject.toml"
        if not pyproject.is_file():
            continue
        match = re.search(
            r'^version\s*=\s*["\']([^"\']+)["\']',
            pyproject.read_text(encoding="utf-8"),
            re.M,
        )
        if match:
            return match.group(1)
    return ""


# 版本号优先级：构建时显式注入（导出脚本传目标发布版）> 已安装包元数据 >
# 最近的 pyproject.toml（ReadTheDocs 只装文档依赖、不安装 pymud）。
_doc_version = os.environ.get("PYMUD_DOC_VERSION", "").strip()
if _doc_version:
    release = _doc_version
else:
    try:
        release = importlib.metadata.version("pymud")
    except importlib.metadata.PackageNotFoundError:
        release = _read_project_version() or "0.27.dev"

version = release

extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.viewcode",
    "sphinx_immaterial",
]

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}

templates_path = ["_templates"]
# tools/ 是截图生成脚本，不参与文档构建
exclude_patterns = ["_build", "tools", "Thumbs.db", ".DS_Store"]

language = "zh"

html_theme = "sphinx_immaterial"
html_static_path = ["_static"]
html_css_files = ["custom.css"]
html_theme_options = {
    "repo_url": "https://github.com/crapex/pymud",
    "repo_name": "PyMUD",
    "icon": {"logo": "material/book-open-variant"},
    # 禁用 Sphinx-Immaterial 构建期下载/打包 Roboto、Roboto Mono 网页字体：
    # 发布包帮助站点不随附任何字体文件（仅使用系统字体回退栈）。
    "font": False,
    "features": [
        "navigation.expand",
        "navigation.sections",
        "toc.follow",
        "toc.sticky",
        "search.share",
    ],
}

myst_enable_extensions = [
    "colon_fence",
    "deflist",
    "tasklist",
    "fieldlist",
    "attrs_inline",
]

# 生成标题锚点，支持正文里 [文字](#标题锚点) 形式的页内跳转
myst_heading_anchors = 3


def _normalize_language(app, config):
    """ReadTheDocs 会以 ``-D language=zh-CN`` 覆盖配置；归一为 Sphinx/主题认识的 ``zh``。"""
    if config.language in {"zh-CN", "zh_CN"}:
        config.language = "zh"


def setup(app):
    app.connect("config-inited", _normalize_language)
