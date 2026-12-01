"""启动期业务路由装配原语：RouterProvider 抽象。

设计动机：业务应用（继承 FrameworkApp）在启动期需要把若干 APIRouter
挂到 FastAPI 实例上。``RouterProvider`` 是 OO 范式的承载者，封装
prefix/tags 元数据并通过 ``register_endpoints()`` 注册端点，业务侧
通过 ``app.use_providers(...)`` 一次性挂载。完整设计参考 AGENTS.md。
"""
from __future__ import annotations

from abc import ABC

from fastapi import APIRouter


class RouterProvider(ABC):
    """启动期路由装配原语。

    子类约束：
      1) ``__init__`` 内调用 ``super().__init__(prefix=..., tags=...)`` 声明挂载
         元数据；prefix 与 tags 通过构造参数传递，不再使用类属性（避免可变对象
         共享、子类 prefix 冲突等历史问题）。
      2) override :py:meth:`register_endpoints` 注册端点——所有 ``@self.router.get``
         等装饰器都应放在这个方法里，不要放在 ``__init__`` 里。
      3) 不直接实例化 ``RouterProvider()``（无意义）。

    与早期版本的差异：
      - 不再有抽象方法 ``router()``——``self.router`` 本身就是 APIRouter 实例字段，
        无需「履行抽象契约」。
      - 不再有类属性 ``prefix`` / ``tags``——实例属性，通过 ``__init__`` 赋值。
      - 不再有手工 ``include_router`` 父类端点的模板代码——使用本类的
        :py:meth:`include_parent_endpoints` 工具方法。

    典型用法::

        class HealthProvider(RouterProvider):
            \"\"\"健康检查路由（公开）。\"\"\"

            def __init__(self) -> None:
                super().__init__(prefix="", tags=["health"])

            def register_endpoints(self) -> None:
                @self.router.get("/healthz")
                async def healthz():
                    return ok(data={"status": "ok"})

        app.use_providers(HealthProvider())

    prefix 冲突场景（子类 prefix 与父类不同，例如框架 AuthProvider 的
    ``prefix='/api/v1/auth'`` 与子类的 ``prefix='/api/v1'``）::

        class MyAppAuthProvider(AuthProvider):
            \"\"\"继承框架 AuthProvider，加业务专属端点 /me。\"\"\"

            def __init__(self) -> None:
                # 父类 prefix='/api/v1/auth'，本类 prefix='/api/v1'——
                # 不能 super().__init__() 因为父类端点会落到 /api/v1/auth/login
                # （正确），但子类端点 /me 也会被父类 prefix 拉偏。
                # 解决：手工接管 self.router，不调 super().__init__()，
                # 用 include_parent_endpoints() 把父类端点 include 到 /auth 子路径，
                # 再在自己的 register_endpoints() 里加业务专属端点。
                self.prefix = "/api/v1"
                self.tags = ["auth", "user"]
                self.router = APIRouter()
                self.include_parent_endpoints(AuthProvider(), sub_prefix="/auth")
                # 显式调用一次 register_endpoints()，因为没调 super().__init__()
                # 钩子就不会自动触发。
                self.register_endpoints()

            def register_endpoints(self) -> None:
                @self.router.get("/me")
                async def me(user: User = Depends(get_current_user)):
                    return ok(data={"username": user.username})

    注意：
      - 普通场景（子类 prefix 与父类一致，或子类 prefix 不依赖父类）应走
        ``super().__init__(prefix=..., tags=...)``，基类 ``__init__`` 末尾会
        自动调用 ``self.register_endpoints()``，子类不必手动触发。
      - prefix 冲突场景需要「手工接管 ``self.router``」时，必须在 ``__init__``
        末尾显式调用 ``self.register_endpoints()``，否则端点不会被注册。
    """

    def __init__(
        self,
        *,
        prefix: str = "",
        tags: list[str] | None = None,
    ) -> None:
        """构造路由装配原语。

        参数:
            prefix: 挂载到 FastAPI 实例时的统一前缀。
            tags: OpenAPI 分组标签（列表；传 ``None`` 或省略则为空列表）。

        基类 ``__init__`` 末尾会自动调用 ``self.register_endpoints()``。
        prefix 冲突场景（子类不调 ``super().__init__()``）必须在子 ``__init__``
        末尾显式调用 ``self.register_endpoints()``。
        """
        # 元数据：实例属性（无类属性）
        self.prefix = prefix
        # 防御性拷贝：避免外部 list 被本实例持有后被外部修改
        self.tags = list(tags) if tags is not None else []
        # 端点容器：APIRouter 实例（不再是抽象方法 router()）
        self.router = APIRouter()
        # 钩子：调用子类的 register_endpoints() 注册端点
        self.register_endpoints()

    def register_endpoints(self) -> None:
        """子类 override 此方法注册端点。

        基类默认无操作——直接继承 ``RouterProvider`` 而不 override 的子类
        会暴露空路由（没有任何端点），这是非常明显的错误信号。

        推荐写法::

            def register_endpoints(self) -> None:
                @self.router.get("/items")
                async def list_items(...):
                    ...
        """
        # 基类故意留空。子类必须 override 才能注册端点。

    def include_parent_endpoints(
        self,
        parent: "RouterProvider",
        sub_prefix: str,
    ) -> None:
        """把父类 Provider 的端点 include 到本 Provider 的 ``self.router`` 下。

        适用场景：子类 prefix 与父类不同时（如 ``HomepageAuthProvider`` 的
        ``prefix='/api/v1'`` 与父类 ``AuthProvider`` 的 ``prefix='/api/v1/auth'``）。
        此时不能直接 ``super().__init__()``，因为父类端点会落到错误前缀。

        用法::

            class MyProvider(ParentProvider):
                def __init__(self) -> None:
                    self.prefix = "/api/v1"
                    self.tags = ["my"]
                    self.router = APIRouter()  # 绕开父类 __init__ 的自动 register
                    self.include_parent_endpoints(ParentProvider(), sub_prefix="/auth")
                    self.register_endpoints()  # 显式触发钩子

                def register_endpoints(self) -> None:
                    @self.router.get("/me")
                    async def me(...): ...

        参数:
            parent: 父类 Provider 实例（必须已构造完成）。
            sub_prefix: 父类端点在本 Provider 下的子路径前缀。
        """
        self.router.include_router(parent.router, prefix=sub_prefix)