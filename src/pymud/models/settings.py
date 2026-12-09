
from __future__ import annotations

import logging
import importlib.metadata
from typing import Any, Dict, Union, Tuple, Optional, Annotated, List, Literal
import yaml
import json
from pathlib import Path

from pydantic import BaseModel, Field, BeforeValidator
from app_framework.config.settings import Settings as FrameworkSettings


from pymud.i18n import t
from pymud.core.constants import PYMUD_APP_NAME, PYMUD_APP_INFO
from pymud.paths import userscripts_dir

class FastAPISettings(FrameworkSettings):
    # 身份 / 运行环境

    app_name: str = PYMUD_APP_NAME
    api_version: str = "0.1.0"
    api_description: str = "PyMUD FastAPI ASGI"
    default_locale: str = "zh-CN"

    # 监听地址和端口
    host: str = "0.0.0.0"
    port: int = 8000

    # 认证 / JWT（占位值 ≥32 字节，避免 PyJWT InsecureKeyLengthWarning；生产走 APP_JWT_SECRET）
    jwt_secret: str = "change-me-in-prod-0123456789abcdef"
    # 文件管理：受开关控制，必须开启
    files_enabled: bool = True
    # 文件管理沙箱根目录（所有操作限制在此目录及子目录内）
    # 注意：默认值必须是 str——pydantic 2.13+ 对 str 字段的 PosixPath 默认值会直接 ValidationError
    files_root_dir: str = str(userscripts_dir())
    # 单文件大小上限（字节），默认 20MB
    files_max_file_size_bytes: int = 20 * 1024 * 1024
    # 工作目录总配额（字节），默认 500MB
    files_quota_bytes: int = 500 * 1024 * 1024
    menu_endpoint_enabled: bool = True

class StyleSettings(BaseModel):
    theme: str = "default"
    INFO_STYLE : str = "\x1b[48;5;22m\x1b[38;5;252m"  # "\x1b[38;2;0;128;255m"
    WARN_STYLE : str = "\x1b[48;5;220m\x1b[38;5;238m"
    ERR_STYLE : str = "\x1b[48;5;160m\x1b[38;5;252m"
    CMD_STYLE : str = "\x1b[48;5;22m\x1b[38;5;252m"
    CLR_STYLE : str= "\x1b[0m"
    custom : Dict[str, str] = Field(default_factory=dict)    # 自定义样式


class PanelSettings(BaseModel):
    id: str
    title: str

class PadSettings(BaseModel):
    """方向 Pad 的前端显示配置。"""
    enabled: bool = False      # 是否显示方向 Pad
    max_size: int = 160        # 最大外圆直径（px）
    right_gap: int = 12        # 距 xterm 右边界距离（px）
    bottom_gap: int = 8        # 距 status 窗口上边界距离（px）


class FrontendSettings(BaseModel):
    """前端配置，包含前端界面相关的设置。"""
    theme: str = "default"
    refresh_interval: int = 100  # 状态窗口刷新推送周期（毫秒），0 = 关闭刷新推送
    overview_panel: bool = True  # 是否显示概览面板
    right_panels: list[PanelSettings] = Field(default_factory=list)  # 右侧面板配置列表
    show_trigger_marks: bool = False  # 前端是否显示终端行的「触发标记」
    pad: PadSettings = Field(default_factory=PadSettings)  # 方向 Pad 显示配置

class ClientSettings(BaseModel):
    encoding: str = "utf8"
    encoding_errors: str = "ignore"
    verbatim: bool = False
    lazy_mode: bool = False
    cmd_prefix: str = ""
    cursor: str = "BLINKING_BEAM"
    buffer_lines: int = 5000
    naws_width: int = 150
    naws_height: int = 40
    newline: str = "\n"
    tabstop: int = 8
    noparser: str = "/"
    seperator: str = ";"
    appcmdflag: str = "#"
    var_eval: str = "@"
    interval: int = 10
    auto_connect: bool = True
    auto_reconnect: bool = False
    reconnect_wait: int = 15
    var_autosave: bool = True
    var_autoload: bool = True
    remain_last_input: bool = True
    echo_input: bool = False
    beautify: bool = True
    history_records: int = 500
    history_popup_records: int = 20
    refresh_interval: int = 100  # 状态窗口刷新推送周期（毫秒），0 = 关闭刷新推送
    status_divider: bool = True
    status_display: int = 1
    status_width: int = 30
    status_height: int = 6
    split_ratio: float = 0.5
    frontend: FrontendSettings = Field(default_factory=FrontendSettings)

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

class MudServerSettings(BaseModel):
    host: str = ""                      # 服务器地址
    port: int = 5555                    # 服务器端口  
    autologin: str = ""                 # 自动登录命令模板     
    encoding: str = "utf-8"             # 服务器编码
    encoding_errors: str = "ignore"     # 编码转换失效时错误处理
    newline: str = "\n"                 # 服务器端换行符特性
    SGA: bool = True                    # Supress Go Ahead
    ECHO: bool = False                  # Echo
    GMCP: bool = True                   # Generic Mud Communication Protocol
    MSDP: bool = True                   # Mud Server Data Protocol
    MSSP: bool = True                   # Mud Server Status Protocol
    MCCP2: bool = False                 # Mud Compress Communication Protocol V2
    MCCP3: bool = False                 # Mud Compress Communication Protocol V3
    MSP: bool = False                   # Mud 音频协议
    MXP: bool = False                   # Mud 扩展协议
    default_script: Optional[Union[str,List[str]]] = None       # 默认脚本列表
    chars: Dict[str, CharInfoType] = Field(default_factory=dict)  # 角色信息字典，值为 (登录名，密码, 自定义加载脚本)

class MudServerSettingsResponse(BaseModel):
    host: str                           # 服务器地址
    port: int                           # 服务器端口 
    encoding: str                       # 服务器编码
    chars: Dict[str, CharInfoResponseType]        # 精简的角色信息

class NetworkSettings(BaseModel):
    ipv6: bool = False
    local_addr: Literal["auto", "preset"] = "auto"
    ip_list: List[str] = Field(default_factory=list)
    proxy: bool = False
    proxies: Dict[str, str] = Field(default_factory=dict)


class Settings(BaseModel):
    """
    pymud 业务配置，包含与FastAPI服务器相关配置（FastAPISettings）、PyMUD自身配置、对MUD服务器和客户端的默认配置等。
    使用自定义时，MUD服务器配置应该随服务器地址走，客户端配置应随会话走
    """
    language: str = "zh-CN"
    fastapi: FastAPISettings = Field(default_factory=FastAPISettings)
    appinfo: PYMUD_APP_INFO = Field(default_factory=PYMUD_APP_INFO)
    styles: StyleSettings = Field(default_factory=StyleSettings)
    sessions: Dict[str, MudServerSettings] = Field(default_factory=dict)
    auto_chars: list[str] = Field(default_factory=list)
    client: ClientSettings = Field(default_factory=ClientSettings)
    network: NetworkSettings = Field(default_factory=NetworkSettings)
    default: MudServerSettings = Field(default_factory=MudServerSettings)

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
                raise ValueError(t(f"Config.Unsupported.FileType",  type = suffix))
        
    @classmethod
    def load_from_file(cls, default_path: Union[str, Path], user_path: Optional[Union[str, Path]] = None) -> Settings:
        """
        从指定的默认配置文件和用户配置文件加载配置，用户配置文件会覆盖默认配置文件中的相同字段。
        如果用户配置文件不存在，则只加载默认配置文件。
        """
        # 1. 加载默认配置
        config_dict = cls._read_file_to_dict(default_path)

        # 2. 加载用户配置并进行合并
        if user_path:
            user_dict = cls._read_file_to_dict(user_path)
                
            for key, user_value in user_dict.items():
                # 【核心逻辑修正】
                # 如果这个一级字段在默认配置里是个字典，且用户传的也是字典，说明是“分段配置”，执行深度合并
                if key in config_dict and isinstance(config_dict[key], dict) and isinstance(user_value, dict):
                    for sub_key, sub_value in user_value.items():
                        config_dict[key][sub_key] = sub_value
                else:
                    # 如果默认配置里不是字典（即它是单个字段，如 environment: str）
                    # 或者默认配置中不存在该字段，则直接整个覆盖
                    config_dict[key] = user_value

        config_dict["version"] = importlib.metadata.version("pymud")  # 强制覆盖版本号为当前安装版本
        
        # 3. 实例化 Pydantic 模型
        try:
            settings = cls(**config_dict)
        except Exception as e:
            logging.getLogger("pymud.settings").exception(t("Config.Invalid", error=str(e)))
            settings = cls()

        return settings    

