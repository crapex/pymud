"""统一运行时资源路径解析：源码树开发优先，包内 ``_data`` 安装回落。

每类资源的解析顺序：
1) 环境变量（仅 config 有 ``APP_CONFIG_DIR``）—— 部署时显式覆盖，最高优先级；
2) 开发源码树 ``<repo_root>/<资源>`` —— 改了配置立刻生效，不必重新打包；
3) 包内发布数据 ``<package_dir>/_data/<资源>`` —— wheel 安装后的布局。

包根做成模块级常量 ``_PACKAGE_DIR``，测试可 monkeypatch 到临时假包目录以覆盖安装分支。
"""
from __future__ import annotations

import os
from pathlib import Path

# 包根 = src/pymud/（本模块与本包同目录）
_PACKAGE_DIR = Path(__file__).resolve().parent

# 发布时由导出脚本把 config / fonts / frontend-web/dist 拷进此目录
_DATA_DIRNAME = "_data"


def _source_root() -> Path:
    """开发源码树仓库根：包根上溯两级（src/pymud → src → 仓库根）。"""
    return _PACKAGE_DIR.parent.parent


def _resolve(source_rel: str, packaged_rel: str) -> Path:
    source = _source_root() / source_rel
    if source.is_dir():
        return source.resolve()

    packaged = _PACKAGE_DIR / _DATA_DIRNAME / packaged_rel
    if packaged.is_dir():
        return packaged.resolve()

    # 两处都不存在时仍返回源码树候选（既有默认路径语义），由调用方决定 warning。
    return source.resolve()


def config_dir() -> Path:
    """配置目录：APP_CONFIG_DIR > 源码树 config > 包内 _data/config。"""
    override = os.environ.get("APP_CONFIG_DIR")
    if override:
        return Path(override).resolve()
    return _resolve("config", "config")


def fonts_dir() -> Path:
    """默认字体目录：源码树 fonts > 包内 _data/fonts。"""
    return _resolve("fonts", "fonts")


def spa_dist_dir() -> Path:
    """SPA 构建产物：APP_SPA_DIST_DIR > 源码树 frontend-web/dist > 包内 _data/。

    ``frontend-web/`` 是唯一前端工程。环境变量 ``APP_SPA_DIST_DIR`` 用于
    部署时覆盖产物目录（例如指向另行构建的 dist）；不设置时走源码树/包内默认产物。
    """
    override = os.environ.get("APP_SPA_DIST_DIR")
    if override:
        return Path(override).resolve()
    return _resolve("frontend-web/dist", "frontend-web/dist")


def userscripts_dir() -> Path:
    """用户脚本根：跟随配置目录的父目录（部署根），保持既有语义。"""
    return config_dir().parent / "userscripts"
