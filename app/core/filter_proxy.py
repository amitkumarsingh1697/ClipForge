"""The way out for programs that open connections themselves (yt-dlp, ffmpeg) with an address that a customer typed.

A small HTTP proxy on this computer, for as long as one job runs. It looks at every connection the way
`outbound.safe_fetch` does: only the web's ports, and only addresses on the public internet, also after a redirect.
"""
from __future__ import annotations

import select
import socket
import socketserver
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlsplit

from app.core import outbound

IDLE_S = 60
HEAD = 64 * 1024


def _connect(host: str, port: int) -> socket.socket:
    addresses = outbound.public_addresses(host, port)
    return socket.create_connection((addresses[0], port), timeout=20)


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(IDLE_S)
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                piece = self.request.recv(HEAD)
                if not piece or len(head) > HEAD:
                    return
                head += piece
            first, _, rest = head.partition(b"\r\n")
            method, target, version = first.decode("latin-1").split(" ")
            if method == "CONNECT":
                host, _, port = target.rpartition(":")
                host = host.strip("[]")
            else:
                url = urlsplit(target)
                if url.scheme != "http" or not url.hostname:
                    raise ValueError(target)
                host, port = url.hostname, url.port or 80
            port = int(port)
        except (ValueError, OSError):
            return self._answer("400 Bad Request")
        try:
            there = _connect(host, port)
        except outbound.NotPublic:
            return self._answer("403 Forbidden")
        except (OSError, outbound.httpcore.ConnectError):
            return self._answer("502 Bad Gateway")
        with there:
            if method == "CONNECT":
                self._answer("200 Connection established")
                there.sendall(head.partition(b"\r\n\r\n")[2])
            else:  # one request for each connection, because the next one could be for another host
                path = (url.path or "/") + (f"?{url.query}" if url.query else "")
                headers, _, body = rest.partition(b"\r\n\r\n")
                kept = [h for h in headers.split(b"\r\n")
                        if h.split(b":")[0].strip().lower() not in (b"connection", b"proxy-connection", b"proxy-authorization")]
                there.sendall(b"\r\n".join([f"{method} {path} {version}".encode("latin-1"), *kept, b"Connection: close"])
                              + b"\r\n\r\n" + body)
            self._pass_on(there)

    def _answer(self, status: str) -> None:
        try:
            self.request.sendall(f"HTTP/1.1 {status}\r\n\r\n".encode())
        except OSError:
            pass

    def _pass_on(self, there: socket.socket) -> None:
        other = {self.request: there, there: self.request}
        try:
            while ready := select.select(list(other), [], [], IDLE_S)[0]:
                for end in ready:
                    data = end.recv(HEAD)
                    if not data:
                        return
                    other[end].sendall(data)
        except OSError:
            pass


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    block_on_close = False
    request_queue_size = 64

    def handle_error(self, request, client_address) -> None:
        pass


@contextmanager
def running() -> Iterator[str]:
    """The proxy's address."""
    with _Server(("127.0.0.1", 0), _Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
