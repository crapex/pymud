
from __future__ import annotations

import importlib.metadata
import re
from typing import Literal, Final
from pydantic import BaseModel, Field

PLAIN_TEXT_REGX = re.compile(
        "\x1b\\[[0-9;]*[a-zA-Z]", flags=re.IGNORECASE | re.ASCII
    )

PYMUD_APPNAME_TYPE = Literal["PYMUD", "pymud"]
PYMUD_AUTHOR_TYPE = Literal["本牛(newstart@pymud)", "newstart", "newstart@pkuxkx"]
PYMUD_EMAIL_TYPE = Literal["contact@pymud.cn", "crapex@hotmail.com"]
PYMUD_WEBSITE_TYPE = Literal["https://www.pymud.cn/doc/", "https://bbs.pymud.cn/", "https://www.pymud.cn/", "https://pypi.org/project/pymud/"]

PYMUD_APP_NAME: PYMUD_APPNAME_TYPE = "PYMUD"
PYMUD_AUTHOR: PYMUD_AUTHOR_TYPE = "本牛(newstart@pymud)"
PYMUD_EMAIL: PYMUD_EMAIL_TYPE = "contact@pymud.cn"
PYMUD_FORUM_URL : PYMUD_WEBSITE_TYPE = "https://bbs.pymud.cn/"
PYMUD_WEBSITE_URL : PYMUD_WEBSITE_TYPE = "https://www.pymud.cn/"
PYMUD_DOCUMENTATION_URL : PYMUD_WEBSITE_TYPE = "https://www.pymud.cn/doc/"
PYMUD_APP_VERSION: str = importlib.metadata.version("pymud")
PYMUD_APP_DESCTIPION: str = "a MUD client written in Python"
PYMUD_APP_RELEASE_DATE: str = "2027-01-01"
PYMUD_APP_API_VERSION: str = "0.2.1"


class PYMUD_APP_INFO(BaseModel):
    appname: PYMUD_APPNAME_TYPE = Field(default = PYMUD_APP_NAME, frozen = True)
    appdesc: str = Field(default = PYMUD_APP_DESCTIPION, frozen = True)
    version: str = Field(default = PYMUD_APP_VERSION, frozen = True)
    release: str = Field(default = PYMUD_APP_RELEASE_DATE, frozen = True)
    author: PYMUD_AUTHOR_TYPE = Field(default = PYMUD_AUTHOR, frozen = True)
    email: PYMUD_EMAIL_TYPE = Field(default = PYMUD_EMAIL, frozen = True)
    website: PYMUD_WEBSITE_TYPE = Field(default = PYMUD_DOCUMENTATION_URL, frozen = True)
    forum: PYMUD_WEBSITE_TYPE = Field(default = PYMUD_FORUM_URL, frozen = True)
    api_version: str = Field(default = PYMUD_APP_API_VERSION, frozen = True)

__all__ = [
    "PYMUD_APP_INFO",
    "PYMUD_APP_NAME",
    "PYMUD_AUTHOR",
    "PYMUD_EMAIL",
    "PYMUD_WEBSITE_URL",
    "PYMUD_FORUM_URL",
    "PYMUD_DOCUMENTATION_URL",
    "PYMUD_APP_VERSION",
    "PYMUD_APP_DESCTIPION",
    "PYMUD_APP_RELEASE_DATE",
    PYMUD_APP_API_VERSION
]