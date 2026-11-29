"""Server-side fetch of a public CSV address for the local app (live data, "CSV file from a web address").

The browser can read a file from another site only when that site allows it (CORS). The local app therefore offers a
fallback: POST /api/fetch {url} fetches the file on this computer. Because the request is made from the user's machine,
it must not become a way into the local network (SSRF). Rules:

  * http and https only; no user name or password in the address; ports 80, 443 and 1024-65535 only.
  * Every address the host name resolves to must be a public (global) address: loopback, private (10/8, 172.16/12,
    192.168/16, fc00::/7), link-local (169.254/16, fe80::/10, cloud metadata), carrier-grade NAT (100.64/10), multicast,
    reserved and unspecified addresses are refused, as are IP literals of those ranges.
  * Without a proxy the connection goes to the very address that was checked (no second DNS lookup, so a rebinding
    DNS answer cannot switch it to an internal address). With a system proxy (HTTPS_PROXY), the proxy connects; the
    name is still checked first.
  * Redirects are followed by hand, at most 3, and each new address is checked again by the same rules.
  * At most 20 MB are read (MAX_BYTES), with a 20 s timeout per connection.
"""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import urllib.request
from urllib.parse import urljoin, urlsplit

MAX_BYTES = 20_000_000
TIMEOUT = 20.0
MAX_REDIRECTS = 3
USER_AGENT = "ForecastStudio/live-data"


class FetchError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _public(ip: str) -> bool:
    a = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_global and not (a.is_multicast or a.is_reserved or a.is_loopback or a.is_private or a.is_link_local or a.is_unspecified)


def check_url(url: str) -> tuple[str, str, int, str]:
    """-> (scheme, host, port, path?query). Raises FetchError for anything but a public http(s) address."""
    if not isinstance(url, str) or len(url) > 4000:
        raise FetchError("Enter a web address.")
    u = urlsplit(url.strip())
    scheme = (u.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise FetchError("Only http:// and https:// addresses can be fetched.")
    if u.username or u.password:
        raise FetchError("Addresses with a user name or password are not fetched.")
    host = (u.hostname or "").strip().lower()
    if not host:
        raise FetchError("The address has no host name.")
    try:
        port = u.port or (443 if scheme == "https" else 80)
    except ValueError:
        raise FetchError("The address has an invalid port.") from None
    if port not in (80, 443) and port < 1024:
        raise FetchError("Only the standard web ports (and ports from 1024) are allowed.")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise FetchError("Addresses on this computer or the local network are not fetched.", 403)
    path = (u.path or "/") + (("?" + u.query) if u.query else "")
    return scheme, host, port, path


def resolve_public(host: str, port: int) -> list[str]:
    """Every address of the host; refuses the whole name when any of them is not public."""
    try:
        ipaddress.ip_address(host)
        addrs = [host]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror:
            raise FetchError(f"The host name {host} could not be found.") from None
        addrs = list(dict.fromkeys(i[4][0] for i in infos))
    if not addrs:
        raise FetchError(f"The host name {host} could not be found.")
    for a in addrs:
        if not _public(a):
            raise FetchError("Addresses on this computer or the local network are not fetched.", 403)
    return addrs


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, port, ip, **kw):
        super().__init__(host, port, **kw)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, port, ip, **kw):
        super().__init__(host, port, **kw)
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _proxy_for(scheme: str, host: str) -> tuple[str, int] | None:
    proxies = urllib.request.getproxies()
    p = proxies.get(scheme) or (proxies.get("https") if scheme == "https" else None)
    if not p or urllib.request.proxy_bypass(host):
        return None
    pu = urlsplit(p if "://" in p else "http://" + p)
    if not pu.hostname:
        return None
    return pu.hostname, pu.port or 8080


def _connection(scheme: str, host: str, port: int, ip: str):
    ctx = ssl.create_default_context()
    proxy = _proxy_for(scheme, host)
    if proxy and scheme == "https":
        c = http.client.HTTPSConnection(proxy[0], proxy[1], timeout=TIMEOUT, context=ctx)
        c.set_tunnel(host, port)
        return c, False
    if proxy:                                                    # plain http through a proxy: absolute URL
        return http.client.HTTPConnection(proxy[0], proxy[1], timeout=TIMEOUT), True
    if scheme == "https":
        return _PinnedHTTPSConnection(host, port, ip, timeout=TIMEOUT, context=ctx), False
    return _PinnedHTTPConnection(host, port, ip, timeout=TIMEOUT), False


def fetch_text(url: str, max_bytes: int = MAX_BYTES) -> dict:
    """GET a public text file. -> {"text", "url" (after redirects), "bytes", "content_type"}; raises FetchError."""
    for _ in range(MAX_REDIRECTS + 1):
        scheme, host, port, path = check_url(url)
        ip = resolve_public(host, port)[0]
        conn, absolute = _connection(scheme, host, port, ip)
        hostport = host if port == (443 if scheme == "https" else 80) else f"{host}:{port}"
        try:
            conn.request("GET", url if absolute else path, headers={
                "Host": hostport, "User-Agent": USER_AGENT, "Accept": "text/csv, text/plain;q=0.9, */*;q=0.5", "Accept-Encoding": "identity"})
            res = conn.getresponse()
            if res.status in (301, 302, 303, 307, 308):
                loc = res.getheader("Location")
                if not loc:
                    raise FetchError(f"The server answered with a redirect (HTTP {res.status}) without an address.", 502)
                url = urljoin(url, loc)
                continue
            if res.status == 429:
                raise FetchError("The server is limiting requests (HTTP 429). Try again later.", 429)
            if res.status != 200:
                raise FetchError(f"The server answered HTTP {res.status}.", 502)
            n = res.getheader("Content-Length")
            if n and n.isdigit() and int(n) > max_bytes:
                raise FetchError(f"The file is larger than {max_bytes // 1_000_000} MB.", 413)
            chunks, total = [], 0
            while True:
                b = res.read(1 << 16)
                if not b:
                    break
                total += len(b)
                if total > max_bytes:
                    raise FetchError(f"The file is larger than {max_bytes // 1_000_000} MB.", 413)
                chunks.append(b)
            raw = b"".join(chunks)
            ctype = res.getheader("Content-Type") or ""
        except (OSError, http.client.HTTPException) as exc:
            raise FetchError(f"The file could not be fetched ({type(exc).__name__}: {exc}).", 502) from None
        finally:
            conn.close()
        if b"\x00" in raw[:4096]:
            raise FetchError("The address does not hold a text file.", 415)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
        return {"text": text, "url": url, "bytes": len(raw), "content_type": ctype}
    raise FetchError("Too many redirects.", 502)
