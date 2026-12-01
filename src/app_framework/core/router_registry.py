"""运行时动态路由注册表。

框架核心能力之一：允许业务在进程运行期按需挂载/卸载路由，
而不必在启动时一次性 include 完毕。典型场景：插件式业务模块、
后台热插拔接口、或按租户/配置动态启停的功能集。

实现要点：
  * 注册时记录本次 include 新增的路由对象身份（id），
    以便注销时精确移除，而不会影响其它已挂载路由。
  * 注册/注销后清空 Starlette 的 OpenAPI schema 缓存，
    使 /docs 与 app.openapi() 自动反映最新路由集合。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter

if TYPE_CHECKING:
    # 仅用于类型标注，避免运行时强依赖
    from fastapi import FastAPI


class RouterRegistry:
    """管理「命名 -> APIRouter」的动态注册。

    每个注册项有一个唯一名字，用于后续查询、注销与防重。
    """

    def __init__(self, fastapi_app: FastAPI, *, prefix: str = "") -> None:
        self._app = fastapi_app
        # 名字 -> 本次 include 新增的路由对象身份集合
        self._routes_by_name: dict[str, set[int]] = {}
        # 名字 -> 对应的 APIRouter（便于调试/重建）
        self._router_by_name: dict[str, APIRouter] = {}
        # 注册时统一添加的前缀（可与 register 时传入的 prefix 叠加）
        self._prefix = prefix

    # ------------------------------------------------------------------ #
    # 注册 / 注销
    # ------------------------------------------------------------------ #
    def register(
        self,
        name: str,
        router: APIRouter,
        *,
        prefix: str | None = None,
        tags: list[str] | None = None,
    ) -> None:
        """将 router 以 name 注册到运行中的 app。

        参数:
            name: 注册项唯一标识（重复注册会抛 ValueError）。
            router: 待挂载的 APIRouter（可含普通路由或 WebSocket 路由）。
            prefix: 可选额外前缀；不传时沿用注册表初始化时的 prefix。
            tags: OpenAPI 分组标签。
        """
        if name in self._routes_by_name:
            raise ValueError(f"路由名称已存在: {name}")

        # 记录 include 前已有路由身份，用于事后计算「本次新增」
        before = {id(r) for r in self._app.router.routes}
        self._app.include_router(
            router, prefix=prefix if prefix is not None else self._prefix, tags=tags or []
        )
        after = {id(r) for r in self._app.router.routes}
        self._routes_by_name[name] = after - before
        self._router_by_name[name] = router

        # 使 OpenAPI schema 重新生成，/docs 同步最新路由
        self._invalidate_openapi()

    def unregister(self, name: str) -> None:
        """注销名为 name 的路由，移除其引入的全部路由对象。

        剔除对照路由不受影响；不存在的名字抛 KeyError。
        """
        if name not in self._routes_by_name:
            raise KeyError(f"未注册的路由名称: {name}")

        target_ids = self._routes_by_name.pop(name)
        self._router_by_name.pop(name, None)

        # 从 Starlette 路由表中移除本次新增的路由对象
        self._app.router.routes = [
            r for r in self._app.router.routes if id(r) not in target_ids
        ]

        # 使 OpenAPI schema 重新生成，/docs 同步最新路由
        self._invalidate_openapi()

    # ------------------------------------------------------------------ #
    # 查询
    # ------------------------------------------------------------------ #
    def names(self) -> set[str]:
        """返回当前所有已注册的路由名称集合。"""
        return set(self._routes_by_name.keys())

    def has(self, name: str) -> bool:
        """判断某名称是否已注册。"""
        return name in self._routes_by_name

    # ------------------------------------------------------------------ #
    # 内部工具
    # ------------------------------------------------------------------ #
    def _invalidate_openapi(self) -> None:
        """清空 FastAPI 缓存的 OpenAPI schema，强制下次调用重新生成。"""
        self._app.openapi_schema = None
