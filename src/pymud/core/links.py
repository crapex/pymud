"""显示文本中的链接段解析（D5/D10/D14）。

只做链接相关 MXP 子集：<send href> / <send> / <url href> / <a href> 解析为链接段，
其它 MXP 标签原样透传为普通文本。URL 自动识别 http(s):// 非空白串。
后端产出 segments 是权威；display 由 segments 拼回。

能力表 MXP_SUPPORTED_TAGS 与本模块的解析实现同源 —— 协议层的 <SUPPORT> 应答
据此生成（声明必须与实现一致，见 docs/design/mxp-plan.md §6.1）。
"""
from __future__ import annotations

import re
from typing import Dict, Literal, Tuple

from pydantic import BaseModel, ConfigDict, Field

# 仅允许 http/https（D10，前端再兜一层）
_ALLOWED_SCHEMES = {"http", "https"}

# MXP 链接子集：send/url/a，大小写不敏感。
# 只吃最小形态（标签 + 可选 href + 文本内容），其余 MXP 标签不匹配，原样留在文本里。
# href 单独抽出来，是为了区分三种形态：
#   <send href="cmd">文字</send>  → 命令 = href
#   <send>文字</send>            → 命令 = 文字（MXP 规范：不带 href 时发送的就是链接文本）
#   <a href="url">文字</a>       → 链接 = href；不带 href 的 <a> 不是链接（HTML 语义），按普通文本处理
_MXP_LINK_RE = re.compile(
    r"""<(?P<tag>send|url|a)\b(?P<attrs>[^>]*)>(?P<text>.*?)</(?P=tag)>""",
    re.IGNORECASE | re.DOTALL,
)
_MXP_HREF_RE = re.compile(
    r"""\bhref\s*=\s*(?P<q>["'])(?P<href>.*?)(?P=q)""",
    re.IGNORECASE | re.DOTALL,
)

#: MXP 客户端能力表：标签 → 该标签下客户端支持的参数。
#:
#: 与本模块的解析实现**同源** —— 声明必须与实现一致：声明多了，服务器就会按声明
#: 发来客户端解析不了的标签，终端里表现为裸标签噪音（2026-12-15 修复的既有缺陷）。
#: 协议层的 <SUPPORT> 应答由 build_mxp_supports() 按本表生成。
MXP_SUPPORTED_TAGS: Dict[str, Tuple[str, ...]] = {
    "send": ("href",),
    "url": ("href",),
    "a": ("href",),
}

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


def _split_mxp_args(raw: str) -> list[str]:
    """拆分 <SUPPORT> 的参数：空格分隔，支持双引号包裹的整串参数（如 "send.*"）。"""
    args: list[str] = []
    current: list[str] = []
    quoted = False
    for ch in raw:
        if ch == '"':
            quoted = not quoted
            continue
        if ch.isspace() and not quoted:
            if current:
                args.append("".join(current))
                current = []
            continue
        current.append(ch)
    if current:
        args.append("".join(current))
    return args


def build_mxp_supports(raw_args: str) -> str:
    """
    按 <SUPPORT> 查询生成 <SUPPORTS> 应答内容（不含 <SUPPORTS> 标签本身）。

    - 无参数：列出客户端支持的全部标签（"+send +url +a"）；
    - 标签参数（send）："+send" / "-send"；
    - 参数级（send.href）："+send.href" / "-send.href"；
    - 通配（"send.*"）：列出该标签下客户端支持的参数。

    能力表 MXP_SUPPORTED_TAGS 与本模块的解析实现同源 —— 声明与实现必须一致，
    否则服务器会按声明发来解析不了的标签（终端里表现为裸标签噪音）。
    """
    args = _split_mxp_args(raw_args)
    if not args:
        return "".join(f" +{tag}" for tag in MXP_SUPPORTED_TAGS)

    parts: list[str] = []
    for arg in args:
        tag = arg.lower()
        if tag.endswith(".*"):
            tag = tag[:-2]
            param_table = MXP_SUPPORTED_TAGS.get(tag)
            if param_table:
                parts.extend(f" +{tag}.{p}" for p in param_table)
            else:
                parts.append(f" -{tag}")
            continue
        if "." in tag:
            tag_name, param_name = tag.split(".", 1)
            param_table = MXP_SUPPORTED_TAGS.get(tag_name, ())
            supported = param_name in param_table
            parts.append(f" +{tag_name}.{param_name}" if supported else f" -{tag_name}.{param_name}")
            continue
        parts.append(f" +{tag}" if tag in MXP_SUPPORTED_TAGS else f" -{tag}")
    return "".join(parts)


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
        tag = m.group("tag").lower()
        inner = m.group("text")
        href_match = _MXP_HREF_RE.search(m.group("attrs"))
        if href_match is not None:
            link = _make_link_from_href(href_match.group("href"))
        elif tag == "send":
            # <SEND> 不带 href：按 MXP 规范，点击时发送的就是链接文本本身
            link = _make_link_from_href(inner.strip())
        else:
            # <a> / <url> 不带 href 不是链接（HTML 语义），按普通文本处理
            link = None
        # 链接段内含 reset 不再降级：前端渲染层在复位后补回下划线属性，
        # 链接保持可点（2026-12-15 修复的既有缺陷：旧实现整段丢弃链接）。
        if link is not None:
            segments.append(Segment(text=inner, link=link))
            found_link = True
        else:
            # 未识别的 MXP 链接：把原始匹配整体当普通文本透传
            # （保留 MXP 标签原貌比静默吞掉更安全；但链接语义不成立）
            # 这里选择保留 inner 文本作为普通文本，避免把标签噪音暴露给终端。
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
