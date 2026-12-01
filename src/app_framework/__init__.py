"""可复用的异步 FastAPI 服务框架。"""

from importlib.metadata import PackageNotFoundError, version

try:
    # 从已安装的发行包元数据取版本 —— 与 pyproject.toml 同源，不会随升版漂移。
    # 此前这里硬编码 "0.1.0"，而 pyproject 早已是 0.5.0 —— 漂移长期无人察觉。
    __version__ = version("app-framework")
except PackageNotFoundError:  # pragma: no cover - 未安装（源码直跑）时的兜底
    __version__ = "0.0.0"

__all__ = ["__version__"]
