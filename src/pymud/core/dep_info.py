"""依赖清单采集：已安装发行包**声明过的**依赖 + 它们的版本与 LICENSE。

供「关于」面板展示（见 ``docs/design/config-page-design.md`` §9.5.1）。

口径
----
只列 **pyproject 明确声明过的** 依赖——数据源是当前发行包的
``Requires-Dist`` 元数据（由 ``[project].dependencies`` 与
``[project.optional-dependencies]`` 生成），**不是**「全部已安装的包」。
这样清单既不会随环境里偶然装了什么而膨胀，也不会因为换一种安装方式
（editable / wheel）而失真。

分组
----
- ``runtime`` —— 无 ``extra`` 标记的条目；
- ``dev`` —— 带 ``extra == "dev"`` 标记的条目；
- ``optional`` —— 其他可选 ``extra``（如 ``extra == "mcp"``）的条目。

开发依赖
--------
开发/测试工具统一声明在 ``[project.optional-dependencies].dev``（进入发行包
``Provides-Extra: dev`` 元数据），因此可与运行时依赖一起从安装元数据读取；
不再使用不会进入发行包元数据的 PEP 735 ``[dependency-groups]`` 重复声明。

LICENSE 探测
------------
逐级回退：``License-Expression``（PEP 639）→ ``License`` → ``Classifier``
映射 → ``未声明``。**探测不出就如实标注，不猜。**
"""
from __future__ import annotations

import importlib.metadata
import re
from typing import Any, Dict, List, Tuple

__all__ = ["collect_python_dependencies", "detect_license"]


#: 发行包名（本项目自身）。依赖清单以它的元数据为准。
_PROJECT_DISTRIBUTION = "pymud"

#: 无法识别时的占位文案。
_UNKNOWN_LICENSE = "未声明"
_UNKNOWN_VERSION = "未知"

#: trove classifier → SPDX 标识的映射（``License :: OSI Approved :: …``）。
#:
#: 只收常见几种；映射表查不到就落到「未声明」，不臆测。
_CLASSIFIER_LICENSES: Dict[str, str] = {
    "MIT": "MIT",
    "BSD License": "BSD",
    "Apache Software License": "Apache-2.0",
    "GNU General Public License v2 (GPLv2)": "GPL-2.0",
    "GNU General Public License v3 (GPLv3)": "GPL-3.0",
    "GNU Lesser General Public License v2 (LGPLv2)": "LGPL-2.0",
    "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0",
    "GNU Library or Lesser General Public License (LGPL)": "LGPL",
    "ISC License (ISCL)": "ISC",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "The Unlicense (Unlicense)": "Unlicense",
    "Python Software Foundation License": "PSF-2.0",
}

#: requirement 串里的包名部分：字母 / 数字 / 下划线 / 点 / 连字符。
_NAME_RE = re.compile(r"^[A-Za-z0-9_.\-]+")

#: ``extra == "name"`` 标记（引号可单可双）。
_EXTRA_RE = re.compile(r"""extra\s*==\s*['"]([^'"]+)['"]""")


def _split_requirement(requirement: str) -> Tuple[str, str]:
    """拆 requirement 串 → (包名, 分组)。

    分组：``runtime``（无 extra 标记）/ ``dev``（``extra == "dev"``）/
    ``optional``（其他可选 extra，如 ``extra == "mcp"``）。
    形如 ``pyyaml>=6.0.0`` 或 ``pytest>=9.1.1; extra == 'dev'``。
    """
    body, _, marker = requirement.partition(";")
    name_match = _NAME_RE.match(body.strip())
    name = name_match.group(0) if name_match else body.strip()
    extra_match = _EXTRA_RE.search(marker)
    if extra_match is None:
        group = "runtime"
    elif extra_match.group(1) == "dev":
        group = "dev"
    else:
        group = "optional"
    return name, group


def detect_license(distribution_name: str) -> str:
    """探测某个已安装发行包的 LICENSE 标识。

    顺序：``License-Expression`` → ``License`` → ``Classifier`` → ``未声明``。
    """
    try:
        metadata = importlib.metadata.metadata(distribution_name)
    except importlib.metadata.PackageNotFoundError:
        return _UNKNOWN_LICENSE

    expression = metadata.get("License-Expression")
    if expression and expression.strip():
        return expression.strip()

    license_field = metadata.get("License")
    if license_field and license_field.strip():
        return license_field.strip()

    for classifier in metadata.get_all("Classifier") or []:
        prefix = "License :: OSI Approved :: "
        if classifier.startswith(prefix):
            short = classifier[len(prefix):]
            identifier = _CLASSIFIER_LICENSES.get(short)
            if identifier:
                return identifier
    return _UNKNOWN_LICENSE


def _distribution_version(distribution_name: str) -> str:
    """已安装发行包的版本；查不到就标「未知」。"""
    try:
        return importlib.metadata.version(distribution_name)
    except importlib.metadata.PackageNotFoundError:
        return _UNKNOWN_VERSION


def collect_python_dependencies() -> Dict[str, List[Dict[str, Any]]]:
    """采集本项目**声明过的**依赖：包名 / 版本 / LICENSE。

    返回 ``{"runtime": [...], "dev": [...], "optional": [...]}``。
    """
    groups: Dict[str, List[Dict[str, Any]]] = {
        "runtime": [],
        "dev": [],
        "optional": [],
    }
    try:
        requirements = importlib.metadata.requires(_PROJECT_DISTRIBUTION) or []
    except importlib.metadata.PackageNotFoundError:
        return groups

    for requirement in requirements:
        name, group = _split_requirement(requirement)
        if not name:
            continue
        groups[group].append({
            "name": name,
            "version": _distribution_version(name),
            "license": detect_license(name),
        })
    return groups
