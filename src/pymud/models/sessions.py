


from typing import Union, Optional, List

from pydantic import BaseModel, RootModel, Field, computed_field, model_validator

from pymud.models.settings import MudServerSettings, ClientSettings, TerminalSettings

class SessionCreateModelBase(BaseModel):
    """会话的地址参数（出口地址 / 代理）。

    保持宽松：已建好的会话可能同时带着 local_addr 与 proxy（历史配置、手工构造的会话），
    这个模型要能原样承载它们 —— 「互斥」只约束**新建会话的入参**，见
    ``_地址与代理互斥Mixin``。
    """

    address_index: int = Field(-1, description="选择的地址序号")
    local_addr: Optional[str] = Field(None, description="指定的本地地址（多地址时选择出口）")
    proxy: Optional[str] = Field(None, description="指定的代理地址")


class _AddressProxyExclusiveMixin(BaseModel):
    """新建会话的入参校验：本地地址与代理不能同时给。

    连接时 proxy 优先（``Session.connect`` 走代理分支就再也不看 local_addr），
    同时给等于让 local_addr 被静默丢弃 —— 入口直接挡住，别等到连不上再猜。
    """

    @model_validator(mode="after")
    def _local_address_proxy_exclusive(self):
        if self.local_addr and self.proxy:
            raise ValueError("local_addr 与 proxy 不能同时指定")
        return self


class SessionCreateByConfigModel(_AddressProxyExclusiveMixin, SessionCreateModelBase):
    group: str = Field(..., description = "预设的组名")
    name: str = Field(..., description = "预设的键名")

class SessionCreateByInputModel(_AddressProxyExclusiveMixin, SessionCreateModelBase):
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
    terminal: TerminalSettings = Field(default_factory=TerminalSettings)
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
    terminal: TerminalSettings
    client: ClientSettings
    address: SessionCreateModelBase


class TriggerTestRequest(BaseModel):
    mode: str = Field(..., description="测试模式：show/test/echo")
    text: str = Field("", description="要测试的文本内容，可包含多行与 ANSI 控制字符")


class RegexTestRequest(BaseModel):
    pattern: str = Field(..., description="Python re 正则表达式")
    text: str = Field("", description="要测试的单行文本（原样匹配，不剥离 ANSI）")
    ignore_case: bool = Field(False, description="忽略大小写，等价 re.I")


class RegexGroup(BaseModel):
    index: int = Field(..., description="捕获组序号，0 表示整个匹配")
    name: Optional[str] = Field(None, description="命名组名（(?P<name>...)）")
    text: Optional[str] = Field(None, description="捕获内容；该组未参与匹配时为 None")
    start: Optional[int] = Field(None, description="在原文中的起始下标")
    end: Optional[int] = Field(None, description="在原文中的结束下标")


class RegexTestResult(BaseModel):
    matched: bool = Field(..., description="是否匹配")
    error: Optional[str] = Field(None, description="正则语法错误信息（re.error 原文）")
    matched_text: Optional[str] = Field(None, description="整个匹配的文本")
    start: Optional[int] = Field(None, description="整个匹配的起始下标")
    end: Optional[int] = Field(None, description="整个匹配的结束下标")
    groups: list[RegexGroup] = Field(default_factory=list, description="捕获组（含组 0）")


SessionCreatePayload.model_rebuild()

class SessionState(BaseModel):
    name: str = Field(..., description="会话的名称")
    connected: bool = Field(..., description="会话是否已连接")
    ignore: bool = Field(False, description="会话是否处于全局忽略触发器状态")

SessionStateList = RootModel[List[SessionState]]
