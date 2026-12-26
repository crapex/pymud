"""PyPI 版本更新检查（只做探查，不自动更新）。

通过可配置的 PyPI JSON API 读取发行版本，按 PEP 440 比较当前版本，给出
是否存在更新以及对应版本的 PyPI 页面链接。
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Any, Callable

from packaging.version import InvalidVersion, Version


class UpdateCheckError(RuntimeError):
    """更新检查失败（网络 / 解析 / 数据格式异常）。"""


DEFAULT_PYPI_URL = "https://pypi.org/pypi/pymud/json"
PROJECT_URL = "https://pypi.org/project/pymud/"


def _default_fetch(url: str, timeout: float) -> Any:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "pymud-update-check"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _current_version() -> str:
    try:
        import importlib.metadata

        return importlib.metadata.version("pymud")
    except Exception:  # noqa: BLE001 - 元数据缺失时继续用兜底版本
        return "0.0.0"


def _pick_latest(releases: Any, include_prerelease: bool) -> str | None:
    if not isinstance(releases, dict):
        return None
    candidates: list[tuple[Version, str]] = []
    for raw_version, files in releases.items():
        if not isinstance(files, list) or not files:
            continue
        try:
            parsed = Version(str(raw_version))
        except InvalidVersion:
            continue
        if not include_prerelease and parsed.is_prerelease:
            continue
        candidates.append((parsed, str(raw_version)))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[-1][1]


def check_for_update(
    *,
    current_version: str | None = None,
    pypi_url: str = DEFAULT_PYPI_URL,
    timeout: float = 5.0,
    include_prerelease: bool = False,
    fetch_json: Callable[[str, float], Any] | None = None,
) -> dict[str, Any]:
    """检查 PyPI 上是否有比当前更新的版本。

    当前版本本身是预发布/dev 版时，即使 ``include_prerelease=False`` 也会把
    PyPI 的预发布版本纳入候选；稳定版当前默认只看稳定版。
    """
    current = str(current_version or _current_version())
    fetch = fetch_json or _default_fetch
    try:
        payload = fetch(pypi_url, float(timeout))
    except UpdateCheckError:
        raise
    except Exception as exc:  # noqa: BLE001 - 网络/超时/解码错误统一归类
        raise UpdateCheckError(f"PyPI 请求失败：{exc}") from exc
    if not isinstance(payload, dict):
        raise UpdateCheckError("PyPI 返回格式非法")

    allow_pre = bool(include_prerelease)
    try:
        current_parsed = Version(current)
    except InvalidVersion:
        current_parsed = None
    if current_parsed is not None and current_parsed.is_prerelease:
        allow_pre = True

    latest = _pick_latest(payload.get("releases"), allow_pre)
    if latest is None:
        info = payload.get("info")
        raw_info = info.get("version") if isinstance(info, dict) else None
        if isinstance(raw_info, str) and raw_info:
            latest = raw_info

    has_update = False
    if latest:
        try:
            latest_parsed = Version(latest)
            if current_parsed is None:
                current_parsed = Version(current)
            has_update = latest_parsed > current_parsed
        except InvalidVersion:
            has_update = False

    url = (
        f"https://pypi.org/project/pymud/{urllib.parse.quote(str(latest), safe='._+-!')}/"
        if latest
        else PROJECT_URL
    )
    return {
        "current_version": current,
        "latest_version": latest,
        "has_update": has_update,
        "url": url,
        "project_url": PROJECT_URL,
    }
