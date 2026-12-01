"""认证与授权包：JWT 工具、登录端点、当前用户守卫、服务令牌（机器凭据）。

本包提供两套**互相独立**的鉴权能力：

  1. **用户会话**——``jwt.py``（签发/校验）、``routers.py``（注册/登录/刷新/
     登出/改密端点）、``dependencies.py``（``get_current_user`` 守卫）。
     面向有账号的终端用户。
  2. **服务令牌**——``service_token.py``（``require_service_token`` 守卫）。
     面向机器对机器的调用（跨机数据同步、定时任务等），与用户会话解耦：
     不依赖用户账号 / access / refresh token，凭据来自 ``settings.service_tokens``
     （多值并存即可轮换，删掉即撤销）。
"""
from app_framework.auth.service_token import (
    SERVICE_TOKEN_HEADER,
    SERVICE_TOKEN_SCHEME_NAME,
    require_service_token,
)

__all__ = [
    "SERVICE_TOKEN_HEADER",
    "SERVICE_TOKEN_SCHEME_NAME",
    "require_service_token",
]
