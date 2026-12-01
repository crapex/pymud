"""请求 ID 与结构化日志中间件。

为每个请求分配唯一 X-Request-ID，贯穿整条调用链；
并记录结构化访问日志（request_id / method / path / status / duration）。
"""
from __future__ import annotations

import logging
import time
import uuid
from contextvars import ContextVar

from fastapi import FastAPI, Request, Response

# 中间件使用的日志记录器
logger = logging.getLogger("app_framework.middleware.request_id")

# 请求 ID 在响应头中的字段名
REQUEST_ID_HEADER = "X-Request-ID"

# 当前请求的 ID。
#
# 注意：**刻意不在中间件里 reset**。异常路径上，中间件的 finally 会先于全局
# 异常处理器执行（与 i18n 的 _current_locale 同一个陷阱，见
# response/exception_handlers.py 的说明），reset 掉会让
# logger.exception 记录不到 request_id。请求级隔离由"每个请求一个 task"
# 保证——uvicorn 每次请求都新建 task，task 创建时会复制上下文。
_request_id: ContextVar[str | None] = ContextVar(
    "app_framework_request_id", default=None
)


def get_request_id() -> str | None:
    """返回当前请求 ID；不在请求上下文中（如后台任务、启动日志）时返回 None。

    日志落库时用它给每条日志打上 request_id，实现按请求检索。
    """
    return _request_id.get()


async def _request_id_middleware(request: Request, call_next) -> Response:
    """核心中间件：注入请求 ID 并记录访问日志。

    参数:
        request:   当前请求。
        call_next: 后续处理链（下一个中间件/路由）。
    返回:
        Response: 携带 X-Request-ID 的响应。
    """
    # 优先复用上游已传入的请求 ID（如网关层已分配），否则本地生成
    request_id = request.headers.get(REQUEST_ID_HEADER) or str(uuid.uuid4())
    # 写入上下文，让下游任意位置（含全局异常处理器）的日志都能关联到本次请求
    _request_id.set(request_id)

    # 记录开始时间，用于计算耗时
    start_time = time.perf_counter()
    response = await call_next(request)
    duration_ms = (time.perf_counter() - start_time) * 1000.0

    # 将请求 ID 写回响应头，便于客户端串联链路
    response.headers[REQUEST_ID_HEADER] = request_id

    # 结构化日志：以 key=value 形式输出，便于后续采集与检索
    logger.info(
        "request_id=%s method=%s path=%s status=%s duration_ms=%.2f",
        request_id,
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
    )
    return response


def setup_request_id_logging(app: FastAPI) -> None:
    """为 FastAPI 应用注册请求 ID / 日志中间件。

    参数:
        app: 被封装的 FastAPI 实例。
    """
    app.middleware("http")(_request_id_middleware)
