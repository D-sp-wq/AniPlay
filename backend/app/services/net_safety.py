"""防止服务器被当成跳板：用户提交的地址不能指向本机或局域网里的其他服务（SSRF）。

只检查地址本身（IP 字面量和常见内网域名），不做 DNS 解析：
国内 DNS 污染可能把正常的资源站解析成怪地址，解析后再拦会误伤。
"""

import ipaddress
import re
import socket
from urllib.parse import urlsplit

_BLOCKED_SUFFIXES = (".local", ".lan", ".internal", ".home", ".localdomain")


class UnsafeUrl(ValueError):
    """地址不允许访问，message 可直接显示给用户。"""


def _check_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped  # ::ffff:127.0.0.1
        elif ip in ipaddress.ip_network("64:ff9b::/96"):  # NAT64：后 32 位是 IPv4
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        elif ip.sixtofour is not None:
            ip = ip.sixtofour  # 2002::/16
    if not ip.is_global:
        raise UnsafeUrl("不能访问本机或局域网内的地址")


def ensure_public_http_url(url: str) -> str:
    """只放行指向公网的 http(s) 地址，否则抛 UnsafeUrl。返回去掉首尾空格的地址。"""
    url = url.strip()
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError as exc:
        raise UnsafeUrl("地址格式不正确") from exc
    if parts.scheme.lower() not in ("http", "https"):
        raise UnsafeUrl("只支持 http / https 开头的种子地址")
    # 按 HTTP 客户端真正会连接的写法检查：全角/中文句号（127。0.0.1）会被转成普通的点
    try:
        host = host.strip().encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise UnsafeUrl("地址格式不正确") from exc
    host = host.lower().rstrip(".")  # “localhost.” 和 “localhost” 是同一个地方
    if not host:
        raise UnsafeUrl("种子地址里没有主机名")
    labels = host.split(".")
    if (
        "localhost" in labels
        or host.endswith(_BLOCKED_SUFFIXES)
        or ("." not in host and ":" not in host)
    ):
        raise UnsafeUrl("不能访问本机或局域网内的地址")
    try:
        _check_ip(ipaddress.ip_address(host))
        return url
    except UnsafeUrl:
        raise
    except ValueError:
        pass
    # 127.1 / 0x7f.1 / 2130706433 这类“缩写”写法：系统解析时会变成真正的 IPv4，按解析后的结果检查
    if all(re.fullmatch(r"(?:0x[0-9a-f]*|\d+)", label) for label in labels):
        try:
            _check_ip(ipaddress.IPv4Address(socket.inet_aton(host)))
        except OSError as exc:
            raise UnsafeUrl("地址格式不正确") from exc
    return url  # 普通域名
