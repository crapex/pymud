


import importlib.metadata
from typing import Any, Dict, Union, Tuple, Optional, Annotated, List
import yaml
import json
from pathlib import Path

from pydantic import BaseModel, RootModel, Field, BeforeValidator, computed_field

from pymud.models.settings import MudServerSettings, ClientSettings

class SessionCreateModelBase(BaseModel):
    address_index: int = Field(-1, description="选择的地址序号")
    local_addr: Optional[str] = Field(None, description="指定的本地地址（多地址时选择出口）")
    proxy: Optional[str] = Field(None, description="指定的代理地址")


class SessionCreateByConfigModel(SessionCreateModelBase):
    group: str = Field(..., description = "预设的组名")
    name: str = Field(..., description = "预设的键名")

class SessionCreateByInputModel(SessionCreateModelBase):
    name: str = Field(..., description = "会话的名称")
    host: str = Field(..., description="服务器域名或者IP")
    port: int = Field(..., description="服务器端口")
    encoding: str = Field("utf8", description="服务器编码")
    encoding_error: str = Field("ignore", description="服务器编码错误处置")

SessionCreatePayload = RootModel[Union[SessionCreateByInputModel, SessionCreateByConfigModel]]

class SessionContext(BaseModel):
    name: str = ""
    username: str = ""
    password: str = ""
    scripts: list[str] = Field(default_factory=list)
    server: MudServerSettings = Field(default_factory=MudServerSettings)
    client: ClientSettings = Field(default_factory=ClientSettings)
    address: SessionCreateModelBase = Field(default_factory=SessionCreateModelBase)

    @computed_field
    @property
    def use_proxy(self) -> bool:
        return self.proxy != ""


class SessionParamsResponse(BaseModel):
    name: str
    host: str
    port: int
    encoding: str
    encoding_errors: str
    scripts: list[str]
    client: ClientSettings
    address: SessionCreateModelBase


SessionCreatePayload.model_rebuild()

class SessionState(BaseModel):
    name: str = Field(..., description="会话的名称")
    connected: bool = Field(..., description="会话是否已连接")

SessionStateList = RootModel[List[SessionState]]
