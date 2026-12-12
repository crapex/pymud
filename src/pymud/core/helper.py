from __future__ import annotations
from typing import Tuple, Set, NamedTuple, TYPE_CHECKING
import socket
import ipaddress
import psutil

if TYPE_CHECKING:
    from pymud.models.settings import NetworkSettings


class ProxyEntry(NamedTuple):
    """代理条目。

    name = ``Settings.network.proxies`` 的**键**（菜单显示名，如「本地socks」）；
    url  = 同一字典的**值**（实际使用的代理地址，如 ``socks5://127.0.0.1:1080``）。
    """

    name: str
    url: str


class Helper:
    """
    A helper class for various utility functions.
    """

    @classmethod
    def getIPList(cls) -> Tuple[Set, Set]:
        ipv4_list = []
        ipv6_list = []

        for interface in socket.getaddrinfo(socket.gethostname(), None):
            socktype = interface[1]
            proto = interface[2]
            if socktype not in (socket.SOCK_STREAM, 0) and proto != socket.IPPROTO_TCP:
                continue
            ip = interface[4][0]
            ip_value = ip.split("%", 1)[0]
            try:
                addr = ipaddress.ip_address(ip_value)
            except ValueError:
                continue
            
            if addr.is_link_local or addr.is_loopback:
                continue

            if addr.version == 6:
                ipv6_list.append(ip_value)
            else:
                ipv4_list.append(ip_value)

        return set(ipv4_list), set(ipv6_list)


    @staticmethod
    def getIPList2() -> Tuple[Set[str], Set[str]]:
        """返回 (可用出口 IPv4 集合, 可用出口 IPv6 集合)。

        已排除：回环网卡与回环地址、链路本地地址、组播地址、未指定地址、保留地址，
        以及处于 down 状态的网卡上的地址。
        """
        # 只保留 up 状态的网卡：down 网卡上的地址无法用于对外连接
        up_ifaces = {name for name, st in psutil.net_if_stats().items() if st.isup}

        v4: Set[str] = set()
        v6: Set[str] = set()
        for name, addrs in psutil.net_if_addrs().items():
            if name not in up_ifaces:
                continue
            for addr in addrs:
                if addr.family not in (socket.AF_INET, socket.AF_INET6):
                    continue
                # 剥掉 IPv6 的 %scope 后缀（fe80::1%eth0），带 scope 的地址无法跨接口复用
                ip = addr.address.split("%", 1)[0]
                try:
                    a = ipaddress.ip_address(ip)
                except ValueError:
                    continue
                if a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified or a.is_reserved:
                    continue
                (v4 if a.version == 4 else v6).add(ip)
        return v4, v6

    @staticmethod
    def getLocalAddrList(network: "NetworkSettings") -> list[str]:
        """本地出口地址列表（世界菜单 → 角色 → 网络项 的数据源）。

        - ``local_addr == "auto"``：自动探测本机可用地址；``network.ipv6`` 为真才并入 IPv6
        - ``local_addr == "preset"``：直接采用预设值 ``network.ip_list``（不触发探测）

        返回顺序稳定（自动探测时按地址排序，IPv4 在前）——前端靠列表下标算
        ``address_index``，次序一变下标就跟着变。
        """
        if network.local_addr == "auto":
            ipv4, ipv6 = Helper.getIPList2()
            address_list = sorted(ipv4)
            if network.ipv6:
                address_list += sorted(ipv6)
            return address_list
        return list(network.ip_list)

    @staticmethod
    def getProxyList(network: "NetworkSettings") -> list[ProxyEntry]:
        """代理服务器列表（世界菜单 → 角色 → 网络项 的数据源）。

        ``network.proxy`` 为假表示「不显示代理列表」→ 返回空列表；
        为真时直接采用 ``network.proxies`` 的值（URL），并带上键（显示名）。
        顺序按配置里的插入序。
        """
        if not network.proxy:
            return []
        return [ProxyEntry(name=label, url=address) for label, address in network.proxies.items()]
