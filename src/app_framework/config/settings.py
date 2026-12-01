"""配置子系统：pydantic-settings + 按环境加载 YAML。

P2 可选-2：`dict[str, Any]` -> `dict[str, object]`（语义等价，避免引入 Any）。
"""
from __future__ import annotations

import os
from contextvars import ContextVar
from pathlib import Path

import yaml
from pydantic import Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

_config_dir: ContextVar[Path | None] = ContextVar("af_config_dir", default=None)
_env_name: ContextVar[str | None] = ContextVar("af_env_name", default=None)


class YamlSettingsSource(PydanticBaseSettingsSource):
    """从配置目录中加载 ``<env>.yaml``，作为配置来源。"""

    def __init__(self, settings_cls: type[BaseSettings]) -> None:
        super().__init__(settings_cls)
        cfg = _config_dir.get()
        env = _env_name.get()
        self.data: dict[str, object] = {}
        if cfg is not None and env is not None:
            path = Path(cfg) / f"{env}.yaml"
            if path.is_file():
                self.data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    def get_field_value(self, field, field_name: str):  # noqa: ANN001
        if field_name in self.data:
            return self.data[field_name], field_name, False
        return None, field_name, False

    def __call__(self) -> dict[str, object]:
        return self.data


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="APP_",
        extra="ignore",
        case_sensitive=False,
    )

    # 身份 / 运行环境
    env: str = "dev"
    app_name: str = "app-framework"
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "info"

    # FastAPI 元数据默认值（被 FrameworkApp.__init__ 用作 version / description
    # / default_locale 的「Settings 默认值」段；优先级：kwargs 显式 > settings > 框架硬编码 fallback）。
    # 业务侧通过 YAML / env 即可调整，无需修改框架代码。
    api_version: str = "0.1.0"
    api_description: str = ""
    default_locale: str = "zh-CN"

    # 认证 / JWT
    jwt_secret: str = "change-me-in-prod"
    jwt_access_expire_minutes: int = 30
    jwt_refresh_expire_days: int = 7

    # 服务令牌（机器凭据）：与用户会话解耦的通用机器凭据，供机器对机器调用
    # （跨机数据同步、定时任务等）使用，不依赖用户账号 / access / refresh token。
    # 多值并存即可轮换（同时有效），删掉某个值即撤销该凭据。
    # 可由 YAML（service_tokens: [...]）或环境变量 APP_SERVICE_TOKENS
    # （JSON 数组字符串，如 '["tok-a","tok-b"]'）加载；生产值走环境变量注入。
    service_tokens: list[str] = Field(default_factory=list)

    # CORS（默认完全放开；生产应通过 YAML 收紧）
    cors_allow_origins: list[str] = Field(default_factory=lambda: ["*"])

    # 公开注册开关（POST /api/v1/auth/register），默认开启
    # 与 create_default_admin 语义正交：后者是首启注入运维账号，前者是允许用户自助注册
    register_enabled: bool = True

    # 持久化
    db_url: str = "sqlite+aiosqlite:///./app.db"
    create_default_admin: bool = True

    # refresh token 定期清理：refresh 流程每次都插入新行，旧行只标记 revoked
    # 从不物理删除，表会持续膨胀。框架在 lifespan 里起后台任务定期清理
    # 「已撤销或已过期」且「早于保留期」的行，避免误删正在使用的令牌。
    # 保留天数；0 = 关闭清理（与 log_retention_days 的 0=关闭语义一致）。
    refresh_token_retention_days: int = 7
    # 清理任务的执行间隔（分钟）。
    refresh_token_cleanup_interval_minutes: int = 60

    # 限流开关（本期为预留，默认关闭；后续接入具体算法）
    ratelimit_enabled: bool = False

    # WebSocket 心跳：广播间隔（秒），0 = 关闭（默认）。
    # 启动还需业务侧提供 manager 与帧工厂（FrameworkApp 构造参数
    # ws_heartbeat_manager / ws_heartbeat_frame_factory）——三者齐备才开。
    ws_heartbeat_interval: float = 0

    # 文件管理（阶段 10）：受开关控制，默认关闭
    files_enabled: bool = False
    # 文件管理沙箱根目录（所有操作限制在此目录及子目录内）
    files_root_dir: str = "./files"
    # 单文件大小上限（字节），默认 2MB
    files_max_file_size_bytes: int = 2 * 1024 * 1024
    # 工作目录总配额（字节），默认 50MB
    files_quota_bytes: int = 50 * 1024 * 1024
    files_extra_text_extensions: list[str] = []

    # 进程生命周期控制（shutdown/restart 端点），默认关闭
    # 高危端点：开启后任何通过鉴权的调用方都能停止本进程
    lifecycle_enabled: bool = False
    # 优雅退出等待时长（秒）；None = 用 uvicorn 自身默认值
    lifecycle_timeout: int | None = 10

    # 日志落库开关，默认关闭。开启后日志在输出到 stderr 的同时异步批量入库
    log_db_enabled: bool = False
    # 日志独立数据库 URL；留空或与 db_url 相同时复用主引擎，
    # 否则另建引擎（此时只建日志表，不动主库的 users / refresh_tokens 等表）
    log_db_url: str = ""
    # 日志查询端点开关（GET /api/v1/logs），默认关闭。
    # 与落库开关正交：查询端点会把日志暴露给任意已登录用户，属独立权限面
    log_query_enabled: bool = False
    # 日志保留天数；0 = 永不清理，>0 时按该天数定期删除超期日志
    log_retention_days: int = 0

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls,
        init_settings,
        env_settings,
        dotenv_settings,
        file_secret_settings,
    ):
        # 配置来源优先级（高 -> 低）：初始化参数 > 环境变量 > YAML > dotenv > secret 文件
        return (
            init_settings,
            env_settings,
            YamlSettingsSource(settings_cls),
            dotenv_settings,
            file_secret_settings,
        )


def load_settings(
    config_dir: str | Path | None = None,
    env: str | None = None,
) -> Settings:
    """从 ``config_dir`` 加载 ``env`` 对应的配置（优先级：参数 > $ENV > 'dev'）。"""
    resolved_env = (
        env or _env_name.get() or os.environ.get("ENV") or "dev"
    )
    cfg = Path(config_dir) if config_dir is not None else Path("config")

    token_dir = _config_dir.set(cfg)
    token_env = _env_name.set(resolved_env)
    try:
        return Settings(env=resolved_env)
    finally:
        _config_dir.reset(token_dir)
        _env_name.reset(token_env)
