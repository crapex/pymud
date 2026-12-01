from __future__ import annotations
from typing import Tuple, Set
import socket
import ipaddress
import psutil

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