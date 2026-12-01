"""核心框架包：应用封装与启动入口。"""

from app_framework.core.lifecycle import LifecycleProvider
from app_framework.core.router_provider import RouterProvider
from app_framework.core.router_registry import RouterRegistry
from app_framework.core.app import FrameworkApp
from app_framework.core.server import Server

__all__ = [
    "LifecycleProvider",
    "RouterProvider",
    "RouterRegistry",
    "FrameworkApp",
    "Server",
]

