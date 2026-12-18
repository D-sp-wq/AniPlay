"""防止服务器被当成跳板：用户提交的地址不能指向本机或局域网里的其他服务（SSRF）。

只检查地址本身（IP 字面量和常见内网域名），不做 DNS 解析：
国内 DNS 污染可能把正常的资源站解析成怪地址，解析后再拦会误伤。
"""

import ipaddress
from urllib.parse import urlsplit

_BLOCKED_SUFFIXES = (".local", ".lan", ".internal", ".home", ".localdomain")


class UnsafeUrl(ValueError):
    """地址不允许访问，message 可直接显示给用户。"""


def ensure_public_http_url(url: str) -> str:
    """只放行指向公网的 http(s) 地址，否则抛 UnsafeUrl。返回去掉首尾空格的地址。"""
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https"):
        raise UnsafeUrl("只支持 http / https 开头的种子地址")
    host = (parts.hostname or "").strip().lower()
    if not host:
        raise UnsafeUrl("种子地址里没有主机名")
    if host == "localhost" or host.endswith(_BLOCKED_SUFFIXES) or "." not in host and ":" not in host:
        raise UnsafeUrl("不能访问本机或局域网内的地址")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return url  # 普通域名
    if not ip.is_global:
        raise UnsafeUrl("不能访问本机或局域网内的地址")
    return url
