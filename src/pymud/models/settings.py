
from __future__ import annotations

import ipaddress
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Union, Tuple, Optional, Annotated, List, Literal
import yaml
import json
import re
from pathlib import Path

from pydantic import BaseModel, Field, BeforeValidator, field_validator
from app_framework.config.settings import Settings as FrameworkSettings

from pymud.core.config_merge import deep_merge, dig, path_exists
from pymud.i18n import t
from pymud.constants import PYMUD_APP_NAME, PYMUD_APP_INFO
from pymud.paths import userscripts_dir

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SettingsSource:
    """配置加载期的**来源快照**：回答「某个键的值来自哪一层」。

    保留基线（``config/default.yaml``）与用户（启动目录 ``pymud.yaml`` 等）
    两层的**原始 dict**——判定必须基于「原始 dict 里键是否存在」，
    而不是比较值：用户显式写了与默认值相同的值时，仍应算「用户配置」。

    来源分档：

    - ``user`` —— 该键存在于用户配置文件
    - ``baseline`` —— 用户文件没有，但基线 ``default.yaml`` 里有
    - ``model`` —— 两个文件都没有，取 pydantic 字段默认值

    环境变量层（``APP_*``，只作用于 ``fastapi`` 段）不在这里判定——
    它依赖运行时的 ``os.environ``，由 :mod:`pymud.core.config_store` 补上。
    """

    baseline_path: Path
    user_path: Optional[Path] = None
    baseline: Dict[str, Any] = field(default_factory=dict)
    user: Dict[str, Any] = field(default_factory=dict)

    def source_of(self, path: str) -> str:
        """判定点号路径的来源，返回 ``user`` / ``baseline`` / ``model``。

        容器段（``Dict[str, X]``）按**内部键名**判定：用户文件里写了个空的
        ``sessions: {}`` 只是占位，不算「配置过」——否则整段会被标成用户配置。
        """
        if path_exists(self.user, path):
            found, value = dig(self.user, path)
            if isinstance(value, dict) and not value:
                # 空容器：按没配置过处理
                found = False
            if found:
                return "user"
        if path_exists(self.baseline, path):
            return "baseline"
        return "model"


class FastAPISettings(FrameworkSettings):
    # 身份 / 运行环境

    app_name: str = Field(PYMUD_APP_NAME, description="服务名（OpenAPI 标题与日志前缀）")
    api_version: str = Field("0.1.0", description="对外暴露的 API 版本（OpenAPI 元数据），与包版本各自独立管理")
    api_description: str = Field("PyMUD FastAPI ASGI", description="API 描述（OpenAPI 元数据）")
    default_locale: str = Field("zh-CN", description="默认语言（i18n 回退语言）")

    # 监听地址和端口
    host: str = Field("0.0.0.0", description="监听地址；改后需重启")
    port: int = Field(8000, description="监听端口；改后需重启")

    # 认证 / JWT（占位值 ≥32 字节，避免 PyJWT InsecureKeyLengthWarning；生产走 APP_JWT_SECRET）
    jwt_secret: str = Field("change-me-in-prod-0123456789abcdef", description="JWT 签名密钥（只写不读）；改后已签发的令牌立即失效")
    # 文件管理：受开关控制，必须开启
    files_enabled: bool = Field(True, description="是否开放文件管理端点")
    # 文件管理沙箱根目录（所有操作限制在此目录及子目录内）
    # 注意：默认值必须是 str——pydantic 2.13+ 对 str 字段的 PosixPath 默认值会直接 ValidationError
    files_root_dir: str = Field(str(userscripts_dir()), description="文件管理沙箱根目录（只读：启动时按启动目录覆写）")
    # 单文件大小上限（字节），默认 20MB
    files_max_file_size_bytes: int = Field(20 * 1024 * 1024, description="单文件大小上限（字节）")
    # 工作目录总配额（字节），默认 500MB
    files_quota_bytes: int = Field(500 * 1024 * 1024, description="工作目录总配额（字节）")
    menu_endpoint_enabled: bool = Field(True, description="是否开放菜单端点")
    # 本机免密登录：仅直连 loopback + Host/Origin 校验通过时生效；默认关闭
    local_login_enabled: bool = Field(
        False, description="是否允许本机 loopback 直连时免密登录默认账号（默认关闭）"
    )
    # 可信反向代理（IP/CIDR 列表）：仅这些直连来源的 X-Forwarded-For / X-Real-IP 会被采信
    trusted_proxies: List[str] = Field(
        default_factory=list,
        description="可信反向代理 IP/CIDR 列表；用于解析真实客户端地址（改后需重启）",
    )

    @field_validator("trusted_proxies")
    @classmethod
    def _validate_trusted_proxies(cls, value: List[str]) -> List[str]:
        result: List[str] = []
        for item in value:
            text = str(item).strip()
            if not text:
                continue
            try:
                ipaddress.ip_network(text, strict=False)
            except ValueError as exc:
                raise ValueError(f"trusted_proxies 非法 CIDR/IP: {text}") from exc
            result.append(text)
        return result

#: 框架 ``Settings`` 继承来的字段的中文说明。
#:
#: 框架侧（app-framework）不归 pymud 管，不能为了加一句 description 就把字段
#: 在 ``FastAPISettings`` 里重复声明一遍——重复声明会把默认值**钉死**在 pymud
#: 这一侧，框架改了默认值 pymud 不会跟着动。改成一张说明表：只补文案，不碰默认值。
FASTAPI_FIELD_DESCRIPTIONS: Dict[str, str] = {
    "env": "运行环境标识（dev / prod）",
    "log_level": "日志级别（debug / info / warning / error）",
    "jwt_access_expire_minutes": "访问令牌有效期（分钟）",
    "jwt_refresh_expire_days": "刷新令牌有效期（天）",
    "service_tokens": "服务令牌（机器凭据）列表；只写不读，留空即不改",
    "cors_allow_origins": "允许的跨域来源列表（生产应收紧）",
    "register_enabled": "是否开放自助注册端点",
    "db_url": "主数据库 URL（只读：启动时按启动目录派生）",
    "create_default_admin": "首次启动是否自动创建默认管理员",
    "refresh_token_retention_days": "已撤销刷新令牌的保留天数（0 = 不清理）",
    "refresh_token_cleanup_interval_minutes": "刷新令牌清理任务的执行间隔（分钟）",
    "ratelimit_enabled": "是否启用接口限流",
    "ws_heartbeat_interval": "WebSocket 心跳广播间隔（秒），0 = 关闭",
    "files_extra_text_extensions": "文件管理里额外按文本处理的后缀列表",
    "lifecycle_enabled": "是否开放进程生命周期端点（重启 / 关闭）",
    "lifecycle_timeout": "优雅退出等待时长（秒）",
    "log_db_enabled": "日志是否异步落库",
    "log_db_url": "日志独立数据库 URL（留空 = 与主库同库）",
    "log_enabled": "是否开放日志管理端点",
    "log_retention_days": "日志保留天数（0 = 永不清理）",
}


#: Terminal 16-color slot names, matching xterm ITheme fields 1:1.
TERMINAL_COLOR_KEYS: Tuple[str, ...] = (
    "black", "red", "green", "yellow", "blue", "magenta", "cyan", "white",
    "brightBlack", "brightRed", "brightGreen", "brightYellow",
    "brightBlue", "brightMagenta", "brightCyan", "brightWhite",
)

#: Default 16 colors = xterm built-in ANSI palette (Tango).
#: Using this for the "default" preset keeps current look unchanged.
DEFAULT_TERMINAL_COLORS: Dict[str, str] = {
    "black": "#2e3436", "red": "#cc0000", "green": "#4e9a06", "yellow": "#c4a000",
    "blue": "#3465a4", "magenta": "#75507b", "cyan": "#06989a", "white": "#d3d7cf",
    "brightBlack": "#555753", "brightRed": "#ef2929", "brightGreen": "#8ae234",
    "brightYellow": "#fce94f", "brightBlue": "#729fcf", "brightMagenta": "#ad7fa8",
    "brightCyan": "#34e2e2", "brightWhite": "#eeeeec",
}

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

#: 闪烁（SGR 5/6）的**视觉形态**取值集合（M5 S5.1）。
#:
#: - ``inverse`` —— 前景/背景互换（**缺省**；纯终端版可用 ``reverse`` 精确复刻，
#:   是唯一能让各端表现完全一致的形态）；
#: - ``hidden`` —— 文字消失 / 出现（标准 ANSI 观感）；
#: - ``background`` —— 只闪底色（字不变，底色明暗交替）。
#:
#: 用户 2026-12-23 裁定：「能否做成配置项，上面三种都可选可配置？未配置情况下，
#: 默认为 A（前景/背景互换）」。
_BLINK_MODES = ("inverse", "hidden", "background")
_DEFAULT_BLINK_MODE = "inverse"

#: 粗体（SGR 1）的显示形态（用户 2026-12-25 裁定）：
#:
#: - ``none``        —— 不显示粗体效果（不加粗、不映射亮色）；
#: - ``bold``        —— 仅粗体字形（字体有真 700 face 时用真 face）；
#: - ``bright``      —— 仅高亮（16 色普通前景 → 亮色槽位）；
#: - ``bright_bold`` —— 高亮 + 粗体（缺省，保持现观感）。
_BOLD_MODES = ("none", "bold", "bright", "bright_bold")
_DEFAULT_BOLD_MODE = "bright_bold"

#: 斜体（SGR 3）的显示形态（用户 2026-12-25 裁定）：
#: ``none`` = 不显示斜体；``italic`` = 真斜体（缺省）。
_ITALIC_MODES = ("none", "italic")
_DEFAULT_ITALIC_MODE = "italic"
_SPLIT_ANCHOR_POLICIES = ("seam", "bottom")
_DEFAULT_SPLIT_ANCHOR_POLICY = "seam"
_STATUS_DISPLAY_MODES = (0, 1, 2)
_DEFAULT_STATUS_DISPLAY = 1


class ThemeCustomSettings(BaseModel):
    """自定义主题可调项（16 色 + 默认前景 + 默认背景；不含光标）。"""

    colors: Dict[str, str] = Field(
        default_factory=lambda: dict(DEFAULT_TERMINAL_COLORS),
        description="16 色映射（基本色 8 + 亮色 8），键名同 xterm",
    )
    foreground: str = Field("#d4d4d4", description="默认前景色（未着色的普通文本）")
    background: str = Field("#1e1e1e", description="默认背景色")

    @field_validator("colors", mode="before")
    @classmethod
    def _normalize_colors(cls, value: Any) -> Dict[str, str]:
        merged = dict(DEFAULT_TERMINAL_COLORS)
        if not isinstance(value, dict):
            return merged
        for key in TERMINAL_COLOR_KEYS:
            raw = value.get(key)
            if isinstance(raw, str) and _HEX_COLOR_RE.match(raw.strip()):
                merged[key] = raw.strip().lower()
            elif key in value:
                logger.warning("theme_custom.colors.%s invalid color %r, fallback to default", key, raw)
        return merged

    @field_validator("foreground", "background", mode="before")
    @classmethod
    def _normalize_color(cls, value: Any, info: Any) -> str:
        default = "#d4d4d4" if info.field_name == "foreground" else "#1e1e1e"
        if isinstance(value, str) and _HEX_COLOR_RE.match(value.strip()):
            return value.strip().lower()
        if value not in (None, ""):
            logger.warning("theme_custom.%s invalid color %r, fallback to default", info.field_name, value)
        return default


class TerminalPaddingSettings(BaseModel):
    """终端绘制区四边内边距（像素）。"""

    left: int = Field(4, ge=0, le=64, description="终端绘制区左边距（px，默认 4）")
    right: int = Field(4, ge=0, le=64, description="终端绘制区右边距（px，默认 4）")
    top: int = Field(0, ge=0, le=64, description="终端绘制区上边距（px，默认 0）")
    bottom: int = Field(0, ge=0, le=64, description="终端绘制区下边距（px，默认 0）")


class TerminalSettings(BaseModel):
    """终端本身的配置：主题 / 渲染形态 / 网格 / 滚动 / 输出样式 / 显示开关。"""

    # ── 主题与渲染形态 ──
    theme: str = Field("default", description="终端主题名（预设名或 custom）")
    theme_custom: ThemeCustomSettings = Field(
        default_factory=ThemeCustomSettings,
        description="自定义主题配置（theme=custom 时生效）",
    )
    #: 闪烁的**视觉形态**（M5 S5.1；默认前端自研渲染层的真闪烁形态）。
    blink_mode: Literal["inverse", "hidden", "background"] = Field(
        _DEFAULT_BLINK_MODE,
        description=(
            "闪烁（SGR 5/6）的视觉形态："
            "inverse=前景/背景互换（默认）· hidden=文字消失/出现 · background=只闪底色"
        ),
    )
    #: 粗体（SGR 1）的显示形态：不显示 / 粗体显示 / 高亮显示 / 高亮粗体显示。
    bold_mode: Literal["none", "bold", "bright", "bright_bold"] = Field(
        _DEFAULT_BOLD_MODE,
        description=(
            "粗体（SGR 1）的显示形态：none=不显示 · bold=粗体显示 · "
            "bright=高亮显示 · bright_bold=高亮粗体显示（默认）"
        ),
    )
    #: 斜体（SGR 3）的显示形态：不显示 / 斜体显示。
    italic_mode: Literal["none", "italic"] = Field(
        _DEFAULT_ITALIC_MODE,
        description="斜体（SGR 3）的显示形态：none=不显示 · italic=斜体显示（默认）",
    )
    #: 终端输出行 ANSI 样式（信息 / 警告 / 错误 / 命令回显 / 复位）。
    info_style: str = Field("\x1b[48;5;22m\x1b[38;5;252m", description="信息行 ANSI 样式")
    warn_style: str = Field("\x1b[48;5;220m\x1b[38;5;238m", description="警告行 ANSI 样式")
    err_style: str = Field("\x1b[48;5;160m\x1b[38;5;252m", description="错误行 ANSI 样式")
    cmd_style: str = Field("\x1b[48;5;22m\x1b[38;5;252m", description="命令回显 ANSI 样式")
    clr_style: str = Field("\x1b[0m", description="ANSI 复位序列")
    #: 终端内是否画光标（默认 **false**：终端是只读显示面）。
    show_cursor: bool = Field(False, description="终端内是否画光标（默认不画；终端是只读显示面）")
    #: 终端绘制区四边内边距（px）：左右默认各 4、上下默认 0。
    padding: TerminalPaddingSettings = Field(
        default_factory=TerminalPaddingSettings,
        description="终端绘制区四边内边距（px；左右默认各 4，上下默认 0）",
    )

    # ── 网格 / 滚动 ──
    buffer_lines: int = Field(5000, description="终端回滚缓冲行数")
    naws_width: int = Field(150, description="NAWS 协商的终端宽度（列）")
    naws_height: int = Field(40, description="NAWS 协商的终端高度（行）")
    tabstop: int = Field(8, description="制表位宽度")
    newline: str = Field("\n", description="终端输出换行符")
    #: 终端滚动模式：continuous = 单视口连续滚动；split = 上下分屏滚动。
    scroll_mode: Literal["continuous", "split"] = Field(
        "continuous", description="终端滚动模式（continuous = 连续滚动，split = 分屏滚动）"
    )
    #: 上下分屏比例 = 上半屏（历史窗）占终端区域的比例（0.2–0.8，步进 0.05）。
    split_ratio: float = Field(
        0.5,
        ge=0.2,
        le=0.8,
        description="终端上下分屏时上半屏（历史窗）占终端区域的比例（0.2–0.8，前端步进 0.05）",
    )
    split_anchor_policy: Literal["seam", "bottom"] = Field(
        _DEFAULT_SPLIT_ANCHOR_POLICY,
        description=(
            "分屏锚点策略：seam=上下接缝（默认，回接缝合并）· "
            "bottom=首次分屏在底部，可下翻到底，再下翻取消分屏"
        ),
    )

    # ── 终端显示内容开关 ──
    echo_input: bool = Field(False, description="是否回显本地输入到终端")
    gmcp_info: bool = Field(True, description="是否显示后端推送的 GMCP 数据")
    msdp_info: bool = Field(True, description="是否显示后端推送的 MSDP 数据")
    mssp_info: bool = Field(True, description="是否显示后端推送的 MSSP 数据")
    show_trigger_marks: bool = Field(False, description="是否显示终端行的「触发标记」")
    watcher_debug: bool = Field(True, description="是否把条件命中（watcher_fired）渲染成终端调试行")

    @field_validator("theme", mode="before")
    @classmethod
    def _normalize_theme(cls, value: Any) -> str:
        if isinstance(value, str) and value.strip():
            return value.strip()
        return "default"

    @field_validator("blink_mode", mode="before")
    @classmethod
    def _normalize_blink_mode(cls, value: Any) -> str:
        """非法形态**回落到缺省**，不抛校验错误。"""
        if isinstance(value, str) and value.strip() in _BLINK_MODES:
            return value.strip()
        return _DEFAULT_BLINK_MODE

    @field_validator("bold_mode", mode="before")
    @classmethod
    def _normalize_bold_mode(cls, value: Any) -> str:
        """粗体形态：未知值回落缺省（高亮粗体），不抛校验错误。"""
        if isinstance(value, str) and value.strip() in _BOLD_MODES:
            return value.strip()
        return _DEFAULT_BOLD_MODE

    @field_validator("italic_mode", mode="before")
    @classmethod
    def _normalize_italic_mode(cls, value: Any) -> str:
        """斜体形态：未知值回落缺省（斜体），不抛校验错误。"""
        if isinstance(value, str) and value.strip() in _ITALIC_MODES:
            return value.strip()
        return _DEFAULT_ITALIC_MODE

    @field_validator("split_anchor_policy", mode="before")
    @classmethod
    def _normalize_split_anchor_policy(cls, value: Any) -> str:
        """非法策略回落缺省 seam（与 blink/bold 形态的容错口径一致）。"""
        if isinstance(value, str) and value.strip() in _SPLIT_ANCHOR_POLICIES:
            return value.strip()
        return _DEFAULT_SPLIT_ANCHOR_POLICY


class PanelSettings(BaseModel):
    id: str = Field(..., description="面板标识（前端内部使用）")
    title: str = Field(..., description="面板显示标题")

class PadSettings(BaseModel):
    """方向 Pad 的前端显示配置。"""
    enabled: bool = Field(False, description="是否显示方向 Pad")
    max_size: int = Field(160, description="最大外圆直径（px）")
    right_gap: int = Field(12, description="距终端右边界距离（px）")
    bottom_gap: int = Field(8, description="距状态栏上边界距离（px）")


class KeyBindingSettings(BaseModel):
    """一条静态按键绑定。"""
    keys: str = Field(..., description="按键组合，如 F1 / Shift+F3 / Ctrl+F5 / Alt+Numpad8 / Mod+F12")
    command: str = Field(..., description="命中后经 mud.session.command.send 上行的命令文本")
    enabled: bool = Field(True, description="是否启用该绑定")
    repeat: bool = Field(False, description="长按是否连发（默认只响应首次按下）")
    note: str = Field("", description="备注（可选，配置页展示用）")


class PadNumpadSettings(BaseModel):
    """小键盘 → 方向 Pad 的动态映射开关。

    ``enabled`` 是**小键盘键位空间的仲裁者**：
    - ``True``  → 小键盘数字区（``Numpad0``–``Numpad9`` × 修饰键）归方向盘映射；
                  同键的静态绑定被禁用并提示（「小键盘已用于方向盘映射」）。
    - ``False`` → 方向盘映射整体不生效；小键盘键位释放，可绑其它用途。
    """
    enabled: bool = Field(False, description="是否启用小键盘→方向 Pad 映射（开启后小键盘数字区归方向盘）")
    hub: bool = Field(True, description="Numpad5 / Numpad0 是否映射轮毂（u / d）")


class KeysSettings(BaseModel):
    """前端按键绑定配置。"""
    bindings: list[KeyBindingSettings] = Field(default_factory=list, description="静态按键绑定表")
    pad_numpad: PadNumpadSettings = Field(default_factory=PadNumpadSettings, description="小键盘→方向 Pad 动态映射")


class CompletionSettings(BaseModel):
    """命令补全的默认行为策略。

    预测函数（``Session.setCompletionPredictor``）可以通过 ``CompletionResult``
    覆盖这里的取值；预测函数未指定（字段为 None）或未注册时，用这里的默认值。
    """
    auto_show: bool = Field(True, description="前端是否自动弹出候选面板")
    digit_select: bool = Field(True, description="数字键 1-9 是否被候选占用（关闭 = 数字正常进输入框）")
    include_history: bool = Field(True, description="补全时是否并入历史前缀匹配")


class FrontendSettings(BaseModel):
    """前端配置，包含前端界面相关的设置（终端本身的配置在 TerminalSettings）。"""
    right_panels: list[PanelSettings] = Field(default_factory=list, description="右侧面板配置列表（整体增删改）")
    pad: PadSettings = Field(default_factory=PadSettings, description="方向 Pad 显示配置")
    completion: CompletionSettings = Field(default_factory=CompletionSettings, description="补全策略默认值")
    keys: KeysSettings = Field(default_factory=KeysSettings, description="键盘按键绑定配置")


class ClientSettings(BaseModel):
    """客户端行为配置：连接协商 / 命令输入 / 变量 / 持久化 / 历史 / 状态窗口。"""

    encoding: str = Field("utf8", description="协议协商的客户端编码能力（CHARSET）")
    verbatim: bool = Field(False, description="命令行输入是否原样透传到服务器（不解析命令 / 变量 / 转义）")
    cmd_prefix: str = Field("", description="命令前缀（为空表示无前缀）")
    noparser: str = Field("/", description="不解析的前缀（用于原样显示服务器文本）")
    seperator: str = Field(";", description="命令分隔符")
    appcmdflag: str = Field("#", description="应用命令前缀（前端拦截并交给后端执行）")
    var_eval: str = Field("@", description="变量求值前缀")
    interval: int = Field(10, description="数据推送间隔（毫秒）")
    auto_connect: bool = Field(True, description="启动后是否自动连接上次会话")
    auto_reconnect: bool = Field(False, description="断线后是否自动重连")
    reconnect_wait: int = Field(15, description="自动重连等待时长（秒）")
    var_autosave: bool = Field(True, description="变量是否自动保存")
    var_autoload: bool = Field(True, description="启动时是否自动加载变量")
    # 条件命中是否写进 Trace（占 seq、进 ring buffer、可被补发重放）。
    # 默认开：命中事件与 MUD 文本共享容量，且变量值原样记录。
    trace_watchers: bool = Field(True, description="条件命中是否写进 Trace（默认开；占用 seq、进环形缓冲、可补发重放）")
    history_records: int = Field(500, description="命令历史保留条数（环形缓冲容量）：实际容量 = max(9, 本值)")
    history_popup_records: int = Field(20, description="历史弹窗一次显示的条数")
    refresh_interval: int = Field(100, description="状态窗口刷新推送周期（毫秒），0 = 关闭刷新推送")
    # 终端下方状态窗口的显示位置：0=不显示，1=下方（默认），2=右侧。
    status_display: Literal[0, 1, 2] = Field(
        _DEFAULT_STATUS_DISPLAY,
        description="终端状态窗口显示位置：0=不显示 · 1=下方（默认） · 2=右侧",
    )
    frontend: FrontendSettings = Field(default_factory=FrontendSettings, description="前端界面配置")

    @field_validator("status_display", mode="before")
    @classmethod
    def _normalize_status_display(cls, value: Any) -> int:
        """状态窗口位置：非法值回落缺省（终端下方），不抛校验错误。"""
        if isinstance(value, bool):
            return _DEFAULT_STATUS_DISPLAY
        try:
            n = int(value)
        except (TypeError, ValueError):
            return _DEFAULT_STATUS_DISPLAY
        return n if n in _STATUS_DISPLAY_MODES else _DEFAULT_STATUS_DISPLAY

def _padCharinfo(v: Any) -> Any:
    if isinstance(v, (list, tuple)):
        v_list = list(v)
        if len(v_list) == 2:
            v_list.append(None)
        return tuple(v_list)
    return v

def _extract_first(v: Any) -> Any:
    if isinstance(v, (list, tuple)):
        return v[0]
    return v

CharInfoType = Annotated[
    Tuple[str, str, Optional[Union[str,list[str]]]], 
    BeforeValidator(_padCharinfo)
]

CharInfoResponseType = Annotated[
    str,
    BeforeValidator(_extract_first)
]

#: 元组型配置项的**位置说明**（键 = 配置字段名，值 = 位置下标 → 标题）。
#:
#: 角色信息 ``chars`` 的值是 ``(登录名, 密码, 脚本)`` 三元组——配置页要按位置
#: 拆成三个独立字段展示，不能整体塞进一个输入框。
TUPLE_FIELD_LABELS: Dict[str, Dict[int, str]] = {
    "chars": {0: "登录名", 1: "密码", 2: "自定义加载脚本"},
}

#: 元组型配置项里「**只写不读**」的位置（键 = 配置字段名，值为位置下标）。
#:
#: 密码位与 ``fastapi.jwt_secret`` 同一套约定：页面永不回显明文，
#: 提交空值表示「不修改」而不是「清空」。
TUPLE_SECRET_POSITIONS: Dict[str, Tuple[int, ...]] = {
    "chars": (1,),
}

class MudServerSettings(BaseModel):
    host: str = Field("", description="服务器地址")
    port: int = Field(5555, description="服务器端口")
    autologin: str = Field("", description="自动登录命令模板")
    encoding: str = Field("utf-8", description="服务器编码")
    encoding_errors: str = Field("ignore", description="编码转换失效时的处理方式")
    newline: str = Field("\n", description="服务器端换行符特性")
    SGA: bool = Field(True, description="是否启用 SGA（抑制 Go Ahead）")
    ECHO: bool = Field(False, description="是否启用服务器回显")
    GMCP: bool = Field(True, description="是否启用 GMCP 协议")
    MSDP: bool = Field(True, description="是否启用 MSDP 协议")
    MSSP: bool = Field(True, description="是否启用 MSSP 协议")
    MCCP2: bool = Field(False, description="是否启用 MCCP2 压缩（服务端数据压缩）")
    MCCP3: bool = Field(False, description="是否启用 MCCP3 压缩（客户端数据压缩，支持的服务器较少）")
    MSP: bool = Field(False, description="是否启用 MSP 音频协议（暂未实现）")
    MXP: bool = Field(False, description="是否启用 MXP 扩展协议（暂未实现）")
    default_script: Optional[Union[str, List[str]]] = Field(None, description="默认加载脚本（单个路径或路径列表）")
    chars: Dict[str, CharInfoType] = Field(default_factory=dict, description="角色信息字典，值为 (登录名, 密码, 自定义加载脚本)")

class MudServerSettingsResponse(BaseModel):
    host: str                           # 服务器地址
    port: int                           # 服务器端口 
    encoding: str                       # 服务器编码
    chars: Dict[str, CharInfoResponseType]        # 精简的角色信息

class NetworkSettings(BaseModel):
    multiport: bool = Field(default=False, description="是否支持多出口选择")
    ipv6: bool = Field(False, description="自动探测出口地址时是否并入 IPv6")
    local_addr: Literal["auto", "preset"] = Field("auto", description="出口地址来源：auto = 自动探测，preset = 用预设列表")
    ip_list: List[str] = Field(default_factory=list, description="预设出口地址列表（local_addr=preset 时生效）")
    proxy: bool = Field(False, description="是否显示代理服务器分组")
    proxies: Dict[str, str] = Field(default_factory=dict, description="代理预设（键 = 显示名，值 = 代理地址）")


class ProxyInfo(BaseModel):
    """代理条目（世界菜单 → 角色 → 网络项 的数据源）。

    name = ``network.proxies`` 的**键**（菜单显示名）；url = 同一字典的**值**（实际代理地址）。
    """

    name: str = Field(..., description="代理显示名（network.proxies 的键）")
    url: str = Field(..., description="代理地址（network.proxies 的值）")


class NetworkListsResponse(BaseModel):
    """世界菜单的网络列表：本地地址 + 代理服务器。

    ``multiport`` 是**出口选择总开关**（``Settings.network.multiport``）：
    关时前端不展开「本地地址 / 代理服务器」三级项（菜单观感），但列表本身
    照常下发——「创建新会话…」弹窗与后端 API 仍允许按需选择出口。
    """

    ip_list: List[str] = Field(default_factory=list, description="本地出口地址列表")
    proxy_list: List[ProxyInfo] = Field(default_factory=list, description="代理服务器列表")
    multiport: bool = Field(False, description="是否支持多出口选择（关 = 菜单不展开出口项）")


class PresetServerSettings(BaseModel):
    """预设服务器（「创建新会话…」弹窗的下拉项）。

    显示名不在这里 —— 它是 ``Settings.preset_servers`` 的**键**（MudServerName）。
    """

    host: str = Field("", description="服务器域名或 IP")
    port: int = Field(5555, description="服务器端口")
    encoding: str = Field("utf-8", description="服务器编码")
    encoding_errors: str = Field("ignore", description="编码转换失效时错误处理")


class PersistenceSettings(BaseModel):
    """会话数据（TraceHistory + 变量）SQLite 持久化配置（L1：下次会话创建生效）。"""
    enabled: bool = Field(True, description="持久化总开关（关 = 不建库、不写库）")
    dir: str = Field("save", description="会话库根目录；相对路径相对 fastapi.files_root_dir，也可写绝对路径")
    trace_enabled: bool = Field(False, description="是否把 TraceHistory 内容落库")
    store_display: bool = Field(False, description="是否保留 ServerText.display（默认裁掉，由 raw 重算；trigger 改写 / beautify 结果不留存）")
    exclude_kinds: List[str] = Field(default_factory=lambda: ["telnet_command"], description="不落库的 Trace 载荷 kind 列表")
    redact_secrets: bool = Field(True, description="ClientInput 文本里出现登录密码时替换为 ***")
    variables_enabled: bool = Field(True, description="是否把会话变量快照落库（SQLite）")
    variables_changelog: bool = Field(False, description="是否记录变量变更日志（var_changes 表）")
    variables_exclude: List[str] = Field(default_factory=list, description="不落库的变量名通配黑名单（如 *password*）")
    queue_size: int = Field(10000, description="写入队列容量（满则丢弃新事件并计数，不阻塞）")
    flush_interval: float = Field(1.0, description="后台批量刷盘间隔（秒）")
    batch_size: int = Field(500, description="单批写入条数上限")
    max_rows: int = Field(200000, description="traces 表行数上限（0 = 不限制），超出删最旧")
    retention_days: int = Field(30, description="traces / var_changes 保留天数（0 = 不清理）")
    max_bytes: int = Field(268435456, description="会话库文件字节上限（0 = 不限制），超出删最旧并 VACUUM")
    prune_interval: int = Field(60, description="清理检查间隔（秒）")


class BroadcastSettings(BaseModel):
    """APP_MESSAGE 广播缓存与 app.db 历史配置（缓存参数改动需重启）。"""

    cache_ttl_seconds: int = Field(
        900,
        ge=0,
        description="广播时间缓存 TTL（秒）；首次发送后保留，0 = 关闭时间缓存",
    )
    pending_max_messages: int = Field(
        0,
        ge=0,
        description="未发送区最大条数（0 = 不限制）",
    )
    recent_max_messages: int = Field(
        0,
        ge=0,
        description="时间缓存最大条数（0 = 不限制）",
    )
    history_retention_days: int = Field(
        30,
        ge=0,
        description="app.db 广播历史保留天数（0 = 不自动清理）",
    )


class UpdateSettings(BaseModel):
    """版本更新检查（只探查 PyPI，不执行自动更新）。"""
    enabled: bool = Field(True, description="是否允许从前端检查 PyPI 更新")
    pypi_url: str = Field(
        "https://pypi.org/pypi/pymud/json",
        description="PyPI JSON API 地址（可配置镜像）",
    )
    timeout: float = Field(5.0, description="请求超时时间（秒）")
    include_prerelease: bool = Field(
        False, description="稳定版是否也将预发布版本视为可用更新（预发布/dev 当前版本始终纳入）"
    )


class McpSettings(BaseModel):
    """标准 MCP 接口配置（Streamable HTTP，仅 `/mcp`；改动需重启）。"""

    enabled: bool = Field(False, description="是否挂载 MCP 端点（默认关闭）")
    path: str = Field("/mcp", description="MCP Streamable HTTP 挂载路径")
    read_only: bool = Field(True, description="只读模式：拦截全部写类 / 管理类工具")
    allow_write_tools: list[str] = Field(
        default_factory=list,
        description="非只读模式下允许的非只读工具白名单；[\"*\"] = 全部允许",
    )
    denied_patterns: list[str] = Field(
        default_factory=list,
        description="命令黑名单正则（匹配 send_command / send_and_wait 的文本）",
    )
    auth: list[Literal["jwt", "service_token"]] = Field(
        default_factory=lambda: ["jwt", "service_token"],
        description="允许的鉴权通道（JWT Bearer / X-Service-Token）",
    )
    max_output_chars: int = Field(
        20000, ge=1, description="单次读取 / 返回输出的字符上限"
    )
    audit_log: bool = Field(True, description="是否记录 MCP 工具调用审计日志")
    wait_timeout_seconds: float = Field(
        10.0, gt=0, description="send_and_wait 默认超时（秒）"
    )
    wait_quiet_ms: int = Field(
        200, ge=0, description="send_and_wait 默认静默判定（毫秒）"
    )

    @field_validator("path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        if not value.startswith("/"):
            raise ValueError("MCP 挂载路径必须以 / 开头")
        return value

    @field_validator("denied_patterns")
    @classmethod
    def _validate_denied_patterns(cls, value: list[str]) -> list[str]:
        for pattern in value:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"非法正则表达式: {pattern}") from exc
        return value


class MemorySettings(BaseModel):
    """内存监控（tracemalloc，调试用；改动在重启后生效）。"""

    enabled: bool = Field(
        False,
        description="是否在启动时开启内存监控（tracemalloc；开启会增加性能开销）",
    )
    frames: int = Field(
        10,
        ge=1,
        description="tracemalloc 追踪栈帧深度（默认 10；越大越能定位调用链，性能开销也越高）",
    )


class Settings(BaseModel):
    """
    pymud 业务配置，包含与FastAPI服务器相关配置（FastAPISettings）、PyMUD自身配置、对MUD服务器和客户端的默认配置等。
    使用自定义时，MUD服务器配置应该随服务器地址走，客户端配置应随会话走
    """
    language: str = Field("zh-CN", description="界面语言")
    fastapi: FastAPISettings = Field(default_factory=FastAPISettings, description="服务器 / 框架配置（改后需重启）")
    appinfo: PYMUD_APP_INFO = Field(default_factory=PYMUD_APP_INFO, description="应用信息（只读）")
    terminal: TerminalSettings = Field(default_factory=TerminalSettings, description="终端配置（主题 / 渲染 / 网格 / 滚动 / 输出样式 / 显示开关）")
    sessions: Dict[str, MudServerSettings] = Field(default_factory=dict, description="已配置的 MUD 服务器（键 = 会话名）")
    preset_servers: Dict[str, PresetServerSettings] = Field(default_factory=dict, description="预设服务器（键 = 显示名）")
    auto_chars: list[str] = Field(default_factory=list, description="自动登录的角色名列表")
    client: ClientSettings = Field(default_factory=ClientSettings, description="客户端行为配置")
    network: NetworkSettings = Field(default_factory=NetworkSettings, description="网络 / 出口配置")
    default: MudServerSettings = Field(default_factory=MudServerSettings, description="MUD 服务器默认参数（新建会话的初始值）")
    persistence: PersistenceSettings = Field(default_factory=PersistenceSettings, description="会话数据持久化（SQLite）")
    broadcast: BroadcastSettings = Field(default_factory=BroadcastSettings, description="APP_MESSAGE 广播缓存与历史（app.db）")
    mcp: McpSettings = Field(default_factory=McpSettings, description="标准 MCP 接口（Streamable HTTP）")
    update: UpdateSettings = Field(default_factory=UpdateSettings, description="版本更新检查（仅探查 PyPI，不自动更新）")
    memory: MemorySettings = Field(default_factory=MemorySettings, description="内存监控（tracemalloc，调试用；改动后需重启）")

    @field_validator("language", mode="before")
    @classmethod
    def _lock_language(cls, _value: Any) -> str:
        """界面语言固定 zh-CN：配置页已隐藏该字段，i18n 支持留待下一正式版本。"""
        return "zh-CN"

    @classmethod
    def _read_file_to_dict(cls, file_path: Union[str, Path]) -> dict[str, Any]:
        if isinstance(file_path, str):
            file_path = Path(file_path)
        if not file_path.exists():
            return {}
        suffix = file_path.suffix.lower()
        with file_path.open("r", encoding="utf-8") as f:
            if suffix in (".yaml", ".yml"):
                return yaml.safe_load(f) or {}
            elif suffix in (".json", ".cfg"):
                return json.load(f) or {}
            else:
                raise ValueError(t(f"config.unsupported.filee",  type = suffix))
        
    @classmethod
    def load_from_file(cls, default_path: Union[str, Path], user_path: Optional[Union[str, Path]] = None) -> Settings:
        """
        从指定的默认配置文件和用户配置文件加载配置，用户配置文件会覆盖默认配置文件中的相同字段。
        如果用户配置文件不存在，则只加载默认配置文件。
        """
        settings, _source = cls.load_from_file_with_source(default_path, user_path)
        return settings

    @classmethod
    def load_from_file_with_source(
        cls,
        default_path: Union[str, Path],
        user_path: Optional[Union[str, Path]] = None,
    ) -> tuple[Settings, "SettingsSource"]:
        """加载配置并返回**来源快照**。

        返回 ``(生效配置, 来源快照)``。来源快照保存基线 / 用户两层的**原始 dict**，
        用来回答「这个键的值来自哪一层」——判定基于「键是否存在」而不是值比较，
        用户显式写了与默认值相同的值时仍算「用户配置」。

        合并语义是**递归深合并**（dict 递归，list / 标量整体替换），
        与配置页写盘侧「只写叶子键」对称：写一个叶子不会冲掉同级的其它键。
        """
        # 1. 加载基线（config/default.yaml）
        baseline = cls._read_file_to_dict(default_path)

        # 2. 加载用户配置（启动目录的 pymud.yaml 等）并深合并
        user = cls._read_file_to_dict(user_path) if user_path else {}
        config_dict = deep_merge(baseline, user)

        # 3. 实例化 Pydantic 模型
        try:
            settings = cls(**config_dict)
        except Exception as e:
            logging.getLogger("pymud.settings").exception(t("config.invalid", error=str(e)))
            settings = cls()
            # 回退到全默认后，基线 / 用户两层的内容**一个都没生效**，
            # 来源快照必须一并清空，否则页面会标出并不存在的「用户配置」。
            baseline, user = {}, {}

        return settings, SettingsSource(
            baseline_path=Path(default_path),
            user_path=Path(user_path) if user_path else None,
            baseline=baseline,
            user=user,
        )

