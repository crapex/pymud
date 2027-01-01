"""客户端地址解析：直连来源、可信代理转发头与 IP 分类。"""
from __future__ import annotations

from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address, ip_network
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit


@dataclass(frozen=True, slots=True)
class ResolvedClient:
    """一次请求解析后的客户端地址信息。"""

    ip: str
    scope: str  # loopback / private / global / link_local / unknown
    is_local: bool
    via_proxy: bool
    proxy_headers_present: bool


def normalize_ip(value: str | None) -> str:
    """归一 IP 文本：去方括号 / 空白，IPv4-mapped IPv6 还原为 IPv4。"""
    if not value:
        return ""
    raw = str(value).strip()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    try:
        addr = ip_address(raw)
    except ValueError:
        return raw
    if isinstance(addr, IPv6Address) and addr.ipv4_mapped is not None:
        return str(addr.ipv4_mapped)
    return str(addr)


def _networks(values: Sequence[str] | None):
    result = []
    for item in values or []:
        text = str(item).strip()
        if not text:
            continue
        try:
            result.append(ip_network(text, strict=False))
        except ValueError:
            continue
    return result


def _is_trusted(ip: str, networks) -> bool:
    if not ip or not networks:
        return False
    try:
        addr = ip_address(ip)
    except ValueError:
        return False
    return any(addr in network for network in networks if network.version == addr.version)


def classify_ip(ip: str) -> str:
    """把 IP 归类为 loopback / private / global / link_local / unknown。"""
    try:
        addr = ip_address(ip)
    except ValueError:
        return "unknown"
    if addr.is_loopback:
        return "loopback"
    if addr.is_link_local:
        return "link_local"
    if addr.is_private:
        return "private"
    if addr.is_global:
        return "global"
    return "unknown"


def _header_map(headers: Any) -> dict[str, str]:
    if headers is None:
        return {}
    try:
        items = headers.items()
    except Exception:  # noqa: BLE001
        return {}
    return {str(key).lower(): str(value) for key, value in items}


def resolve_client_address(
    peer_ip: str | None,
    headers: Any,
    trusted_proxies: Sequence[str] | None = None,
) -> ResolvedClient:
    """解析客户端地址；仅当直连来源在可信代理列表内时采信转发头。"""
    normalized_headers = _header_map(headers)
    peer = normalize_ip(peer_ip)
    xff = normalized_headers.get("x-forwarded-for", "").strip()
    x_real = normalized_headers.get("x-real-ip", "").strip()
    forwarded = normalized_headers.get("forwarded", "").strip()
    x_forwarded_host = normalized_headers.get("x-forwarded-host", "").strip()
    proxy_headers_present = bool(
        xff or x_real or forwarded or x_forwarded_host
    )

    networks = _networks(trusted_proxies)
    peer_trusted = _is_trusted(peer, networks)
    ip = peer
    via_proxy = False

    if peer_trusted and (xff or x_real):
        if xff:
            chain = [normalize_ip(part) for part in xff.split(",") if part.strip()]
            candidates = [*chain, peer]
            selected = chain[0] if chain else peer
            for candidate in reversed(candidates):
                if not candidate:
                    continue
                if _is_trusted(candidate, networks):
                    continue
                selected = candidate
                break
            ip = selected
        else:
            ip = normalize_ip(x_real)
        via_proxy = True

    scope = classify_ip(ip)
    return ResolvedClient(
        ip=ip,
        scope=scope,
        is_local=(scope == "loopback"),
        via_proxy=via_proxy,
        proxy_headers_present=proxy_headers_present,
    )


def hostname_from_host_header(host_header: str | None) -> str:
    """从 Host 头取出主机名（支持 `[::1]:8000` / `localhost:8000`）。"""
    raw = str(host_header or "").strip()
    if not raw:
        return ""
    if raw.startswith("["):
        end = raw.find("]")
        if end != -1:
            return raw[1:end].lower()
        return raw.lower()
    if raw.count(":") == 1:
        return raw.rsplit(":", 1)[0].lower()
    return raw.lower()


def is_loopback_hostname(hostname: str | None) -> bool:
    host = str(hostname or "").strip().lower().strip("[]")
    if not host:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def is_loopback_host(host_header: str | None) -> bool:
    """Host 头是否为 localhost / loopback IP（可带端口）。"""
    return is_loopback_hostname(hostname_from_host_header(host_header))


def is_loopback_origin(origin: str | None) -> bool:
    """Origin / Referer URL 的主机是否为 loopback（拒绝 `null`）。"""
    raw = str(origin or "").strip()
    if not raw or raw.lower() == "null":
        return False
    try:
        parts = urlsplit(raw)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    return is_loopback_hostname(parts.hostname)
