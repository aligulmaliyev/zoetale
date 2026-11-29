"""Reads a public web page as plain text, for a script based on an article (§8 "Stage 1").

The server fetches a URL the user typed, so it guards against reaching anything but the
public internet (server-side request forgery): only http(s) on the default ports, no user
info in the URL, every address the host name resolves to must be a global unicast address,
and the request goes to the checked address itself (with the original Host header and TLS
server name), so a second DNS answer cannot point it elsewhere. Redirects are followed by
hand, each hop checked again. The body is read up to a size limit; only HTML and plain
text are accepted. Explicit timeouts; environment proxies are ignored.
"""

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from app.errors import ProviderPermanentError

MAX_REDIRECTS = 3
DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARS = 20_000
_DEFAULT_PORTS = {"http": 80, "https": 443}
_USER_AGENT = "AIVideoStudio/1.0 (+article reader)"
# Elements whose text is never part of the article.
_SKIPPED = {"script", "style", "noscript", "svg", "head", "template", "iframe", "nav", "footer"}
_BLOCKS = {
    "p", "div", "section", "article", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5",
    "h6", "blockquote", "pre", "tr", "table", "header", "main", "figcaption",
}  # fmt: skip
_SPACES = re.compile(r"[ \t\r\f\v\u00a0]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")

Resolver = Callable[[str, int], Awaitable[list[str]]]


def is_public_address(address: str) -> bool:
    """A global unicast address (not private, loopback, link-local, multicast, reserved,
    shared, or an IPv4 one of those mapped into IPv6)."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skipping = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIPPED:
            self._skipping += 1
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED:
            self._skipping = max(0, self._skipping - 1)
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.parts.append(data)


def html_to_text(html: str, *, max_chars: int = MAX_TEXT_CHARS) -> str:
    """The readable text of a page: no scripts, styles, or navigation; paragraphs on their
    own lines; at most `max_chars`."""
    extractor = _TextExtractor()
    extractor.feed(html)
    extractor.close()
    return tidy_text("".join(extractor.parts), max_chars=max_chars)


def tidy_text(text: str, *, max_chars: int = MAX_TEXT_CHARS) -> str:
    lines = [_SPACES.sub(" ", line).strip() for line in text.splitlines()]
    joined = _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()
    return joined[:max_chars].strip()


async def resolve_host(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


def _refuse(message: str) -> ProviderPermanentError:
    return ProviderPermanentError(message, {"provider": "web"})


class HttpUrlFetcher:
    def __init__(
        self,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_bytes: int = DEFAULT_MAX_BYTES,
        resolver: Resolver = resolve_host,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._timeout = httpx.Timeout(timeout_seconds)
        self._max_bytes = max_bytes
        self._resolve = resolver
        self._transport = transport

    async def fetch_text(self, url: str) -> str:
        current = url.strip()
        async with httpx.AsyncClient(
            timeout=self._timeout,
            follow_redirects=False,
            trust_env=False,
            transport=self._transport,
        ) as client:
            for _ in range(MAX_REDIRECTS + 1):
                target, headers, extensions = await self._checked_request(current)
                try:
                    async with client.stream(
                        "GET", target, headers=headers, extensions=extensions
                    ) as response:
                        if response.is_redirect:
                            location = response.headers.get("location")
                            if not location:
                                raise _refuse("The page redirected without a location.")
                            current = urljoin(current, location)
                            continue
                        return await self._read(response)
                except httpx.HTTPError as error:
                    raise _refuse(f"The page could not be read: {type(error).__name__}.") from None
        raise _refuse("The page redirected too many times.")

    async def _checked_request(self, url: str) -> tuple[str, dict[str, str], dict[str, str]]:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme not in _DEFAULT_PORTS or not parts.hostname:
            raise _refuse("Enter a web address that starts with http:// or https://.")
        if parts.username or parts.password:
            raise _refuse("Web addresses with a user name or password cannot be read.")
        port = parts.port or _DEFAULT_PORTS[scheme]
        if port != _DEFAULT_PORTS[scheme]:
            raise _refuse("Only web pages on the standard ports can be read.")
        host = parts.hostname
        try:
            addresses = await self._resolve(host, port)
        except OSError:
            raise _refuse(f"The address {host} could not be found.") from None
        if not addresses or not all(is_public_address(address) for address in addresses):
            raise _refuse("This address is not a public website, so it cannot be read.")
        address = addresses[0]
        netloc = f"[{address}]" if ":" in address else address
        target = urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))
        headers = {
            "Host": host,
            "User-Agent": _USER_AGENT,
            "Accept": "text/html, text/plain;q=0.9",
        }
        extensions = {"sni_hostname": host} if scheme == "https" else {}
        return target, headers, extensions

    async def _read(self, response: httpx.Response) -> str:
        if response.status_code >= 400:
            raise _refuse(f"The page answered with HTTP {response.status_code}.")
        content_type = response.headers.get("content-type", "").lower()
        is_html = "html" in content_type
        if not is_html and not content_type.startswith("text/plain"):
            raise _refuse("Only web pages (HTML) and plain text can be read.")
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) >= self._max_bytes:
                break
        text = bytes(body[: self._max_bytes]).decode(response.encoding or "utf-8", "replace")
        extracted = html_to_text(text) if is_html else tidy_text(text)
        if not extracted:
            raise _refuse("The page has no readable text.")
        return extracted
