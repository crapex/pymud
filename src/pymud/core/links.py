"""显示文本中的链接段解析（D5/D10/D14）。

只做链接相关 MXP 子集：<send href> / <url href> / <a href> 解析为链接段，
其它 MXP 标签原样透传为普通文本。URL 自动识别 http(s):// 非空白串。
后端产出 segments 是权威；display 由 segments 拼回。
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# 仅允许 http/https（D10，前端再兜一层）
_ALLOWED_SCHEMES = {"http", "https"}

# MXP 链接子集：send/url/a，大小写不敏感，href 单/双引号均可。
# 只吃最小形态（href + 文本内容），其余 MXP 标签不匹配，原样留在文本里。
_MXP_LINK_RE = re.compile(
    r"""<(?P<tag>send|url|a)\b[^>]*?\bhref\s*=\s*(?P<q>["'])(?P<href>.*?)(?P=q)[^>]*>(?P<text>.*?)</(?P=tag)>""",
    re.IGNORECASE | re.DOTALL,
)

# URL 自动识别：从 http(s):// 起的连续非空白字符，尾部剥常见标点（D10/D14）
_URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_TRAILING_PUNCT = ".,;:!?)]}'\""


class Link(BaseModel):
    """统一链接对象（command / url 两族，kind 为开放枚举）。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["command", "url"]
    command: str | None = None
    url: str | None = None


class Segment(BaseModel):
    """一段显示文本，可选挂一个链接。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str
    link: Link | None = None


def _is_http_url(value: str) -> bool:
    lower = value.lower()
    return lower.startswith("http://") or lower.startswith("https://")


def _clean_url(raw: str) -> str:
    """剥掉 URL 尾部的常见标点。"""
    url = raw
    while url and url[-1] in _TRAILING_PUNCT:
        url = url[:-1]
    return url


def _make_link_from_href(href: str) -> Link | None:
    """按 href 生成链接对象；非法 scheme 返回 None（忽略该链接）。"""
    if _is_http_url(href):
        scheme = href.split(":", 1)[0].lower()
        if scheme not in _ALLOWED_SCHEMES:
            return None
        return Link(kind="url", url=href)

    # 非 http(s)：若像带 scheme 的 URI（如 javascript:/data:/file:），拒绝。
    # 允许无 scheme 的 MUD 命令（如 "look"、"claim reward"）。
    if ":" in href:
        scheme = href.split(":", 1)[0].lower()
        if scheme.isalpha() and scheme not in _ALLOWED_SCHEMES:
            return None

    # 命令内容就是 href 原文；空命令没意义，忽略。
    if not href:
        return None
    return Link(kind="command", command=href)


def _safe_segments(segments: list[Segment]) -> list[Segment]:
    """合并相邻同属性段；丢弃空文本段。"""
    merged: list[Segment] = []
    for seg in segments:
        if not seg.text:
            continue
        if merged and merged[-1].link == seg.link:
            merged[-1] = Segment(text=merged[-1].text + seg.text, link=seg.link)
        else:
            merged.append(seg)
    return merged


def _link_text_is_safe(text: str) -> bool:
    """链接段内不得出现 ESC[0m（会清掉前端下划线属性）。"""
    return "\x1b[0m" not in text


def _split_plain_urls(text: str) -> list[Segment]:
    """在普通文本里识别 http(s) URL，产出 segment 列表。"""
    if not text:
        return []
    out: list[Segment] = []
    pos = 0
    for m in _URL_RE.finditer(text):
        raw_url = m.group(0)
        url = _clean_url(raw_url)
        # 只剥尾部标点，保持原始匹配的起点；剥掉的标点作为普通文本
        if not url:
            continue
        start = m.start()
        end = start + len(url)
        if start > pos:
            out.append(Segment(text=text[pos:start]))
        scheme = url.split(":", 1)[0].lower()
        if scheme in _ALLOWED_SCHEMES:
            out.append(Segment(text=url, link=Link(kind="url", url=url)))
        else:
            out.append(Segment(text=url))
        pos = end
    if pos < len(text):
        out.append(Segment(text=text[pos:]))
    return out or [Segment(text=text)]


def parse_link_segments(text: str) -> list[Segment] | None:
    """把显示文本解析成 segments。

    返回 None 表示「无链接」——调用方可省略 segments 字段（兼容/省体积）。
    返回 list 表示存在至少一个链接段，此时 list 为权威来源。
    """
    if not text:
        return None

    segments: list[Segment] = []
    pos = 0
    found_link = False
    for m in _MXP_LINK_RE.finditer(text):
        if m.start() > pos:
            plain = text[pos:m.start()]
            plain_segs = _split_plain_urls(plain)
            segments.extend(plain_segs)
            if any(s.link is not None for s in plain_segs):
                found_link = True
        href = m.group("href")
        inner = m.group("text")
        link = _make_link_from_href(href)
        # 链接段内含 reset 则降级为普通文本（前端也兜底，这里先守住）
        if link is not None and _link_text_is_safe(inner):
            segments.append(Segment(text=inner, link=link))
            found_link = True
        else:
            # 未识别/不安全的 MXP 链接：把原始匹配整体当普通文本透传
            # （保留 MXP 标签原貌比静默吞掉更安全；但链接语义不成立）
            # 这里选择保留 inner 文本作为普通文本，避免把标签噪音暴露给终端。
            # 若 href 非法则不产出链接；若 inner 含 reset 也不产出链接。
            segments.extend(_split_plain_urls(inner))
        pos = m.end()

    if pos < len(text):
        tail = text[pos:]
        tail_segs = _split_plain_urls(tail)
        segments.extend(tail_segs)
        if any(s.link is not None for s in tail_segs):
            found_link = True

    if not found_link:
        return None
    return _safe_segments(segments)


def segments_to_display(segments: list[Segment]) -> str:
    """由 segments 拼回 display。"""
    return "".join(s.text for s in segments)
