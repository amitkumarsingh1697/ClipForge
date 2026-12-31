"""Fetching an address that a customer typed, without letting it reach our own network.

The check happens where the connection is made: the name is resolved, every address must be public, and the connection
goes to exactly that address. So it also covers redirects, and a name that answers differently the second time.

Programs that open connections themselves (yt-dlp, ffmpeg) go through app/core/filter_proxy.py, which asks here too.
"""
from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterable

import httpcore
import httpx

from app.core.errors import ApiError

PORTS = {80, 443}
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class NotPublic(httpcore.ConnectError):
    pass


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.partition("%")[0])
    if ip.version == 6:
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if ip in _NAT64:
            inner = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        if inner:  # an IPv4 address in disguise
            return is_public(str(inner))
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def public_addresses(host: str, port: int) -> list[str]:
    """Where this name leads, IPv4 first. Raises NotPublic unless every address is public."""
    if port not in PORTS:
        raise NotPublic("only the normal web ports are allowed")
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError) as e:
        raise httpcore.ConnectError(str(e)) from e
    if not found or not all(is_public(a) for a in found):
        raise NotPublic("this address is not on the public internet")
    return sorted(found, key=lambda a: ":" in a)


class _PublicOnly(httpcore.SyncBackend):
    def connect_tcp(self, host: str, port: int, timeout: float | None = None, local_address: str | None = None,
                    socket_options: Iterable | None = None) -> httpcore.NetworkStream:
        found = public_addresses(host, port)
        # TLS still checks the certificate against the name, because httpcore passes that separately
        return super().connect_tcp(found[0], port, timeout, local_address,
                                   socket_options)


def _client(timeout: float) -> httpx.Client:
    transport = httpx.HTTPTransport(trust_env=False)
    transport._pool = httpcore.ConnectionPool(ssl_context=httpx.create_ssl_context(trust_env=False),
                                              network_backend=_PublicOnly())
    return httpx.Client(transport=transport, timeout=timeout, follow_redirects=True, max_redirects=5, trust_env=False)


def safe_fetch(url: str, max_bytes: int, timeout: float = 15) -> tuple[bytes, str]:
    """(content, content type) of a public http(s) address."""
    refused = ApiError(422, "address_refused", "This address can't be used. It must be a public web page or file.")
    try:
        with _client(timeout) as c, c.stream("GET", url) as r:
            r.raise_for_status()
            body = bytearray()
            for chunk in r.iter_bytes():
                body += chunk
                if len(body) > max_bytes:
                    raise ApiError(422, "too_large", f"This file is larger than {max_bytes // (1024 * 1024) or 1} MB.")
            return bytes(body), r.headers.get("content-type", "").partition(";")[0].strip().lower()
    except httpx.ConnectError as e:
        if isinstance(e.__cause__, NotPublic):
            raise refused from None
        raise ApiError(502, "upstream_failed", "This address could not be reached.") from None
    except (httpx.UnsupportedProtocol, httpx.InvalidURL):
        raise refused from None
    except httpx.HTTPError:
        raise ApiError(502, "upstream_failed", "This address could not be reached.") from None
