"""字体列表接口：列出「运行目录」自定义字体，喂给前端视图字体菜单。

内置 PymudMono SC 随包放在后端默认字体目录（`/fonts/default/*` 静态下发），
是前端写死的默认字体，不由本接口返回；本接口只列 `files_root_dir/fonts`
下的用户自选字体。不引入 fontTools（pyproject 之外不许加依赖），所以
name / OS/2 表自己按 sfnt 规范读；woff2 的表数据整体 brotli 压缩、stdlib
解不开，只能回退文件名。
"""
from __future__ import annotations

import logging
import struct
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import Depends

from app_framework.auth.dependencies import get_current_user
from app_framework.core.router_provider import RouterProvider
from app_framework.persistence.models import User
from app_framework.response import ApiResponse, ok

logger = logging.getLogger(__name__)

# 只有这些后缀进列表；NOTICE.md 等说明文件仍可被 /fonts/* 下载，但不当字体给前端
_FONT_SUFFIXES = {".ttf", ".otf", ".woff", ".woff2"}

# OS/2 表读不到 usWeightClass 时按 subfamily 名回退
_SUBFAMILY_WEIGHT = {
    "light": 300,
    "regular": 400,
    "medium": 500,
    "semibold": 600,
    "bold": 700,
}


def _sfnt_tables(data: bytes) -> dict[str, bytes]:
    """读 sfnt 表目录。woff2 / 字体集合返回空 —— 没有 brotli 解不开。"""
    if len(data) < 12 or data[:4] in (b"wOF2", b"ttcf"):
        return {}
    num_tables = struct.unpack_from(">H", data, 4)[0]
    tables: dict[str, bytes] = {}
    for index in range(min(num_tables, 256)):
        offset = 12 + index * 16
        if offset + 16 > len(data):
            break
        tag, _checksum, start, length = struct.unpack_from(">4sIII", data, offset)
        if start + length <= len(data):
            tables[tag.decode("latin-1")] = data[start : start + length]
    return tables


def _name_records(table: bytes) -> dict[int, list[tuple[int, int, int, str]]]:
    """name 表 → {nameID: [(platformID, encodingID, langID, 文本)]}。"""
    if len(table) < 6:
        return {}
    _format, count, string_offset = struct.unpack_from(">HHH", table, 0)
    records: dict[int, list[tuple[int, int, int, str]]] = {}
    for index in range(count):
        pos = 6 + index * 12
        if pos + 12 > len(table):
            break
        platform, encoding, language, name_id, length, offset = struct.unpack_from(
            ">HHHHHH", table, pos
        )
        raw = table[string_offset + offset : string_offset + offset + length]
        if not raw:
            continue
        try:
            # 平台 0/3 是 UCS-2（UTF-16BE），平台 1 是 Mac Roman
            text = raw.decode("utf-16-be") if platform in (0, 3) else raw.decode("mac_roman")
        except UnicodeDecodeError:
            continue
        records.setdefault(name_id, []).append((platform, encoding, language, text))
    return records


def _pick(records: dict[int, list[tuple[int, int, int, str]]], name_id: int) -> str | None:
    """按 平台3/编码1/0x409 → 平台3 → 平台1 → 任意 的优先级挑一条。"""
    candidates = records.get(name_id) or []
    if not candidates:
        return None

    def rank(item: tuple[int, int, int, str]) -> int:
        platform, encoding, language, _text = item
        if platform == 3 and encoding == 1 and language == 0x409:
            return 0
        if platform == 3:
            return 1
        if platform == 1:
            return 2
        return 3

    text = min(candidates, key=rank)[3].strip()
    return text or None


def _weight(os2: bytes | None, subfamily: str) -> int:
    """OS/2.usWeightClass（偏移 4，USHORT），读不到按 subfamily 名映射。"""
    if os2 is not None and len(os2) >= 6:
        value = struct.unpack_from(">H", os2, 4)[0]
        if 1 <= value <= 1000:
            return value
    key = subfamily.replace(" ", "").replace("-", "").casefold()
    return _SUBFAMILY_WEIGHT.get(key, 400)


def _font_meta(path: Path) -> dict[str, Any]:
    """family/subfamily 来自 name 表，weight 来自 OS/2；读不到回退文件名。"""
    family, subfamily = path.stem, "Regular"
    try:
        data = path.read_bytes()
    except OSError:
        data = b""
    tables = _sfnt_tables(data)
    if tables:
        records = _name_records(tables.get("name", b""))
        family = _pick(records, 1) or family
        subfamily = _pick(records, 2) or subfamily
        os2 = tables.get("OS/2")
    else:
        os2 = None
    return {"family": family, "subfamily": subfamily, "weight": _weight(os2, subfamily)}


def collect_fonts(default_dir: Path | None, local_dir: Path | None) -> list[dict[str, Any]]:
    """合并两个字体目录；同 family+subfamily 时 local 覆盖 default（运行目录优先）。

    目录不存在就跳过（不报错、不创建），只存在一个也照常返回另一个。
    """
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for source, directory in (("default", default_dir), ("local", local_dir)):
        if directory is None or not directory.is_dir():
            continue
        try:
            entries = sorted(directory.iterdir())
        except OSError as exc:
            logger.info("字体目录读取失败，跳过：%s（%s）", directory, exc)
            continue
        for path in entries:
            if not path.is_file() or path.suffix.lower() not in _FONT_SUFFIXES:
                continue
            meta = _font_meta(path)
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            # 先 default 后 local：同 key 后写者覆盖，即运行目录优先
            merged[(meta["family"].casefold(), meta["subfamily"].casefold())] = {
                **meta,
                "url": f"/fonts/{source}/{quote(path.name)}",
                "source": source,
                "size": size,
            }
    return sorted(
        merged.values(),
        key=lambda font: (font["family"].casefold(), font["weight"], font["subfamily"].casefold()),
    )


class FontsProvider(RouterProvider):
    """``GET /api/v1/pymud/fonts`` —— 运行目录自定义终端字体清单。

    内置 PymudMono SC 是前端写死的默认字体（菜单第一项），不进入本清单；
    这里只列 ``files_root_dir/fonts`` 下的用户字体，供字体菜单追加显示。
    """

    def __init__(self, local_dir: Path) -> None:
        # 必须先存字段再 super().__init__()：基类末尾会调 register_endpoints()
        self.local_dir = local_dir
        super().__init__(prefix="/api/v1/pymud", tags=["pymud"])

    def register_endpoints(self) -> None:
        @self.router.get("/fonts", response_model=ApiResponse[dict[str, Any]])
        async def list_fonts(user: User = Depends(get_current_user)) -> ApiResponse:
            """运行时目录自定义字体清单（内置 PymudMono 不列，前端默认项写死）。"""
            return ok(data={"fonts": collect_fonts(None, self.local_dir)})
