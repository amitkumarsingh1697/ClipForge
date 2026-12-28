"""F-7: an address typed by a customer can't reach our own network, directly or after a redirect."""
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.core import outbound
from app.core.errors import ApiError


@pytest.mark.parametrize("ip,public", [
    ("8.8.8.8", True), ("2606:4700::1111", True), ("127.0.0.1", False), ("10.1.2.3", False), ("172.16.0.1", False),
    ("192.168.1.1", False), ("169.254.169.254", False), ("100.64.0.1", False), ("0.0.0.0", False), ("224.0.0.1", False),
    ("255.255.255.255", False), ("::1", False), ("::", False), ("fe80::1%eth0", False), ("fd00::1", False),
    ("::ffff:127.0.0.1", False), ("::ffff:8.8.8.8", True), ("64:ff9b::a00:1", False), ("2002:7f00:1::", False)])
def test_which_addresses_are_public(ip, public):
    assert outbound.is_public(ip) is public


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost/", "http://2130706433/", "http://0x7f.1/", "http://[::1]/", "http://[::ffff:10.0.0.1]/",
    "http://169.254.169.254/latest/meta-data/", "https://10.0.0.1/", "http://8.8.8.8:22/", "file:///etc/passwd",
    "gopher://8.8.8.8/", "ftp://8.8.8.8/", "/etc/passwd"])
def test_internal_and_odd_addresses_are_refused(url):
    with pytest.raises(ApiError) as e:
        outbound.safe_fetch(url, 1000)
    assert e.value.code == "address_refused"


@pytest.fixture
def internet(monkeypatch):
    """A web server on this computer that plays a public site: good.test is "public", every other name is not."""
    hits = []

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append((self.headers["Host"], self.path))
            if self.path.startswith("/to/"):
                self.send_response(302)
                self.send_header("Location", self.path[4:])
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "Text/Plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"x" * 100)

        def log_message(self, *a):
            pass
    server = HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_port
    answers = {"good.test": ["203.0.113.7"], "mixed.test": ["203.0.113.7", "10.0.0.1"], "evil.test": ["10.0.0.1"]}
    real = socket.getaddrinfo

    def lookup(host, p, *a, **k):
        found = answers[host].pop(0) if isinstance(answers.get(host), list) and host == "rebind.test" else answers.get(host)
        if found is None:
            return real(host, p, *a, **k)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (x, p)) for x in ([found] if isinstance(found, str) else found)]
    monkeypatch.setattr(outbound.socket, "getaddrinfo", lookup)
    monkeypatch.setattr(outbound, "is_public", lambda a, real=outbound.is_public: a == "203.0.113.7" or real(a))
    dialled, connect = [], outbound.httpcore.SyncBackend.connect_tcp

    def dial(self, host, p, *a, **k):
        dialled.append(host)
        return connect(self, "127.0.0.1", port, *a, **k)
    monkeypatch.setattr(outbound.httpcore.SyncBackend, "connect_tcp", dial)
    yield type("Net", (), {"hits": hits, "dialled": dialled, "answers": answers})
    server.shutdown()


def test_a_public_page(internet):
    assert outbound.safe_fetch("http://good.test/a", 1000) == (b"x" * 100, "text/plain")
    assert internet.dialled == ["203.0.113.7"]  # the address that was checked, not the name again


@pytest.mark.parametrize("target", ["http://evil.test/", "http://127.0.0.1/", "http://169.254.169.254/", "http://mixed.test/",
                                    "http://good.test:8080/", "file:///etc/passwd"])
def test_a_redirect_inside_is_refused(internet, target):
    with pytest.raises(ApiError) as e:
        outbound.safe_fetch(f"http://good.test/to/{target}", 1000)
    assert e.value.code == "address_refused" and len(internet.hits) == 1


def test_a_name_that_changes_its_answer(internet):
    internet.answers["rebind.test"] = ["203.0.113.7", "127.0.0.1"]
    outbound.safe_fetch("http://rebind.test/", 1000)
    with pytest.raises(ApiError):
        outbound.safe_fetch("http://rebind.test/", 1000)
    assert internet.dialled == ["203.0.113.7"]


def test_limits(internet):
    with pytest.raises(ApiError) as e:
        outbound.safe_fetch("http://good.test/", 99)
    assert e.value.code == "too_large"
    with pytest.raises(ApiError) as e:
        outbound.safe_fetch("http://good.test/to//to//to//to//to//to//to/", 1000)
    assert e.value.code == "upstream_failed"
