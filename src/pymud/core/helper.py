from __future__ import annotations
from typing import Tuple, Set, NamedTuple, Optional, TYPE_CHECKING
import socket
import ipaddress
import psutil

from pymud.i18n import t

if TYPE_CHECKING:
    from pymud.models.settings import NetworkSettings


class AddressSelection(NamedTuple):
    """地址选择的结果：出口地址 / 代理 / 序号。

    - ``address_index``：出口地址在预设列表里的**下标**（0 基；-1 = 未指定），
      与前端 REST 建会话的约定一致；
    - ``local_addr``：真正要绑定的出口地址；
    - ``proxy``：代理地址（与 ``local_addr`` 互斥）。
    """

    address_index: int = -1
    local_addr: Optional[str] = None
    proxy: Optional[str] = None


class AddressSelectorError(Exception):
    """地址选择参数非法。

    ``kind`` 是错误种类（``ip_preset`` / ``proxy_preset`` / ``ip_address`` /
    ``invalid``），由调用方映射成各自的 i18n 文案——``#session`` 与
    ``#connect`` 的措辞不同，但判定逻辑是同一套。
    """

    def __init__(self, kind: str, value: str = "") -> None:
        super().__init__(f"{kind}: {value}")
        self.kind = kind
        self.value = value


#: 地址选择错误 → i18n 文案 key（``#session`` 与 ``#connect`` 各有一套措辞）。
ADDRESS_ERROR_MESSAGES: dict[str, dict[str, str]] = {
    "#session": {
        "ip_preset": "session.command.error.invalid.ip.preset",
        "proxy_preset": "session.command.error.invalid.proxy.preset",
        "ip_address": "session.command.error.invalid.ip.address",
        "invalid": "session.command.error",
    },
    "#connect": {
        "ip_preset": "ip.preset.invalid",
        "proxy_preset": "proxy.preset.invalid",
        "ip_address": "ip.addess.invalid",
        "invalid": "connection.param.invalid",
    },
}


def address_error_message(style: str, exc: AddressSelectorError) -> str:
    """把地址选择错误翻译成用户能看的文案。

    :param style: ``"#session"`` 或 ``"#connect"``
    :param exc: 解析器抛出的错误
    """
    table = ADDRESS_ERROR_MESSAGES.get(style, ADDRESS_ERROR_MESSAGES["#session"])
    key = table.get(exc.kind, table["invalid"])
    if exc.kind == "ip_address":
        return t(key, address=exc.value)
    if exc.kind == "invalid":
        return t(key)
    return t(key, preset=exc.value)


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

    @staticmethod
    def parseAddressSelector(selector: str, network: "NetworkSettings") -> AddressSelection:
        """解析地址选择串（``#session`` / ``#connect`` 共用）。

        支持的写法：

        - ``#0`` —— 不指定出口（直连本机默认网络）；
        - ``#N`` —— 第 N 个本地 IP 预设（**1 基**，与 ``#connect`` 文档一致），
          预设列表 = :meth:`getLocalAddrList`（世界菜单看到的那一份）；
        - ``@名称`` —— 代理预设（``network.proxies`` 的键 = 显示名）；
        - ``socks5://…``（或其它 ``scheme://``）—— 代理地址直写；
        - 裸 IP —— 出口地址直写。

        参数非法时抛 :class:`AddressSelectorError`（**不**建会话、不连网）。
        """
        text = str(selector or "").strip()
        if not text:
            raise AddressSelectorError("invalid")

        if text.startswith("#"):
            index_text = text[1:]
            try:
                index = int(index_text)
            except ValueError:
                raise AddressSelectorError("ip_preset", index_text) from None
            if index == 0:
                # 不指定出口：直连本机默认网络
                return AddressSelection()
            if index < 0:
                raise AddressSelectorError("ip_preset", index_text)
            address_list = Helper.getLocalAddrList(network)
            if index > len(address_list):
                raise AddressSelectorError("ip_preset", index_text)
            return AddressSelection(
                address_index=index - 1,
                local_addr=address_list[index - 1],
            )

        if text.startswith("@"):
            key = text[1:]
            proxy = network.proxies.get(key)
            if proxy is None:
                raise AddressSelectorError("proxy_preset", key)
            return AddressSelection(proxy=proxy)

        if "://" in text:
            # 代理地址直写（socks5:// / http:// …）
            return AddressSelection(proxy=text)

        try:
            address = str(ipaddress.ip_address(text))
        except ValueError:
            raise AddressSelectorError("ip_address", text) from None
        return AddressSelection(local_addr=address)
