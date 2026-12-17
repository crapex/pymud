from __future__ import annotations

from typing import TYPE_CHECKING, List, Dict, Union, Optional

import logging
import re
from datetime import datetime
from socket import socket
from ipaddress import ip_address, IPv4Address, IPv6Address, AddressValueError
from asyncio import BaseTransport, Protocol, Transport
from typing import Optional, Tuple, cast, runtime_checkable
from typing import Protocol as CheckingProtocol
import zlib
from pymud.i18n import t
from pymud.core import PYMUD_APP_NAME, PYMUD_APP_VERSION, PYMUD_AUTHOR
from pymud.core.links import build_mxp_supports

if TYPE_CHECKING:
    from pymud.models.sessions import SessionContext
    from pymud.core.session import Session

IAC = b"\xff"  # TELNET 命令字 IAC
DONT = b"\xfe"
DO = b"\xfd"
WONT = b"\xfc"
WILL = b"\xfb"
SE = b"\xf0"
NOP = b"\xf1"
DM = b"\xf2"
BRK = b"\xf3"
IP = b"\xf4"
AO = b"\xf5"
AYT = b"\xf6"
EC = b"\xf7"
EL = b"\xf8"
GA = b"\xf9"
SB = b"\xfa"

LOGOUT = b"\x12"
ECHO = b"\x01"

CHARSET = b"*"
REQUEST = 1
ACCEPTED = 2
REJECTED = 3
TTABLE_IS = 4
TTABLE_REJECTED = 5
TTABLE_ACK = 6
TTABLE_NAK = 7

# TELNET & MUD PROTOCOLS OPTIONS
# IAC DO TTYPE        x18      https://tintin.mudhalla.net/protocols/mtts/
# IAC DO NAWS            x1F   Negotiate About Window Size  https://www.rfc-editor.org/rfc/rfc1073.html
# IAC DO NEW_ENVIRON    b"'"     https://tintin.mudhalla.net/protocols/mnes/
# IAC WILL b'\xc9'        GMCP 201   https://tintin.mudhalla.net/protocols/gmcp/
# IAC WILL b'F'        MSSP 70         https://tintin.mudhalla.net/protocols/mssp/
# IAC WILL CHARSET        b"*"      https://www.rfc-editor.org/rfc/rfc2066.html
# IAC WILL b'Z'        90, MUD Sound Protocol, MSP   http://www.zuggsoft.com/zmud/msp.htm

LINEMODE = b'"'  # LINEMODE, rfc1184 https://www.rfc-editor.org/rfc/rfc1184.html
SGA = b"\x03"  # SUPPRESS GO AHEAD, rfc858 https://www.rfc-editor.org/rfc/rfc858.html

TTYPE = b"\x18"  # MUD终端类型标准，Mud Terminal Type Standard, https://tintin.mudhalla.net/protocols/mtts/
NAWS = b"\x1f"  # 协商窗口尺寸， RFC1073， Negotiate About Window Size,  https://www.rfc-editor.org/rfc/rfc1073.html
MNES = b"'"  # MUD环境标准，MUD NEW-ENVIRON Standard， https://tintin.mudhalla.net/protocols/mnes/

# 通用MUD通信协议, Generic Mud Communication Protocol, https://tintin.mudhalla.net/protocols/gmcp/
GMCP = b"\xc9"

# MUD服务器数据协议, Mud Server Data Protocol, https://tintin.mudhalla.net/protocols/msdp/
MSDP = b"E"
MSDP_VAR = 1
MSDP_VAL = 2
MSDP_TABLE_OPEN = 3
MSDP_TABLE_CLOSE = 4
MSDP_ARRAY_OPEN = 5
MSDP_ARRAY_CLOSE = 6

# MUD服务器状态协议， Mud Server Status Protocol, https://tintin.mudhalla.net/protocols/mssp/
MSSP = b"F"
MSSP_VAR = 1
MSSP_VAL = 2

# MUD客户端压缩协议，V1V2V3版， 参见 http://www.zuggsoft.com/zmud/mcp.htm, https://tintin.mudhalla.net/protocols/mccp/
# MCCP V1 使用选项85(U)作为协商选项，于1998年定义；
# 2000年， 规定了MCCP V2，使用选项86（V）作为协商选项。
# 此后，MCCP1由于子协商内容非法， 2004年被弃用。当前所有MUD服务器端均切换到支持V2版协议。
# 2019年，V3协议被定义，但作为一个新协议使用，当前尚未支持。
MCCP1 = b"U"  # MUD客户端压缩协议V1，已被弃用
MCCP2 = b"V"  # MUD客户端压缩协议V2， Mud Client Compression Protocol， https://tintin.mudhalla.net/protocols/mccp/
MCCP3 = b"W"  # MUD客户端压缩协议V3, V2版同样可参见 http://www.zuggsoft.com/zmud/mcp.htm

# MUD声音协议, MUD Sound Protocol,  http://www.zuggsoft.com/zmud/msp.htm
MSP = b"Z"

# MUD扩展协议, MUD eXtension Protocol, http://www.zuggsoft.com/zmud/mxp.htm
MXP = b"["

# MXP 支持查询（<SUPPORT>）的识别。
# 查询必须位于行首：前面只允许 MXP 行标签（ESC[数字z），正文里的同名文本不算查询。
_MXP_SUPPORT_QUERY_RE = re.compile(rb"<SUPPORT\b(?P<args>[^>]*)>", re.IGNORECASE)
_MXP_LINE_TAG_RE = re.compile(rb"(?:\x1b\[\d+z)*")

_cmd_name_str = {
    IAC: "IAC",
    WILL: "WILL",
    WONT: "WONT",
    DO: "DO",
    DONT: "DONT",
    SB: "SB",
    SE: "SE",
}

_option_name_str = {
    LINEMODE: "LINEMODE",
    SGA: "SGA",
    ECHO: "ECHO",
    CHARSET: "CHARSET",
    TTYPE: "TTYPE",
    NAWS: "NAWS",
    MNES: "MNES",
    GMCP: "GMCP",
    MSDP: "MSDP",
    MSSP: "MSSP",
    MCCP2: "MCCP2",
    MCCP3: "MCCP3",
    MSP: "MSP",
    MXP: "MXP",
}


def name_command(cmd):
    if cmd in _cmd_name_str.keys():
        return _cmd_name_str[cmd]
    else:
        return cmd


def name_option(opt):
    if opt in _option_name_str.keys():
        return _option_name_str[opt]
    return opt

@runtime_checkable
class DuckTransport(CheckingProtocol):
    def write(self, data: bytes) -> None: ...
    def close(self) -> None: ...


class MudClientProtocol(Protocol):
    """
    适用于MUD客户端的asyncio的协议实现
    基本协议： TELNET
    扩展协议： GMCP, MCDP, MSP, MXP等等
    """

    def __init__(self, session: Session, context: SessionContext, *, onConnected: Optional[callable] = None, onDisconnected: Optional[callable] = None, **kwargs) -> None:
        """
        MUD客户端协议实现, 参数包括：
          + session: 管理protocol的会话
          + settings: MUD服务器设置
        除此之外，还可以接受的命名参数包括：
          + onConnected:    当连接建立时的回调，包含2个参数： MudClientProtocol本身，以及生成的传输Transport对象
          + onDisconnected: 当连接断开时的回调，包含1个参数： MudClientProtocol本身
        """

        self.log = logging.getLogger("pymud.MudClientProtocol")
        self.session = session  # 数据处理的会话
        self.context = context
        self._connected = False  # 连接状态标识
        self._transport: Transport | None = None
        self._server_linebuffer : bytearray = bytearray()
        self._iac_handlers = dict()  # 支持选项协商处理函数
        self._iac_subneg_handlers = dict()  # 处理选项子协商处理函数

        for k, v in _option_name_str.items():
            func = getattr(
                self, f"handle_{v.lower()}", None
            )  # 选项协商处理函数，处理函数中使用小写字母
            self._iac_handlers[k] = func
            subfunc = getattr(self, f"handle_{v.lower()}_sb", None)  # 子协商处理函数
            self._iac_subneg_handlers[k] = subfunc

        self.encoding = context.server.encoding
        self.encoding_errors = context.server.encoding_errors# 编码解码错误时的处理

        self.mnes = {
            "CHARSET": self.context.client.encoding,
            "CLIENT_NAME": PYMUD_APP_NAME,
            "CLIENT_VERSION": PYMUD_APP_VERSION,
            "AUTHOR": PYMUD_AUTHOR
        }

        self._extra = dict()  # 存储有关的额外信息的词典

        self.mssp = dict()  # 存储MSSP协议传来的服务器有关参数
        self.msdp = dict()  # 存储MSDP协议传来的服务器所有数据
        self.gmcp = dict()  # 存储GMCP协议传来的服务器所有数据

        # MCCP2（服务器->客户端）与MCCP3（客户端->服务器）的压缩流状态
        self._decompressor: Optional[zlib.decompressobj] = None  # MCCP2解压流
        self._compressor: Optional[zlib.compressobj] = None  # MCCP3压缩流
        self._mccp2_active = False  # MCCP2压缩是否已启用
        self._mccp3_active = False  # MCCP3压缩是否已启用

        self._extra.update(kwargs=kwargs)

        self.on_connection_made = onConnected  # 连接时的回调
        self.on_connection_lost = onDisconnected  # 断开时的回调

    def get_extra_info(self, name, default=None):
        """获取传输信息或者额外的协议信息."""
        if self._transport:
            default = self._transport.get_extra_info(name, default)
        return self._extra.get(name, default)

    def connection_made(self, transport: BaseTransport) -> None:
        assert isinstance(transport, DuckTransport)
        self._transport = transport  # 保存传输
        self._when_connected = datetime.now()    # 连接建立时间
        self._last_received = datetime.now()     # 最后收到数据时间
        self._when_disconnected = datetime.now() # 服务器断开时间， 仅当未连接时生效

        self._state_machine = "normal"  # 状态机标识, normal,
        self._bytes_received_count = 0  # 收到的所有字节数（含命令）
        self._bytes_count = 0  # 收到的字节数（不含协商），即写入streamreader的字节数
        self._connected = True

        # 每次连接都是新的数据流，压缩流状态需要重置
        self._reset_compression()

        self.log.info(f"已建立连接到: {self}.")

        # 若设置了onConnected回调函数，则调用
        if self.on_connection_made and callable(self.on_connection_made):
            self.on_connection_made(self._transport)

        # 设置future
        # self._waiter_connected.set_result(True)

    def connection_lost(self, exc: Exception | None) -> None:
        if exc is None:
            self.log.info(f"连接已经断开: {self}.")
        else:
            self.log.warning(f"由于异常连接已经断开: {self}, {exc}.")

        self._transport = None
        self._connected = False
        self._when_disconnected = datetime.now()
        self._state_machine = "normal"  # 状态机标识恢复到 normal,
        self._reset_compression()  # 连接已断开，压缩流状态一并重置

        # 若设置了onDisconnected回调函数，则调用
        callback = self.on_connection_lost
        if callable(callback):
            try:
                callback(self)
            except Exception as e:
                self.log.exception(f"执行 on_connection_lost 回调时发生异常: {self}, {e}")

    def eof_received(self):
        self.log.debug("收到服务器发来的EOF, 连接关闭.")
        return None

    def data_received(self, data: bytes) -> None:
        """
        接收服务器数据。

        处理流程：
          1. 未启用MCCP2压缩时，数据原样进入telnet状态机；
          2. 启用MCCP2压缩后（收到 IAC SB MCCP2 IAC SE），数据先解压，再进入telnet状态机；
          3. 压缩启动标记与压缩数据可能同处一个TCP包，此时标记之后的剩余数据属于压缩流。
        """
        self._last_received = datetime.now()
        self._bytes_received_count += len(data)

        # 1. 已启用MCCP2压缩：数据先解压，再进入telnet状态机
        if self._decompressor is not None:
            plain = self._decompress(data)
            if plain:
                self._process_telnet(plain)
            return

        # 2. 未启用压缩：数据直接进入telnet状态机
        rest = self._process_telnet(data)

        # 3. 处理途中启用了MCCP2压缩：剩余部分属于压缩流
        if rest:
            plain = self._decompress(rest)
            if plain:
                self._process_telnet(plain)

    def _process_telnet(self, data: bytes) -> bytes:
        """
        telnet状态机逐字节处理数据。

        :param data: 待处理的明文数据
        :return: 未被处理的剩余数据（处理途中启用了MCCP2压缩时，剩余部分为压缩流数据）
        """
        # 本次处理开始前的解压流：若处理途中新建了解压流，说明其间收到MCCP2压缩启动标记
        decompressor = self._decompressor

        for idx, onebyte in enumerate(data):
            # 上一个字节是MCCP2压缩启动标记，从本字节起属于压缩流
            if self._decompressor is not None and self._decompressor is not decompressor:
                return data[idx:]

            byte = bytes(
                [
                    onebyte,
                ]
            )

            # 状态机为 正常，接下来可能接收到命令包括 IAC 或 正常字符
            if self._state_machine == "normal":
                if byte == IAC:  # 若接收到IAC，状态机切换到等待命令
                    self._state_machine = "waitcommand"
                    self.go_ahead()
                else:  # 否则收到为正常数据，缓存到行，直到遇到回车或者GA/NOP
                    self._server_linebuffer.extend(byte)
                    self._bytes_count += 1
                    if onebyte == ord("\n"):
                        # MXP支持查询（北侠等服务器用文本行发起，不走telnet协商）：
                        # 该行是协议对话，不进显示。
                        if self._handle_mxp_support_query(self._server_linebuffer):
                            self._server_linebuffer.clear()
                            continue
                        # 非MXP则交给session处置
                        self.go_ahead()

            # 状态机为 等待命令，接下来应该收到的字节仅可能包括： WILL/WONT/DO/DONT/SB
            elif self._state_machine == "waitcommand":
                if byte in (WILL, WONT, DO, DONT):  # 此时，后续选项仅1个字节
                    self._iac_command = byte
                    self._state_machine = "waitoption"  # 后续为选项
                elif byte == SB:
                    self._iac_command = byte
                    self._iac_sub_neg_data = IAC + SB  # 保存完整子协商命令
                    self._state_machine = (
                        "waitsubnegotiation"  # 后续为子协商，以 IAC SE终止
                    )
                elif byte == NOP:  # 空操作 
                    self.log.debug("收到服务器NOP指令: IAC NOP")
                    self._state_machine = "normal"
                    # 对NOP信号和GA信号处理相同
                    self.go_ahead()
                elif byte == GA:
                    self.log.debug("收到服务器GA指令: IAC GA")
                    self._state_machine = "normal"
                    # 对NOP信号和GA信号处理相同，让缓冲区全部发送出去
                    self.go_ahead()
                else:  # 错误数据，无法处置，记录错误，并恢复状态机到normal
                    self.log.error(f"与服务器协商过程中，收到未处理的非法命令: {byte}")
                    self._state_machine = "normal"

            elif self._state_machine == "waitoption":  # 后续可以接受选项
                if byte in _option_name_str.keys():
                    iac_handler = self._iac_handlers[byte]  # 根据选项选择对应的处理函数
                    if iac_handler and callable(iac_handler):
                        self.log.debug(
                            f"收到IAC选项协商: IAC {name_command(self._iac_command)} {name_option(byte)}, 并传递至处理函数 {iac_handler.__name__}"
                        )
                        iac_handler(self._iac_command)  # 执行IAC协商
                    else:
                        self.log.debug(
                            f"收到不支持(尚未定义处理函数)的IAC协商: IAC {name_command(self._iac_command)} {name_option(byte)}, 将使用默认处理（不接受）"
                        )
                        self._iac_default_handler(self._iac_command, byte)
                    self._state_machine = "normal"  # 状态机恢复到正常状态
                else:
                    self.log.warning(
                        f"收到不识别(不在定义范围内)的IAC协商: IAC {name_command(self._iac_command)} {name_option(byte)}, 将使用默认处理（不接受）"
                    )
                    self._iac_default_handler(self._iac_command, byte)
                    self._state_machine = "normal"  # 状态机恢复到正常状态

            elif self._state_machine == "waitsubnegotiation":  # 当收到了IAC SB
                # 此时，下一个字节应为可选选项，至少不应为IAC
                if byte != IAC:
                    self._iac_sub_neg_option = byte  # 保存子协商选项
                    self._iac_sub_neg_data += byte  # 保存子协商全部内容
                    self._state_machine = "waitsbdata"  # 下一状态，等待子协商数据
                else:
                    self.log.error("子协商中在等待选项码的字节中错误收到了IAC")
                    self._state_machine = "normal"  # 此时丢弃所有前面的状态

            elif self._state_machine == "waitsbdata":
                self._iac_sub_neg_data += byte  # 保存子协商全部内容
                if byte == IAC:
                    # 在子协商过程中，如果收到IAC，则下一个字节可能是其他，或者SE。
                    #   当下一个字节为其他时，IAC是子协商中的一个字符
                    #   当下一个字节为SE时，表示子协商命令结束
                    # 基于上述理由，在子协商状态下，状态机的转换规则为：
                    #   1. 子协商中收到IAC后，状态切换为 waitse
                    #   2. 在waitse之后，如果收到SE，则子协商结束，回复到normal
                    #   3. 在waitse之后，如果收到的不是SE，则回复到waitsubnegotiation状态
                    self._state_machine = "waitse"
                else:
                    # 子协商过程中，收到的所有非IAC字节，都是子协商的具体内容
                    pass

            elif self._state_machine == "waitse":
                self._iac_sub_neg_data += byte  # 保存子协商全部内容
                if byte == SE:  # IAC SE 表示子协商已接收完毕
                    self._state_machine = "normal"
                    if self._iac_sub_neg_option in _option_name_str.keys():
                        iac_subneg_handler = self._iac_subneg_handlers[
                            self._iac_sub_neg_option
                        ]  # 根据选项子协商选择对应的处理函数
                        if iac_subneg_handler and callable(iac_subneg_handler):
                            self.log.debug(
                                f"收到{name_option(self._iac_sub_neg_option)}选项子协商: {self._iac_sub_neg_data}, 并传递至处理函数 {iac_subneg_handler.__name__}"
                            )
                            iac_subneg_handler(self._iac_sub_neg_data)
                        else:
                            self.log.debug(
                                f"收到不支持(尚未定义处理函数)的{name_option(self._iac_sub_neg_option)}选项子协商: {self._iac_sub_neg_data}, 将丢弃数据不处理."
                            )
                else:
                    self._state_machine = "waitsbdata"

    # MCCP压缩相关方法
    def _reset_compression(self) -> None:
        """重置压缩流状态（连接建立 / 断开时调用）。"""
        self._decompressor = None
        self._compressor = None
        self._mccp2_active = False
        self._mccp3_active = False

    def _decompress(self, data: bytes) -> bytes:
        """
        解压MCCP2压缩流数据。

        :param data: 压缩流数据
        :return: 解压后的明文数据（压缩流正常结束时，其后的普通telnet数据一并返回）
        """
        decompressor = self._decompressor
        if decompressor is None:
            return b""

        try:
            plain = decompressor.decompress(data)
        except zlib.error as ex:
            # 解压失败：按规范回退为普通telnet连接（发送 IAC DONT MCCP2），连接不断开
            self.log.error(f"MCCP2压缩流解压失败，降级为普通telnet连接: {ex}")
            self._decompressor = None
            self._mccp2_active = False
            if self._transport:
                self.write(IAC + DONT + MCCP2)
            return b""

        if decompressor.eof:
            # 服务器以Z_FINISH正常结束了压缩流，其后为普通telnet数据
            plain += decompressor.unused_data
            self._decompressor = None
            self._mccp2_active = False
            self.log.info("MCCP2压缩流已结束，后续数据按普通telnet处理。")

        return plain

    def _stop_mccp2(self) -> None:
        """结束MCCP2压缩：停用解压流（后续数据按普通telnet处理）。"""
        self._decompressor = None
        self._mccp2_active = False

    def _stop_mccp3(self) -> None:
        """结束MCCP3压缩：收尾压缩流并停用压缩。"""
        compressor = self._compressor
        if compressor is None:
            return

        self._compressor = None
        self._mccp3_active = False

        try:
            tail = compressor.flush()
        except zlib.error as ex:
            self.log.error(f"MCCP3压缩流收尾失败: {ex}")
            return

        if tail:
            self.write(tail)  # 收尾数据不再压缩

    # public properties
    @property
    def duration(self):
        """自客户端上次连接以来的连接总时间，以秒为单位，浮点数表示。断开后返回上次连接的总时间"""
        if self._connected:
            return (datetime.now() - self._when_connected).total_seconds()
        else:
            return (self._when_disconnected - self._when_connected).total_seconds()

    @property
    def idle(self):
        """自收到上一个服务器发送数据以来的总时间，以秒为单位，浮点数表示。断开后返回INFINITY（无穷大）"""
        if self._connected:
            return (datetime.now() - self._last_received).total_seconds()
        else:
            return float("infinity")

    @property
    def connected(self):
        """返回当前协议传输的连接状态"""
        return self._connected

    def close(self):
        """关闭当前传输。若处于关闭中或已关闭，则无效"""
        if self._transport and not self._transport.is_closing():
            self._transport.close()

    def write(self, data) -> None:
        """
        向服务器发送数据（协议层的唯一出站入口）。

        MCCP3启用时，数据先经zlib压缩再发送；否则原样发送。
        压缩后以Z_SYNC_FLUSH刷新，保证服务器无需等待后续数据即可解开本次内容。

        :param data: 待发送的数据，应为 bytes, bytearray, memoryview 类型
        """
        if not self._transport or self._transport.is_closing():
            return

        if self._compressor is not None:
            data = self._compressor.compress(bytes(data))
            data += self._compressor.flush(zlib.Z_SYNC_FLUSH)

        self._transport.write(data)

    def go_ahead(self):
        """将当前字节的完整缓冲内容向消费端推送一次"""
        # 0. return when the buffer is empty
        if len(self._server_linebuffer) == 0:
            return
        
        # 1. decode
        serverdata = self._server_linebuffer.decode(
            self.context.server.encoding, 
            self.context.server.encoding_errors)

        # 2. clear buff
        self._server_linebuffer.clear()

        # 3. session handler
        self.session.onServerData(serverdata)

    # public protocol methods
    def __repr__(self):
        "%r下的表述"
        hostport = self.get_extra_info("peername", ["-", "closing"])[:2]  # type: ignore
        return "<Peer {0} {1}>".format(*hostport)

    def _iac_default_handler(self, cmd, option):
        """
        默认IAC协商处理, 对于不识别的选项，直接回复不接受
        对于WILL,WONT回复DONT; 对于DO,DONT回复WONT
        """
        if cmd in (WILL, WONT):
            ack = DONT

        elif cmd in (DO, DONT):
            ack = WONT

        else:
            # 非正常情况，此由前述函数调用和处理确保为为不可能分支。为保留代码完整性而保留
            self.log.error(
                f"选项协商进入非正常分支，参考数据: , _iac_default_handler, {cmd}, {option}"
            )
            return

        self.write(IAC + ack + option)
        
        self.log.debug(
            f"使用默认协商处理拒绝了服务器的请求的 IAC {name_command(cmd)} {name_option(option)}, 回复为 IAC {name_command(ack)} {name_option(option)}"
        )

    # SGA done.
    def handle_sga(self, cmd):
        """
        SGA, supress go ahead, 抑制 GA 信号。在全双工环境中，不需要GA信号，因此默认同意抑制
        """
        if cmd == WILL:
            if self.context.server.SGA:
                self.write(IAC + DO + SGA)
                self.log.debug("发送选项协商, 同意抑制GA信号 IAC DO SGA.")
            else:
                self.write(IAC + DONT + SGA)
                self.log.debug("发送选项协商, 不同意抑制GA信号 IAC DONT SGA.")

        else:
            self.log.warning(
                f"收到服务器的未处理的SGA协商: IAC {name_command(cmd)} SGA"
            )

    # ECHO done.
    def handle_echo(self, cmd):
        """
        ECHO, 回响。默认不同意
        """
        if cmd == WILL:
            if self.context.server.ECHO:
                self.write(IAC + DO + ECHO)
                self.log.debug("发送选项协商, 同意ECHO选项协商 IAC DO ECHO.")
            else:
                self.write(IAC + DONT + ECHO)
                self.log.debug("发送选项协商, 不同意ECHO选项协商 IAC DONT ECHO.")

        else:
            self.log.warning(
                f"收到服务器的未处理的ECHO协商: IAC {name_command(cmd)} ECHO"
            )

    def handle_charset(self, cmd):
        """
        CHARSET, 字符集协商 https://www.rfc-editor.org/rfc/rfc2066.html
        """
        nohandle = False
        if cmd == WILL:
            # 1. 回复同意CHARSET协商
            self.write(IAC + DO + CHARSET)
            self.log.debug("发送选项协商, 同意CHARSET协商 IAC DO CHARSET.等待子协商")
        elif cmd == WONT:
            nohandle = True
        elif cmd == DO:
            nohandle = True
        elif cmd == DONT:
            nohandle = True
        else:
            nohandle = True

        if nohandle:
            self.log.warning(
                f"收到服务器的未处理的CHARSET协商: IAC {name_command(cmd)} TTYPE"
            )

    def handle_charset_sb(self, data: bytes):
        "字符集子协商"
        # b'\xff\xfa*\x01;UTF-8\xff\xf0'
        # IAC SB CHARSET \x01 ; UTF-8 IAC SE
        unhandle = True
        self.log.debug("charset 子协商")
        if data[3] == REQUEST:
            charset_list = data[4:-2].decode(self.encoding).lower().split(";")
            # 若服务器存在UTF-8选项，默认选择UTF-8
            if "utf-8" in charset_list:
                sbneg = bytearray()
                sbneg.extend(IAC + SB + CHARSET)
                sbneg.append(ACCEPTED)
                sbneg.extend(b"UTF-8")
                sbneg.extend(IAC + SE)
                self.write(sbneg)
                self.log.debug(
                    '发送CHARSET子协商，同意UTF-8编码 IAC SB ACCEPTED "UTF-8" IAC SE'
                )
                unhandle = False

        if unhandle:
            self.log.warning(f"未处理CHARSET子协商: {data}")

    def handle_ttype(self, cmd):
        """
        处理MUD终端类型标准协议的协商 https://tintin.mudhalla.net/protocols/mtts/
        server - IAC DO TTYPE
        client - IAC WILL TTYPE
        等待子协商，子协商见下面的 handle_ttype_sb
        """
        nohandle = False
        if cmd == WILL:
            nohandle = True
        elif cmd == WONT:
            nohandle = True
        elif cmd == DO:
            # 1. 回复同意MTTS协商
            self.write(IAC + WILL + TTYPE)
            self._mtts_index = 0
            self.log.debug(
                "发送选项协商, 同意MTTS(TTYPE)协商 IAC WILL TTYPE.等待子协商"
            )
        elif cmd == DONT:
            nohandle = True
        else:
            nohandle = True

        if nohandle:
            self.log.warning(
                f"收到服务器的未处理的TTYPE/MTTS协商: IAC {name_command(cmd)} TTYPE"
            )

    def handle_ttype_sb(self, data):
        """
        处理TTYPE/MTTS的子协商, 详细信息参见 handle_ttype
        server - IAC   SB TTYPE SEND IAC SE
        client - IAC   SB TTYPE IS   "TINTIN++" IAC SE
        server - IAC   SB TTYPE SEND IAC SE
        client - IAC   SB TTYPE IS   "XTERM" IAC SE
        server - IAC   SB TTYPE SEND IAC SE
        client - IAC   SB TTYPE IS   "MTTS 137" IAC SE
        """
        IS, SEND = b"\x00", 1

        # 服务器子协商一定为6字节，内容为 IAC SB TTYPE SEND IAC SE
        # 由于子协商data的IAC SB TTYPE和后面的IAC SE都是固定写进去的，在之前判断过，因此此处不判断
        # 因此判断服务器子协商命令，仅判断长度为6和第4字节为SEND
        if (len(data) == 6) and (data[3] == SEND):
            if self._mtts_index == 0:
                # 第一次收到，回复客户端全名，全大写
                self.write(
                    IAC
                    + SB
                    + TTYPE
                    + IS
                    + PYMUD_APP_NAME.encode(self.context.server.encoding, self.context.server.encoding_errors)
                    + IAC
                    + SE
                )
                self._mtts_index += 1
                self.log.debug(
                    f'回复第一次MTTS子协商: IAC SB TTYPE IS "{PYMUD_APP_NAME}" IAC SE'
                )
            elif self._mtts_index == 1:
                # 第二次收到，回复客户端终端类型，此处默认设置为XTERM(使用系统控制台), ANSI（代码已支持），后续功能完善后再更改
                # VT100 https://tintin.mudhalla.net/info/vt100/
                # XTERM https://tintin.mudhalla.net/info/xterm/
                self.write(IAC + SB + TTYPE + IS + b"XTERM" + IAC + SE)
                self._mtts_index += 1
                self.log.debug('回复第二次MTTS子协商: IAC SB TTYPE IS "XTERM" IAC SE')
            elif self._mtts_index == 2:
                # 第三次收到，回复客户端终端支持的标准功能，此处默认设置783（支持ANSI, VT100, UTF-8, 256 COLORS, TRUECOLOR, MNES），后续功能完善后再更改
                # 根据完善的终端模拟功能，修改终端标准
                #       1 "ANSI"              Client supports all common ANSI color codes.
                #       2 "VT100"             Client supports all common VT100 codes.
                #       4 "UTF-8"             Client is using UTF-8 character encoding.
                #       8 "256 COLORS"        Client supports all 256 color codes.
                #      16 "MOUSE TRACKING"    Client supports xterm mouse tracking.
                #      32 "OSC COLOR PALETTE" Client supports OSC and the OSC color palette.
                #      64 "SCREEN READER"     Client is using a screen reader.
                #     128 "PROXY"             Client is a proxy allowing different users to connect from the same IP address.
                #     256 "TRUECOLOR"         Client supports truecolor codes using semicolon notation.
                #     512 "MNES"              Client supports the Mud New Environment Standard for information exchange.
                #    1024 "MSLP"              Client supports the Mud Server Link Protocol for clickable link handling.
                #    2048 "SSL"               Client supports SSL for data encryption, preferably TLS 1.3 or higher.
                self.write(IAC + SB + TTYPE + IS + b"MTTS 783" + IAC + SE)
                self._mtts_index += 1
                self.log.debug(
                    '回复第三次MTTS子协商: IAC SB TTYPE IS "MTTS 783" IAC SE'
                )
            else:
                self.log.warning(
                    f"收到第{self._mtts_index + 1}次(正常为3次)的MTTS子协商, 将不予应答"
                )
        else:
            self.log.warning(f"收到不正确的MTTS子协商: {data}，将不予应答")

    def handle_naws(self, cmd):
        """
        处理屏幕尺寸的协商 https://www.rfc-editor.org/rfc/rfc1073.html
        服务器发送请求协商尺寸时，逻辑为：
        (server sends)  IAC DO NAWS
        (client sends)  IAC WILL NAWS
        (client sends)  IAC SB NAWS 0(WIDTH1) 80(WIDTH0) 0(HEIGHT1) 24(HEIGHT0) IAC SE
        本客户端不主动协商需要NAWS，只有当服务器协商需要NAWS时，才进行协商。
        ///后续如果是终端客户端的话，还需要考虑尺寸调整时进行协商吗？
        协商默认尺寸在config配置文件中，客户端的配置下，naws_width和naws_height
        ///协商给定的默认尺寸为: self._extra["naws_width"]和self._extra["naws_height"]
        """
        nohandle = False
        if cmd == WILL:
            nohandle = True
        elif cmd == WONT:
            nohandle = True
        elif cmd == DO:  # 正常情况下，仅处理服务器的 IAC DO NAWS
            # 1. 回复同意NAWS
            self.write(IAC + WILL + NAWS)
            self.log.debug("发送选项协商, 同意NAWS协商 IAC WILL NAWS.")
            # 2. 发送子协商确认尺寸
            width_bytes = self.context.client.naws_width.to_bytes(2, "big")
            height_bytes = self.context.client.naws_height.to_bytes(2, "big")
            sb_cmd = IAC + SB + NAWS + width_bytes + height_bytes + IAC + SE
            self.write(sb_cmd)
            self.log.debug(
                "发送NAWS选项子协商, 明确窗体尺寸。IAC SB NAWS (width = %d, height = %d) IAC SE"
                % (self.context.client.naws_width, self.context.client.naws_height)
            )
        elif cmd == DONT:
            nohandle = True
        else:
            nohandle = True

        if nohandle:
            self.log.warning(
                f"收到服务器的未处理的NAWS协商: IAC {name_command(cmd)} NAWS"
            )

    def handle_mnes(self, cmd):
        """
        处理MUD新环境标准, Mud New-Env Standard的协商 https://tintin.mudhalla.net/protocols/mnes/
        MNES作为MTTS的扩展。MTTS设计为只能响应特定的客户端特性，MNES可以提供更多的扩展
        """
        nohandle = False
        if cmd == WILL:
            nohandle = True
        elif cmd == WONT:
            nohandle = True
        elif cmd == DO:
            # 1. 回复同意MNES
            self.write(IAC + WILL + MNES)
            self.log.debug("发送选项协商, 同意MNES协商 IAC WILL MNES. 等待服务器子协商")
        elif cmd == DONT:
            nohandle = True
        else:
            nohandle = True

        if nohandle:
            self.log.warning(
                f"收到服务器的未处理的MNES协商: IAC {name_command(cmd)} MNES"
            )

    def handle_mnes_sb(self, data: bytes):
        """
        处理MNES的子协商 https://tintin.mudhalla.net/protocols/mnes/

        """

        # server - IAC   SB MNES SEND VAR "CLIENT_NAME" SEND VAR "CLIENT_VERSION" IAC SE
        # client - IAC   SB MNES IS   VAR "CLIENT_NAME" VAL "TINTIN++" IAC SE
        # client - IAC   SB MNES IS   VAR "CLIENT_VERSION" VAL "2.01.7" IAC SE
        # server - IAC   SB MNES SEND VAR "CHARSET" IAC SE
        # client - IAC   SB MNES INFO VAR "CHARSET" VAL "ASCII" IAC SE
        def send_mnes_value(var: str, val: str):
            sbneg = bytearray()
            sbneg.extend(IAC + SB + MNES)
            sbneg.append(IS)
            sbneg.extend(var.encode(self.context.server.encoding, self.context.server.encoding_errors))
            sbneg.append(VAL)
            sbneg.extend(val.encode(self.context.server.encoding, self.context.server.encoding_errors))
            sbneg.extend(IAC + SE)
            self.write(sbneg)
            self.log.debug(f"回复MNES请求: {var} = {val}")

        IS, SEND = 0, 1
        # INFO = 2
        VAR, VAL = 0, 1

        request_var = list()
        var_name = bytearray()
        state_machine = "wait_cmd"
        for idx in range(3, len(data) - 1):
            byte = data[idx]
            if state_machine == "wait_cmd":  # 下一个字节为命令, 应该是 SEND
                if byte == SEND:
                    state_machine = "wait_var"

            elif state_machine == "wait_var":
                if byte == VAR:
                    state_machine = "wait_var_content"
                    var_name.clear()

            elif state_machine == "wait_var_content":
                if byte not in (SEND, IAC):
                    var_name.append(byte)
                else:
                    if len(var_name) > 0:
                        request_var.append(var_name.decode(self.encoding))
                    state_machine = "wait_cmd"

        self.log.debug(f"收到{len(request_var)}个MNES子协商请求变量: {request_var}")
        for var_name in request_var:
            if var_name in self.mnes.keys():
                send_mnes_value(var_name, self.mnes[var_name])

    def handle_gmcp(self, cmd):
        """
        处理 通用MUD通信协议, GMCP的协商 https://tintin.mudhalla.net/protocols/gmcp/
        server - IAC WILL GMCP
        client - IAC   DO GMCP
        client - IAC   SB GMCP 'MSDP {"LIST" : "COMMANDS"}' IAC SE
        server - IAC   SB GMCP 'MSDP {"COMMANDS":["LIST","REPORT","RESET","SEND","UNREPORT"]}' IAC SE
        """
        nohandle = False
        if cmd == WILL:
            # 1. 回复同意GMCP与否
            if self.context.server.GMCP:
                self.write(IAC + DO + GMCP)
                self.log.debug("发送选项协商, 同意GMPC协商 IAC DO GMCP.")
            else:
                self.write(IAC + DONT + GMCP)
                self.log.debug("发送选项协商, 不同意GMPC协商 IAC DONT GMCP.")

            # 2. 发送GMCP子协商，获取MSDP的相关命令？待定后续处理
            # 支持了MSDP协议， 不使用GMCP获取MSDP的有关命令，即不使用 MDSP over GMCP
            # self._transport.write(IAC + SB + GMCP + b'MSDP {"LIST" : "COMMANDS"}' + IAC + SE)
            # self.log.debug(f'发送GMPC子协商 IAC SB GMCP ''MSDP {"LIST" : "COMMANDS"}'' IAC SE.')
        elif cmd == WONT:
            nohandle = True
        elif cmd == DO:
            nohandle = True
        elif cmd == DONT:
            nohandle = True
        else:
            nohandle = True

        if nohandle:
            self.log.warning(
                f"收到服务器的未处理的GMCP协商: IAC {name_command(cmd)} GMCP"
            )

    def handle_gmcp_sb(self, data: bytes):
        """
        处理GMCP的子协商 https://tintin.mudhalla.net/protocols/gmcp/
        """
        # Evennia GMCP 数据实例：
        # 在发送IAC DO GMCP之后，当发送MSDP子协商请求时，会同时收到MSDP数据和GMCP数据
        # b'\xff\xfa\xc9Core.Lists ["commands", "lists", "configurable_variables", "reportable_variables", "reported_variables", "sendable_variables"]\xff\xf0'
        # b'\xff\xfa\xc9Reportable.Variables ["name", "location", "desc"]\xff\xf0'
        # b'\xff\xfa\xc9GMCP.Move [{"result":"true","dir":["southeast","southwest","northup"],"short":"\xb9\xcf\xb2\xbd"}]\xff\xf0'
        # b'\xff\xfa\xc9GMCP.Status {"qi":1045,"name":"\xc4\xbd\xc8\xdd\xca\xc0\xbc\xd2\xbc\xd2\xd4\xf4","id":"xqtraveler\'s murong jiazei#7300006"}\xff\xf0',
        # 收到GMCP选项子协商:
        # 服务器子协商长度不确定，中间使用字符串表示一系列内容，内容长度为总长度-5
        # 子协商总长度-5为子协商的状态内容，子协商前3个字节为IAC SB GMCP，后2个字节为IAC SE
        gmcp_data = data[3:-2].decode(self.encoding)

        space_split = gmcp_data.find(" ")
        name = gmcp_data[:space_split]
        value = gmcp_data[space_split + 1 :]

        # try:
        #     value = eval(value_str)
        # except:
        #     value = value_str

        self.log.debug(f"收到GMCP子协商数据: {name} = {value}")
        self.session.onServerGMCP(name, value)

    def handle_msdp(self, cmd):
        """
        处理 通用MUD服务器数据协议, MSDP的协商 https://tintin.mudhalla.net/protocols/msdp/
        """
        # server - IAC WILL MSDP
        # client - IAC   DO MSDP
        # client - IAC   SB MSDP MSDP_VAR "LIST" MSDP_VAL "COMMANDS" IAC SE
        # server - IAC   SB MSDP MSDP_VAR "COMMANDS" MSDP_VAL MSDP_ARRAY_OPEN MSDP_VAL "LIST" MSDP_VAL "REPORT" MSDP_VAL "SEND" MSDP_ARRAY_CLOSE IAC SE
        # client - IAC   SB MSDP MSDP_VAR "LIST" MSDP_VAL "REPORTABLE_VARIABLES" IAC SE
        # server - IAC   SB MSDP MSDP_VAR "REPORTABLE_VARIABLES" MSDP_VAL "HINT" IAC SE
        # client - IAC   SB MSDP MSDP_VAR "SEND" MSDP_VAL "HINT" IAC SE
        # server - IAC   SB MSDP MSDP_VAR "HINT" MSDP_VAL "THE GAME" IAC SE

        nohandle = False
        if cmd == WILL:
            # 1. 回复同意MSDP与否
            if self.context.server.MSDP:
                self.write(IAC + DO + MSDP)
                self.log.debug("发送选项协商, 同意MSDP协商 IAC DO MSDP.")
                self.send_msdp_sb(b"LIST", b"LISTS")
                self.send_msdp_sb(b"LIST", b"REPORTABLE_VARIABLES")

            else:
                self.write(IAC + DONT + MSDP)
                self.log.debug("发送选项协商, 不同意MSDP协商 IAC DONT MSDP.")

        elif cmd == WONT:
            nohandle = True
        elif cmd == DO:
            nohandle = True
        elif cmd == DONT:
            nohandle = True
        else:
            nohandle = True

        if nohandle:
            self.log.warning(
                f"收到服务器的未处理的MSDP协商: IAC {name_command(cmd)} MSDP"
            )

    def send_msdp_sb(self, cmd: bytes, param: bytes):
        """
        发送MSDP子协商，获取MSDP的相关数据
        """
        sbneg = bytearray()
        sbneg.extend(IAC + SB + MSDP)
        sbneg.append(MSDP_VAR)
        sbneg.extend(cmd)
        sbneg.append(MSDP_VAL)
        sbneg.extend(param)
        sbneg.extend(IAC + SE)
        self.write(sbneg)
        self.log.debug(
            f'发送MSDP子协商查询支持的MSDP命令 IAC SB MSDP MSDP_VAR "{cmd.decode(self.encoding)}" MSDP_VAL "{param.decode(self.encoding)}" IAC SE.'
        )

    def handle_msdp_sb(self, data):
        """
        处理MSDP的子协商 https://tintin.mudhalla.net/protocols/msdp/
        """
        # b'\xff\xfaE\x01commands\x02\x05\x02bot_data_in\x02client_gui\x02client_options\x02default\x02echo\x02external_discord_hello\x02get_client_options\x02get_inputfuncs\x02get_value\x02hello\x02login\x02monitor\x02monitored\x02list\x02report\x02send\x02unreport\x02repeat\x02supports_set\x02text\x02unmonitor\x02unrepeat\x02webclient_options\x06\xff\xf0'
        msdp_data = dict()  # 保存服务器可用msdp命令列表

        # 服务器子协商长度不确定，中间包含若干个VAR和表示变量值的对应若干个VAL（每个VAL可能以数组、表形式包含若干个）
        # 变量名和变量值都使用字符串表示
        # 子协商总长度-5为子协商的状态内容，子协商前3个字节为IAC SB MSDP，后2个字节为IAC SE
        var_name = bytearray()
        val_in_array = list()
        val_in_table = dict()
        val_in_text = bytearray()
        current_var = None

        table_var_name, table_var_value = bytearray(), bytearray()

        state_machine = "wait_var"
        # 表内成员的状态跨字节延续（不能每轮重置，否则表里的键值全是空）
        state_machine_table = "not_initialized"
        for idx in range(3, len(data) - 2):
            byte = data[idx]
            if state_machine == "wait_var":  # 下一个字节为类型 MSDP_VAR
                if byte == MSDP_VAR:
                    # 接收变量名称,
                    state_machine = "wait_var_name"
                    var_name.clear()  # var_name等待接收变量名称
                else:
                    self.log.warning(
                        f"MSDP状态机错误: 在状态wait_var时收到数据不是MSDP_VAR, 而是{str(byte)}"
                    )
            elif state_machine == "wait_var_name":
                if byte == MSDP_VAL:  # MSDP_VAL表示变量名结束，下一个是value了
                    val_in_array.clear()
                    val_in_table.clear()
                    val_in_text.clear()
                    current_var = var_name.decode(self.encoding)
                    msdp_data[current_var] = None
                    state_machine = "wait_var_value"
                elif byte in (
                    MSDP_ARRAY_OPEN,
                    MSDP_ARRAY_CLOSE,
                    MSDP_TABLE_OPEN,
                    MSDP_TABLE_CLOSE,
                ):  # 理论上不会是这个
                    self.log.warning(
                        f"MSDP状态机错误: 在状态wait_var_name时收到数据不是MSDP_VAL, 而是{byte}"
                    )
                    # 应该丢弃数据，直接返回 return
                else:
                    var_name.append(byte)
            elif state_machine == "wait_var_value":
                if byte == MSDP_ARRAY_OPEN:  # value是一个数组
                    state_machine = "wait_val_in_array"
                elif byte == MSDP_TABLE_OPEN:  # value是一个表，使用字典保存
                    state_machine = "wait_val_in_table"
                elif byte in (IAC, MSDP_VAR, MSDP_VAL):  # 正常数据 value 结束
                    current_val = val_in_text.decode(self.encoding)
                    msdp_data[current_var] = current_val  # type: ignore
                    self.log.debug(
                        f"收到文本形式的MSDP子协商数据： {current_var} = '{current_val}'"
                    )  # type: ignore
                    # 结束 value 的这个字节若是 MSDP_VAR，它本身就是**下一个**变量的
                    # 开始标记：直接转入收变量名状态，否则该标记被吞掉、后续变量全丢。
                    if byte == MSDP_VAR:
                        var_name.clear()
                        state_machine = "wait_var_name"
                    else:
                        state_machine = "wait_end"
                else:  # value是正常数据
                    val_in_text.append(byte)
            elif state_machine == "wait_end":
                # 一个 value 刚结束：等下一个 MSDP_VAR 开始新变量
                if byte == MSDP_VAR:
                    var_name.clear()
                    state_machine = "wait_var_name"
            elif state_machine == "wait_val_in_array":
                if byte == MSDP_ARRAY_CLOSE:
                    # 最后一个val 已结束
                    val_in_array.append(val_in_text.decode(self.encoding))
                    val_in_text.clear()
                    # 存副本：val_in_array 会被下一个变量的解析 clear()，共享会连带清空本值
                    msdp_data[current_var] = list(val_in_array)  # type: ignore
                    state_machine = "wait_end"
                    self.log.debug(
                        f"收到数组形式的MSDP子协商数据： {current_var} = '{val_in_array}'"
                    )  # type: ignore
                elif byte == MSDP_VAL:
                    if len(val_in_text) > 0:  # 一个VAL已完成，保存到array，后面还有val
                        val_in_array.append(val_in_text.decode(self.encoding))
                        val_in_text.clear()
                else:
                    val_in_text.append(byte)
            elif state_machine == "wait_val_in_table":
                if byte == MSDP_TABLE_CLOSE:
                    # 最后一组已结束
                    val_in_table[table_var_name.decode(self.encoding)] = (
                        table_var_value.decode(self.encoding)
                    )
                    # 存副本：val_in_table 会被下一个变量的解析 clear()，共享会连带清空本值
                    msdp_data[current_var] = dict(val_in_table)  # type: ignore
                    state_machine = "wait_end"
                    self.log.debug(
                        f"收到表格形式的MSDP子协商数据： {current_var} = '{val_in_table}'"
                    )  # type: ignore
                elif byte == MSDP_VAR:
                    if (
                        len(table_var_name) > 0
                    ):  # 上一个VAL已完成，保存到table，后面继续为VAR
                        val_in_table[table_var_name.decode(self.encoding)] = (
                            table_var_value.decode(self.encoding)
                        )
                        table_var_name.clear()
                        table_var_value.clear()
                    state_machine_table = "wait_table_var"
                elif byte == MSDP_VAL:
                    state_machine_table = "wait_table_val"
                else:
                    if state_machine_table == "wait_table_var":
                        table_var_name.append(byte)
                    elif state_machine_table == "wait_table_val":
                        table_var_value.append(byte)
                    else:
                        self.log.warning(
                            f"MSDP状态机错误: 在状态wait_val_in_table时状态不正确，为{state_machine_table}，收到数据是{byte}"
                        )

        # 最后一个 value 的结束标记就是子协商的结束（IAC SE），循环看不到它：
        # 循环结束后把仍挂在状态机里的文本值收尾，否则最后一个变量会丢值。
        if state_machine == "wait_var_value" and current_var is not None:
            current_val = val_in_text.decode(self.encoding)
            msdp_data[current_var] = current_val
            self.log.debug(
                f"收到文本形式的MSDP子协商数据： {current_var} = '{current_val}'"
            )

        # 更新MSDP_支持的数据到服务器
        self.msdp.update(msdp_data)
        self.log.debug(
            f"MSDP服务器状态子协商处理完毕，共收到{len(msdp_data.keys())}组VAR/VAL数据."
        )
        # 一条子协商 = 一个组合对象 = 一次回调（不再逐个 VAR 回调）
        if msdp_data:
            self.session.onServerMSDP(msdp_data)

    def handle_mssp(self, cmd):
        """
        处理MUD服务器状态协议, MSSP的协商 https://tintin.mudhalla.net/protocols/mssp/
        server - IAC WILL MSSP
        client - IAC DO MSSP
        server - IAC SB MSSP MSSP_VAR "PLAYERS" MSSP_VAL "52" MSSP_VAR "UPTIME" MSSP_VAL "1234567890" IAC SE
        """
        nohandle = False
        if cmd == WILL:
            # 1. 回复同意MSSP协商
            if self.context.server.MSSP:
                self.write(IAC + DO + MSSP)
                self._mtts_index = 0
                self.log.debug("发送选项协商, 同意MSSP协商 IAC DO MSSP.等待子协商")
            else:
                self.write(IAC + DONT + MSSP)
                self.log.debug("发送选项协商, 不同意MSSP协商 IAC DONT MSSP.等待子协商")
        elif cmd == WONT:
            nohandle = True
        elif cmd == DO:
            nohandle = True
        elif cmd == DONT:
            nohandle = True
        else:
            nohandle = True

        if nohandle:
            self.log.warning(
                f"收到服务器的未处理的MSSP协商: IAC {name_command(cmd)} MSSP"
            )

    def handle_mssp_sb(self, data):
        """
        处理MSSP的子协商
        server - IAC SB MSSP MSSP_VAR "PLAYERS" MSSP_VAL "52" MSSP_VAR "UPTIME" MSSP_VAL "1234567890" IAC SE
        # 以下为必须的状态信息
        NAME               Name of the MUD.
        PLAYERS            Current number of logged in players.
        UPTIME             Unix time value of the startup time of the MUD.
        详细状态信息的定义，参见 https://tintin.mudhalla.net/protocols/mssp/
        """

        def add_svr_status(var: bytearray, val: bytearray):
            if len(var) > 0:
                var_str = var.decode(self.encoding)
                val_str = val.decode(self.encoding)
                svrStatus[var_str] = val_str
                self.log.debug(f"收到服务器状态(来自MSSP子协商): {var_str} = {val_str}")

        svrStatus = dict()  # 使用字典保存服务器发来的状态信息

        # 服务器子协商长度不确定，中间包含若干个VAR（VARIABLE，变量名）以及对应数目的VAL（VALUE，变量值）
        # 变量名和变量值都使用字符串表示
        # 子协商总长度-5为子协商的状态内容，子协商前3个字节为IAC SB MSSP，后2个字节为IAC SE
        var, val = bytearray(), bytearray()
        next_bytes = "type"
        for idx in range(3, len(data) - 2):
            byte = data[idx]
            if byte == MSSP_VAR:
                # 表示前一组VAR, VAL已收到
                add_svr_status(var, val)
                # 重置var,val变量，以便收取后一个
                var.clear()
                val.clear()
                next_bytes = "var"
            elif byte == MSSP_VAL:
                next_bytes = "val"
            else:
                if next_bytes == "var":
                    var.append(byte)
                elif next_bytes == "val":
                    val.append(byte)
                else:
                    self.log.warning("在MSSP子协商中收到非正常序列!!")

        # 数据处理完之后，结束的IAC SE之前，最后一组VAR/VAL还需添加进取
        add_svr_status(var, val)
        # 更新状态到服务器
        self.mssp.update(svrStatus)
        self.log.debug(
            f"MSSP服务器状态子协商处理完毕，共收到{len(svrStatus.keys())}组VAR/VAL数据."
        )
        # 一条子协商 = 一个组合对象 = 一次回调（不再逐个 VAR 回调）
        if svrStatus:
            self.session.onServerMSSP(svrStatus)

    def handle_mccp2(self, cmd):
        """
        处理MUD客户端压缩协议的协商V2 https://mudhalla.net/tintin/protocols/mccp/
        server - IAC WILL MCCP2
        client - IAC DO MCCP2
        server - IAC SB MCCP2 IAC SE   （此后服务器的一切数据都在压缩流内）
        """
        nohandle = False
        if cmd == WILL:
            # 1. 回复同意MCCP2与否
            if self.context.server.MCCP2:
                self.write(IAC + DO + MCCP2)
                self.log.debug("发送选项协商, 同意MCCP V2协商 IAC DO MCCP2")
            else:
                self.write(IAC + DONT + MCCP2)
                self.log.debug("发送选项协商, 不同意MCCP V2协商 IAC DONT MCCP2")

        elif cmd in (WONT, DONT):
            # 服务器要求结束（或不再需要）压缩
            self._stop_mccp2()
            self.log.debug(f"收到服务器的MCCP V2停压协商 IAC {name_command(cmd)} MCCP2, 已结束压缩流。")
        elif cmd == DO:
            nohandle = True
        else:
            nohandle = True

        if nohandle:
            self.log.warning(
                f"收到服务器的未处理的MCCP V2协商: IAC {name_command(cmd)} MCCP2"
            )

    def handle_mccp2_sb(self, data: bytes):
        """
        处理MCCP2的子协商：压缩启动标记。

        server - IAC SB MCCP2 IAC SE
        收到此标记后，服务器的一切数据（含telnet协商）都在zlib压缩流内。
        """
        if not self.context.server.MCCP2:
            self.log.warning("收到MCCP2压缩启动标记，但未启用MCCP2选项，予以忽略。")
            return

        if len(data) != 5 or data[3:-2] != b"":
            self.log.warning(f"收到不正确的MCCP2压缩启动标记: {data}，将不予处理。")
            return

        if self._decompressor is not None:
            self.log.warning("重复收到MCCP2压缩启动标记，将沿用已有的压缩流。")
            return

        self._decompressor = zlib.decompressobj()
        self._mccp2_active = True
        self.log.info("收到MCCP2压缩启动标记，已启用压缩流解压。")

    def handle_mccp3(self, cmd):
        """
        处理MUD客户端压缩协议的协商V3 https://mudhalla.net/tintin/protocols/mccp/
        server - IAC WILL MCCP3
        client - IAC DO MCCP3 IAC SB MCCP3 IAC SE   （此后客户端的一切发出数据都被压缩）
        server - IAC WONT MCCP3   （服务器要求结束压缩）
        """
        nohandle = False
        if cmd == WILL:
            # 1. 回复同意MCCP3与否
            if self.context.server.MCCP3:
                if self._mccp3_active:
                    self.log.warning("重复收到MCCP3协商，压缩流已启用，将不予处理。")
                else:
                    # 启动标记必须明文发送，其后的发送数据才进入压缩流
                    self.write(IAC + DO + MCCP3 + IAC + SB + MCCP3 + IAC + SE)
                    self.log.debug(
                        "发送选项协商, 同意MCCP V3协商 IAC DO MCCP3 IAC SB MCCP3 IAC SE"
                    )
                    self._compressor = zlib.compressobj()
                    self._mccp3_active = True
            else:
                self.write(IAC + DONT + MCCP3)
                self.log.debug("发送选项协商, 不同意MCCP V3协商 IAC DONT MCCP3")

        elif cmd == WONT:
            # 服务器要求结束压缩：先收尾压缩流，再明文回复
            # （仅在确实压缩过时才回复，避免与服务器来回震荡）
            ever_compressed = self._mccp3_active
            self._stop_mccp3()
            if ever_compressed:
                self.write(IAC + WONT + MCCP3)
            self.log.debug("收到服务器的MCCP V3停压协商 IAC WONT MCCP3, 已结束压缩流。")
        elif cmd == DONT:
            # 服务器不接受客户端压缩：停压即可（同上，仅在确实压缩过时回复）
            ever_compressed = self._mccp3_active
            self._stop_mccp3()
            if ever_compressed:
                self.write(IAC + WONT + MCCP3)
            self.log.debug("收到服务器的MCCP V3停压协商 IAC DONT MCCP3, 已结束压缩流。")
        elif cmd == DO:
            nohandle = True
        else:
            nohandle = True

        if nohandle:
            self.log.warning(
                f"收到服务器的未处理的MCCP V3协商: IAC {name_command(cmd)} MCCP3"
            )

    def handle_msp(self, cmd):
        """
        处理MUD音频协议的协商 http://www.zuggsoft.com/zmud/msp.htm
        server - IAC WILL MSP
        client - IAC DONT MSP
        当前不接收MUD音频协议(未实现）
        """
        nohandle = False
        if cmd == WILL:
            # 1. 回复不同意MSP协商
            if self.context.server.MSP:
                self.write(IAC + DO + MSP)
                self.log.debug("发送选项协商, 同意MSP协商 IAC DO MSP")
            else:
                self.write(IAC + DONT + MSP)
                self.log.debug("发送选项协商, 不同意MSP协商 IAC DONT MSP")

        elif cmd == WONT:
            nohandle = True
        elif cmd == DO:
            nohandle = True
        elif cmd == DONT:
            nohandle = True
        else:
            nohandle = True

        if nohandle:
            self.log.warning(
                f"收到服务器的未处理的MSP协商: IAC {name_command(cmd)} MSP"
            )

    def handle_mxp(self, cmd):
        """
        处理MUD扩展协议的协商 http://www.zuggsoft.com/zmud/mxp.htm
        server - IAC WILL MXP
        client - IAC DO MXP
        注：MXP的内容解析本期只做链接子集（见 core/links.py），
            完整的MXP支持计划见 docs/design/mxp-plan.md。
        """
        nohandle = False
        if cmd == WILL:
            if self.context.server.MXP:
                self.write(IAC + DO + MXP)
                self.log.debug("发送选项协商, 同意MXP协商 IAC DO MXP")
            else:
                self.write(IAC + DONT + MXP)
                self.log.debug("发送选项协商, 不同意MXP协商 IAC DONT MXP")

        elif cmd == WONT:
            nohandle = True
        elif cmd == DO:
            nohandle = True
        elif cmd == DONT:
            nohandle = True
        else:
            nohandle = True

        if nohandle:
            self.log.warning(
                f"收到服务器的未处理的MXP协商: IAC {name_command(cmd)} MXP"
            )

    def _handle_mxp_support_query(self, line: bytes) -> bool:
        """
        识别并应答 MXP 的 <SUPPORT> 查询。

        服务器用一行文本发起查询（北侠等服务器不走 telnet 子协商）：
            server - ESC [ 1 z < SUPPORT >                 （问：支持哪些标签）
            server - ESC [ 1 z < SUPPORT color.fore send > （问：逐个标签/参数）
        client - ESC [ 1 z < SUPPORTS +send +url +a >

        查询必须位于行首（前面只允许 MXP 行标签 ESC[#z）—— 正文里出现的同名
        文本不算查询。应答内容由 core/links.py 的能力表生成，**声明与实现同源**。

        :param line: 一整行服务器文本（不含换行）
        :return: True 表示该行是 MXP 协议对话（已应答，不进显示）
        """
        matched = _MXP_SUPPORT_QUERY_RE.search(line)
        if not matched:
            return False

        # 查询之前只允许 MXP 行标签，否则视为正文里的普通文本
        if not _MXP_LINE_TAG_RE.fullmatch(line[: matched.start()]):
            return False

        if not self.context.server.MXP:
            # 未启用MXP：维持既有行为，只回一个换行，不宣称支持任何标签
            self.write(b"\n")
            self.log.info(t("mxp.not.supported"))
            return True

        params = matched.group("args").decode(self.encoding, self.encoding_errors)
        response = build_mxp_supports(params).encode(self.encoding, self.encoding_errors)
        self.write(b"\x1b[1z<SUPPORTS" + response + b">\n")
        self.log.info(t("mxp.supported"))
        return True

class Socks5ProxyError(Exception):
    """
    SOCKS5代理异常基类
    """
    ERR_INVALID_PROXY_FORMAT = 1001
    ERR_AUTH_REQUIRED_NO_CREDENTIALS = 1002
    ERR_AUTH_FAILED = 1003
    ERR_SERVER_UNKNOWN_ERROR = 1004
    
    ERR_SERVER_GENERAL_FAILURE = 1
    ERR_SERVER_CONNECTION_NOT_ALLOWED = 2
    ERR_SERVER_NETWORK_UNREACHABLE = 3
    ERR_SERVER_HOST_UNREACHABLE = 4
    ERR_SERVER_CONNECTION_REFUSED = 5
    ERR_SERVER_TTL_EXPIRED = 6
    ERR_SERVER_COMMAND_NOT_SUPPORTED = 7
    ERR_SERVER_ADDRESS_TYPE_NOT_SUPPORTED = 8
    
    ERROR_MESSAGES = {
        ERR_INVALID_PROXY_FORMAT: "无效的SOCKS5代理格式: {proxy}",
        ERR_AUTH_REQUIRED_NO_CREDENTIALS: "服务器要求用户名密码认证，但未提供认证信息",
        ERR_AUTH_FAILED: "SOCKS5代理用户名密码认证失败",
        ERR_SERVER_UNKNOWN_ERROR: "未知错误 (状态码: {status_code})",
        ERR_SERVER_GENERAL_FAILURE: "SOCKS服务出现错误",
        ERR_SERVER_CONNECTION_NOT_ALLOWED: "不允许的连接",
        ERR_SERVER_NETWORK_UNREACHABLE: "找不到网络",
        ERR_SERVER_HOST_UNREACHABLE: "找不到主机",
        ERR_SERVER_CONNECTION_REFUSED: "连接被拒绝",
        ERR_SERVER_TTL_EXPIRED: "TTL超时",
        ERR_SERVER_COMMAND_NOT_SUPPORTED: "不支持的CMD",
        ERR_SERVER_ADDRESS_TYPE_NOT_SUPPORTED: "不支持的ATYP",
    }
    
    def __init__(self, error_code: int, **kwargs):
        self.error_code = error_code
        self.kwargs = kwargs
        message = self.ERROR_MESSAGES.get(error_code, "未知错误代码: {error_code}").format(
            error_code=error_code, **kwargs
        )
        super().__init__(message)


class Socks5Proxy:
    """
    SOCKS5 代理类
    """
    def __init__(self, proxy: str, *args, **kwargs):
        """
        初始化 SOCKS5 代理
        :param proxy: 代理地址，格式为 "socks5://host:port" 或 "socks5://user:password@host:port"
        """
        
        pattern = r'^socks5://(?:(.+?):(.+?)@)?(.+?):(\d+)$'
        match = re.match(pattern, proxy)
        
        if not match:
            raise Socks5ProxyError(Socks5ProxyError.ERR_INVALID_PROXY_FORMAT, proxy=proxy)
        
        username, password, host, port = match.groups()
        
        self.proxy_host = host
        self.proxy_port = int(port)
        self.requires_auth = username is not None and password is not None
        self.username: Optional[str] = username if self.requires_auth else None
        self.password: Optional[str] = password if self.requires_auth else None

    def connect(self, host: str, port: int) -> Tuple[socket, Tuple[str, int]]:
        """
        首先连接代理并执行认证，认证成功后通过Socks5代理连接到目标主机
        :param host: 目标主机地址
        :param port: 目标主机端口
        :return: 一个元组，包含连接到目标主机的socket对象和socks5代理返回的使用的地址/IP和端口
        """
        s = socket()
        s.connect((self.proxy_host, self.proxy_port))

        # 1. 协商认证模式
        s.send(bytes([5,2,0,2]))
        resp1 = s.recv(2)
        if resp1[1] == 0:
            pass
        elif resp1[1] == 2:
            if not self.requires_auth:
                raise Socks5ProxyError(Socks5ProxyError.ERR_AUTH_REQUIRED_NO_CREDENTIALS)
            
            username = self.username or ""
            password = self.password or ""

            auth_data = bytearray([1])
            auth_data.append(len(username))
            auth_data.extend(username.encode("utf-8"))
            auth_data.append(len(password))
            auth_data.extend(password.encode("utf-8"))
            s.send(auth_data)
            
            auth_resp = s.recv(2)
            if auth_resp[1] != 0:
                raise Socks5ProxyError(Socks5ProxyError.ERR_AUTH_FAILED)

        data = bytearray([5,1,0])
        data.extend(self.get_hostport_bytes(host, port))
        s.send(data)

        response = s.recv(4)
        
        status_code = response[1]
        if status_code == 0:
            pass
        elif status_code in Socks5ProxyError.ERROR_MESSAGES.keys():
            raise Socks5ProxyError(status_code)
        else:
            raise Socks5ProxyError(Socks5ProxyError.ERR_SERVER_UNKNOWN_ERROR, status_code=status_code)

        if response[3] == 1:
            # ipv4
            ip_port = s.recv(6)
            ipaddr  = str(ip_address(ip_port[:-2]))
            port    = int.from_bytes(ip_port[-2:], byteorder='big')
        elif response[3] == 4:
            # ipv6
            ip_port = s.recv(18)
            ipaddr  = str(ip_address(ip_port[:-2]))
            port    = int.from_bytes(ip_port[-2:], byteorder='big')
        elif response[3] == 3:
            # host
            host_len = int.from_bytes(s.recv(1), byteorder='big')
            ipaddr   = s.recv(host_len).decode('utf-8')
            port    = int.from_bytes(s.recv(2), byteorder='big')
        else:
            raise Socks5ProxyError(
                Socks5ProxyError.ERR_SERVER_ADDRESS_TYPE_NOT_SUPPORTED
            )

        return s, (ipaddr, port)

    def get_hostport_bytes(self, host: str, port: int) -> bytearray:
        data = bytearray()
        try:
            addr = IPv4Address(host)
            data.append(1)
            data.extend(addr.packed)
        except AddressValueError:
            try:
                addr = IPv6Address(host)
                data.append(4)
                data.extend(addr.packed)
            except AddressValueError:
                data.append(3)
                data.extend(len(host).to_bytes(1, byteorder='big'))
                data.extend(host.encode("utf-8"))

        data.extend(int.to_bytes(port, 2, byteorder='big'))
        return data


class AsyncSocks5MudClientProtocol(MudClientProtocol):
    """
    异步SOCKS5代理握手协议。

    该协议先与SOCKS5代理服务器完成协商/认证/CONNECT，成功后再切换到
    MudClientProtocol 的TELNET/MUD协议处理。
    """

    _SOCKS5_VERSION = 5
    _SOCKS5_CMD_CONNECT = 1
    _SOCKS5_RSV = 0
    _SOCKS5_ATYP_IPV4 = 1
    _SOCKS5_ATYP_DOMAIN = 3
    _SOCKS5_ATYP_IPV6 = 4
    _SOCKS5_AUTH_NO_AUTH = 0
    _SOCKS5_AUTH_USERNAME_PASSWORD = 2
    _SOCKS5_AUTH_VERSION = 1

    def __init__(
        self,
        session,
        context: SessionContext,
        target_host: str,
        target_port: int,
        proxy: str,
        *args,
        **kwargs,
    ) -> None:
        super().__init__(session, context, *args, **kwargs)

        self._proxy = Socks5Proxy(proxy)
        self._target_host = target_host
        self._target_port = target_port

        self._proxy_buffer = bytearray()
        self._proxy_state = "wait_method_select"
        self._proxy_reply_atyp: Optional[int] = None
        self._proxy_domain_len = 0
        self._proxy_error: Optional[Exception] = None
        self._proxy_timeout = kwargs.get("socks5_timeout", 3)
        self._proxy_timeout_handle = None

        self.socks5_handshake_pending = True

    def connection_made(self, transport: BaseTransport) -> None:
        # 这里**不能**用 isinstance(transport, asyncio.Transport) 校验：
        # uvloop 的传输对象是 Cython 类 uvloop.loop.TCPTransport，既不继承
        # asyncio.Transport 也不继承 asyncio.BaseTransport，只满足鸭子类型 ——
        # 用名义类断言会在代理连接时直接抛 AssertionError（且发生在 uvloop 的
        # 回调里，报成 "Exception in callback UVTransport._call_connection_made"）。
        # 父类 MudClientProtocol.connection_made 用的就是鸭子类型断言，保持一致。
        assert isinstance(transport, DuckTransport)
        self._transport = transport

        # 发送方法协商：声明支持无认证和用户名密码认证
        self._transport_write(
            bytes(
                [
                    self._SOCKS5_VERSION,
                    2,
                    self._SOCKS5_AUTH_NO_AUTH,
                    self._SOCKS5_AUTH_USERNAME_PASSWORD,
                ]
            )
        )
        self._refresh_timeout()

    def connection_lost(self, exc) -> None:
        self._cancel_timeout()

        if not self.socks5_handshake_pending:
            super().connection_lost(exc)
            return

        self._connected = False

        proxy_exc = exc or self._proxy_error
        if proxy_exc is None:
            self.session.onServerEOF()
        else:
            self.session.set_exception(proxy_exc)


        if self._transport:
            if not self._transport.is_closing():
                self._transport.close()
            self._transport = None

        if self.on_connection_lost and callable(self.on_connection_lost):
            self.on_connection_lost(self)

    def data_received(self, data: bytes) -> None:
        if not self.socks5_handshake_pending:
            super().data_received(data)
            return

        # SOCKS5 握手阶段数据统一进入缓冲，按状态机解析
        self._proxy_buffer.extend(data)
        self._refresh_timeout()

        try:
            while self.socks5_handshake_pending:
                if self._proxy_state == "wait_method_select":
                    response = self._read_exact(2)
                    if response is None:
                        break
                    self._handle_method_select_response(response)

                elif self._proxy_state == "wait_auth_response":
                    response = self._read_exact(2)
                    if response is None:
                        break
                    self._handle_auth_response(response)

                elif self._proxy_state == "wait_connect_response_head":
                    response = self._read_exact(4)
                    if response is None:
                        break
                    self._handle_connect_response_head(response)

                elif self._proxy_state == "wait_connect_response_domain_len":
                    response = self._read_exact(1)
                    if response is None:
                        break
                    self._proxy_domain_len = response[0]
                    self._proxy_state = "wait_connect_response_addr"

                elif self._proxy_state == "wait_connect_response_addr":
                    if self._proxy_reply_atyp == self._SOCKS5_ATYP_IPV4:
                        need = 6
                    elif self._proxy_reply_atyp == self._SOCKS5_ATYP_IPV6:
                        need = 18
                    elif self._proxy_reply_atyp == self._SOCKS5_ATYP_DOMAIN:
                        need = self._proxy_domain_len + 2
                    else:
                        raise Socks5ProxyError(
                            Socks5ProxyError.ERR_SERVER_ADDRESS_TYPE_NOT_SUPPORTED
                        )

                    response = self._read_exact(need)
                    if response is None:
                        break
                    self._handle_connect_response_addr(response)

                else:
                    raise RuntimeError(
                        t("socks5.unknown.state", state = self._proxy_state)
                    )

            if not self.socks5_handshake_pending and self._proxy_buffer:
                payload = bytes(self._proxy_buffer)
                self._proxy_buffer.clear()
                # 握手结束后，遗留数据交给MUD协议处理
                super().data_received(payload)

        except Exception as ex:
            self._abort_proxy(ex)

    def _read_exact(self, size: int) -> Optional[bytes]:
        if len(self._proxy_buffer) < size:
            return None

        data = bytes(self._proxy_buffer[:size])
        del self._proxy_buffer[:size]
        return data

    def _handle_method_select_response(self, response: bytes) -> None:
        # 代理端选择了认证方式
        if response[0] != self._SOCKS5_VERSION:
            raise Socks5ProxyError(
                Socks5ProxyError.ERR_SERVER_UNKNOWN_ERROR,
                status_code=response[0],
            )

        method = response[1]
        if method == self._SOCKS5_AUTH_NO_AUTH:
            # 无认证直接发起 CONNECT
            self._send_connect_request()
            self._proxy_state = "wait_connect_response_head"
            return

        if method == self._SOCKS5_AUTH_USERNAME_PASSWORD:
            if not self._proxy.requires_auth:
                raise Socks5ProxyError(
                    Socks5ProxyError.ERR_AUTH_REQUIRED_NO_CREDENTIALS
                )
            # 用户名密码认证
            self._send_auth_request()
            self._proxy_state = "wait_auth_response"
            return

        raise Socks5ProxyError(Socks5ProxyError.ERR_AUTH_REQUIRED_NO_CREDENTIALS)

    def _send_auth_request(self) -> None:
        # 构造 RFC1929 用户名密码认证请求
        username = self._proxy.username or ""
        password = self._proxy.password or ""

        auth_data = bytearray([self._SOCKS5_AUTH_VERSION])
        auth_data.append(len(username))
        auth_data.extend(username.encode("utf-8"))
        auth_data.append(len(password))
        auth_data.extend(password.encode("utf-8"))

        self._transport_write(bytes(auth_data))

    def _handle_auth_response(self, response: bytes) -> None:
        # 认证失败直接终止
        if response[1] != 0:
            raise Socks5ProxyError(Socks5ProxyError.ERR_AUTH_FAILED)

        self._send_connect_request()
        self._proxy_state = "wait_connect_response_head"

    def _send_connect_request(self) -> None:
        # 发送 CONNECT 请求
        request = bytearray(
            [
                self._SOCKS5_VERSION,
                self._SOCKS5_CMD_CONNECT,
                self._SOCKS5_RSV,
            ]
        )
        request.extend(self._proxy.get_hostport_bytes(self._target_host, self._target_port))
        self._transport_write(bytes(request))

    def _handle_connect_response_head(self, response: bytes) -> None:
        # 解析 CONNECT 响应头
        if response[0] != self._SOCKS5_VERSION:
            raise Socks5ProxyError(
                Socks5ProxyError.ERR_SERVER_UNKNOWN_ERROR,
                status_code=response[0],
            )

        status_code = response[1]
        if status_code != 0:
            if status_code in (
                Socks5ProxyError.ERR_SERVER_GENERAL_FAILURE,
                Socks5ProxyError.ERR_SERVER_CONNECTION_NOT_ALLOWED,
                Socks5ProxyError.ERR_SERVER_NETWORK_UNREACHABLE,
                Socks5ProxyError.ERR_SERVER_HOST_UNREACHABLE,
                Socks5ProxyError.ERR_SERVER_CONNECTION_REFUSED,
                Socks5ProxyError.ERR_SERVER_TTL_EXPIRED,
                Socks5ProxyError.ERR_SERVER_COMMAND_NOT_SUPPORTED,
                Socks5ProxyError.ERR_SERVER_ADDRESS_TYPE_NOT_SUPPORTED,
            ):
                raise Socks5ProxyError(status_code)

            raise Socks5ProxyError(
                Socks5ProxyError.ERR_SERVER_UNKNOWN_ERROR,
                status_code=status_code,
            )

        self._proxy_reply_atyp = response[3]
        if self._proxy_reply_atyp == self._SOCKS5_ATYP_DOMAIN:
            self._proxy_state = "wait_connect_response_domain_len"
        else:
            self._proxy_state = "wait_connect_response_addr"

    def _handle_connect_response_addr(self, response: bytes) -> None:
        # 读取代理返回的绑定地址与端口
        if self._proxy_reply_atyp == self._SOCKS5_ATYP_IPV4:
            proxy_host = str(ip_address(response[:4]))
            proxy_port = int.from_bytes(response[4:6], byteorder="big")
        elif self._proxy_reply_atyp == self._SOCKS5_ATYP_IPV6:
            proxy_host = str(ip_address(response[:16]))
            proxy_port = int.from_bytes(response[16:18], byteorder="big")
        else:
            proxy_host = response[: self._proxy_domain_len].decode("utf-8")
            proxy_port = int.from_bytes(response[-2:], byteorder="big")

        self._extra["socks5_proxy"] = (self._proxy.proxy_host, self._proxy.proxy_port)
        self._extra["socks5_bind"] = (proxy_host, proxy_port)
        self._extra["socks5_target"] = (self._target_host, self._target_port)

        self.socks5_handshake_pending = False
        self._proxy_state = "connected"
        self._cancel_timeout()

        if self._transport is None:
            raise ConnectionError(
                t("socks5.transport.closed.before.host.connected")
            )

        self.session._transport = self._transport
        self.session._protocol = self
        self.session._state = "RUNNING"

        super().connection_made(cast(BaseTransport, self._transport))
        self.session.info(t("socks5.connected", host = proxy_host, port = proxy_port))
        self.session.onConnected()

    def _transport_write(self, data: bytes) -> None:
        if self._transport is None:
            raise ConnectionError(t("socks5.transport.not.ready"))

        transport = cast(BaseTransport, self._transport)
        transport.write(data)

    def _abort_proxy(self, ex: Exception) -> None:
        self._proxy_error = ex
        self._cancel_timeout()
        # 失败时记录原因并关闭连接
        self.log.warning(t("socks5.handshake.failed", ex = ex))
        if self._transport:
            self._transport.close()

    def _refresh_timeout(self) -> None:
        if self.socks5_handshake_pending:
            self._cancel_timeout()
            self._proxy_timeout_handle = self.session.loop.call_later(
                self._proxy_timeout, self._on_proxy_timeout
            )

    def _cancel_timeout(self) -> None:
        if self._proxy_timeout_handle:
            self._proxy_timeout_handle.cancel()
            self._proxy_timeout_handle = None

    def _on_proxy_timeout(self) -> None:
        if not self.socks5_handshake_pending:
            return

        self._abort_proxy(
            TimeoutError(
                t(
                    "socks5.handshake.timeout",
                    timeout = self._proxy_timeout,
                    state = self._proxy_state,
                )
            )
        )


        
