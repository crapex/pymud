"""版本更新检查响应模型。"""
from __future__ import annotations

from pydantic import BaseModel, Field


class UpdateCheckResponse(BaseModel):
    """``GET /api/v1/pymud/update/check`` 的响应数据。"""

    current_version: str = Field(..., description="当前安装的 pymud 包版本")
    latest_version: str | None = Field(None, description="PyPI 上的最新可用版本")
    has_update: bool = Field(False, description="是否存在比当前更新的版本")
    url: str = Field(..., description="对应版本（或项目）的 PyPI 页面链接")
    project_url: str = Field(..., description="PyPI 项目主页链接")
