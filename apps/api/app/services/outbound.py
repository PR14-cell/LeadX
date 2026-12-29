import http.client
import ipaddress
import json
import re
import socket
import ssl
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from app.services import outbound_guard


class OutboundPolicyError(ValueError):
    """The requested URL or response violates the outbound research policy."""


class OutboundFetchError(RuntimeError):
    """A permitted outbound request could not be completed safely."""

    def __init__(
        self,
        message: str = "Outbound request failed",
        *,
        status_code: int | None = None,
        retry_after_sec: float | None = None,
    ) -> None:
        self.status_code = status_code
        self.retry_after_sec = retry_after_sec
        super().__init__(message)


@dataclass(frozen=True)
class SafeResponse:
    status_code: int
    content_type: str
    body: bytes
    etag: str | None
    last_modified: str | None
    final_url: str


Resolver = Callable[[str, int], list[str]]
ConnectionFactory = Callable[[str, int, str, float, ssl.SSLContext], http.client.HTTPSConnection]

_BLOCKED_HOSTS = {
    "metadata",
    "metadata.google.internal",
    "metadata.azure.internal",
    "instance-data",
    "instance-data.ec2.internal",
    "db",
    "redis",
    "api",
    "web",
    "browser",
    "minio",
    "mailpit",
}


def validate_outbound_url_syntax(
    url: str, *, allow_http: bool = False, allow_fragment: bool = False
) -> str:
    """Validate URL scheme and reject internal, loopback, or metadata targets without DNS."""
    try:
        parsed = urlsplit((url or "").strip())
    except ValueError as error:
        raise OutboundPolicyError("Destination URL is invalid") from error

    allowed_schemes = {"https", "http"} if allow_http else {"https"}
    scheme = parsed.scheme.casefold()
    if (
        scheme not in allowed_schemes
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or (parsed.fragment and not allow_fragment)
    ):
        req_desc = "HTTPS/HTTP" if allow_http else "HTTPS"
        raise OutboundPolicyError(f"Only credential-free {req_desc} URLs are permitted")

    try:
        host = parsed.hostname.rstrip(".").encode("idna").decode("ascii").casefold()
    except UnicodeError as error:
        raise OutboundPolicyError("Destination hostname is invalid") from error
    if (
        host in _BLOCKED_HOSTS
        or host == "localhost"
        or host.endswith((".localhost", ".local", ".internal", ".lan"))
    ):
        raise OutboundPolicyError("Destination hostname is blocked")

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None

    if ip is not None:
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        if (
            not ip.is_global
            or ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
        ):
            raise OutboundPolicyError("Destination IP address is not public")
    elif re.fullmatch(r"(?:0x[0-9a-f]+|0[0-7]+|[0-9]+)", host) or re.fullmatch(
        r"(?:0x[0-9a-f]+|0[0-7]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|0[0-7]+|[0-9]+)){1,3}", host
    ):
        # Reject obfuscated decimal/hex/octal IP encodings (e.g. 2130706433, 0177.0.0.1)
        raise OutboundPolicyError("Obfuscated IP literal hostnames are blocked")

    return url.strip()


def is_safe_browser_request_url(url: str) -> bool:
    """Permit safe web/data subresources inside Playwright while blocking local/SSRF targets."""
    raw = (url or "").strip()
    if not raw:
        return False
    lower = raw.lower()
    if lower.startswith(("data:", "blob:", "about:")):
        return True
    try:
        validate_outbound_url_syntax(raw, allow_http=True, allow_fragment=True)
        return True
    except OutboundPolicyError:
        return False
_ALLOWED_CONTENT_TYPES = {
    "application/json",
    "application/ld+json",
    "application/xml",
    "text/xml",
    "text/plain",
    "text/html",
}
_ALLOWED_HEADERS = {"accept", "user-agent", "if-none-match", "if-modified-since"}


def _resolve_addresses(host: str, port: int) -> list[str]:
    try:
        answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise OutboundPolicyError("Destination name could not be resolved") from error
    return list(dict.fromkeys(answer[4][0] for answer in answers))


def _validate_address(address: str) -> str:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError as error:
        raise OutboundPolicyError("Destination resolved to an invalid address") from error
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        parsed = parsed.ipv4_mapped
    if not parsed.is_global:
        raise OutboundPolicyError("Destination is not a public global address")
    return str(parsed)


def validate_https_destination(
    url: str, resolver: Resolver = _resolve_addresses
) -> tuple[str, int, str]:
    try:
        parsed = urlsplit(url)
        port = 443 if parsed.port is None else parsed.port
    except ValueError as error:
        raise OutboundPolicyError("Destination URL is invalid") from error
    if (
        parsed.scheme.casefold() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or port != 443
    ):
        raise OutboundPolicyError("Only credential-free HTTPS URLs on port 443 are permitted")

    host = parsed.hostname.rstrip(".").encode("idna").decode("ascii").casefold()
    if (
        host in _BLOCKED_HOSTS
        or host in {"localhost", "0.0.0.0"}
        or host.endswith((".localhost", ".local", ".internal", ".lan"))
    ):
        raise OutboundPolicyError("Destination hostname is blocked")
    addresses = resolver(host, port)
    if not addresses:
        raise OutboundPolicyError("Destination has no resolved addresses")
    validated = [_validate_address(address) for address in addresses]
    return host, port, validated[0]


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(
        self,
        host: str,
        port: int,
        address: str,
        timeout: float,
        context: ssl.SSLContext,
    ) -> None:
        self._pinned_address = address
        super().__init__(host, port=port, timeout=timeout, context=context)

    def connect(self) -> None:
        raw_socket = socket.create_connection((self._pinned_address, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw_socket, server_hostname=self.host)
        except Exception:
            raw_socket.close()
            raise


def _default_connection_factory(
    host: str, port: int, address: str, timeout: float, context: ssl.SSLContext
) -> http.client.HTTPSConnection:
    return _PinnedHTTPSConnection(host, port, address, timeout, context)


class SafeOutboundClient:
    def __init__(
        self,
        *,
        timeout_seconds: float = 10,
        max_response_bytes: int = 2_000_000,
        max_redirects: int = 3,
        resolver: Resolver = _resolve_addresses,
        connection_factory: ConnectionFactory = _default_connection_factory,
    ) -> None:
        if timeout_seconds <= 0 or max_response_bytes <= 0 or max_redirects < 0:
            raise ValueError("Outbound request limits must be positive")
        self._timeout_seconds = timeout_seconds
        self._max_response_bytes = max_response_bytes
        self._max_redirects = max_redirects
        self._resolver = resolver
        self._connection_factory = connection_factory
        self._ssl_context = ssl.create_default_context()
        self._use_host_guard = connection_factory is _default_connection_factory

    def _fetch_once(
        self,
        current_url: str,
        safe_headers: dict[str, str],
    ) -> tuple[SafeResponse | None, str | None]:
        host, port, pinned_address = validate_https_destination(current_url, self._resolver)
        parsed = urlsplit(current_url)
        target = parsed.path or "/"
        if parsed.query:
            target = f"{target}?{parsed.query}"
        connection = self._connection_factory(
            host, port, pinned_address, self._timeout_seconds, self._ssl_context
        )
        try:
            connection.request("GET", target, headers=safe_headers)
            response = connection.getresponse()
            if response.status in {301, 302, 303, 307, 308}:
                location = response.getheader("Location")
                response.read(8192)
                return None, location

            if response.status < 200 or response.status >= 400:
                ra = outbound_guard.parse_retry_after(response.getheader("Retry-After"))
                response.read(4096)
                raise OutboundFetchError(
                    f"Source returned HTTP {response.status}",
                    status_code=response.status,
                    retry_after_sec=ra,
                )

            content_type = (
                (response.getheader("Content-Type") or "").split(";", 1)[0].strip().casefold()
            )
            if response.status != 304 and content_type not in _ALLOWED_CONTENT_TYPES:
                raise OutboundPolicyError("Response content type is not permitted")
            content_length = response.getheader("Content-Length")
            if content_length:
                try:
                    declared_len = int(content_length.strip())
                except ValueError as error:
                    raise OutboundFetchError("Malformed Content-Length header") from error
                if declared_len < 0 or declared_len > self._max_response_bytes:
                    raise OutboundPolicyError("Response exceeds the configured size limit")
            body = response.read(self._max_response_bytes + 1)
            if len(body) > self._max_response_bytes:
                raise OutboundPolicyError("Response exceeds the configured size limit")
            return (
                SafeResponse(
                    status_code=response.status,
                    content_type=content_type,
                    body=body,
                    etag=response.getheader("ETag"),
                    last_modified=response.getheader("Last-Modified"),
                    final_url=current_url,
                ),
                None,
            )
        except (TimeoutError, OSError, http.client.HTTPException) as error:
            raise OutboundFetchError("Outbound request failed") from error
        finally:
            connection.close()

    def get(self, url: str, headers: Mapping[str, str] | None = None) -> SafeResponse:
        safe_headers: dict[str, str] = {"Accept": ", ".join(sorted(_ALLOWED_CONTENT_TYPES))}
        for name, value in (headers or {}).items():
            if name.casefold() not in _ALLOWED_HEADERS or "\r" in value or "\n" in value:
                raise OutboundPolicyError("Request header is not permitted")
            safe_headers[name] = value

        current_url = url
        for redirect_count in range(self._max_redirects + 1):
            if self._use_host_guard:

                def _classify(exc: BaseException) -> tuple[bool, int | None, str]:
                    if isinstance(exc, OutboundPolicyError):
                        return False, None, "policy"
                    if isinstance(exc, OutboundFetchError):
                        st = exc.status_code
                        retryable = st in {429, 502, 503, 504}
                        return retryable, st, f"HTTP {st}" if st else str(exc)
                    return True, None, type(exc).__name__

                try:
                    safe_resp, location = outbound_guard.run_sync_with_host_guard(
                        current_url,
                        lambda u=current_url: self._fetch_once(u, safe_headers),
                        is_transient_exc=_classify,
                    )
                except outbound_guard.CircuitOpenError as err:
                    raise OutboundFetchError(str(err), status_code=429) from err
            else:
                safe_resp, location = self._fetch_once(current_url, safe_headers)

            if safe_resp is not None:
                return safe_resp
            if not location or redirect_count >= self._max_redirects:
                raise OutboundPolicyError("Redirect limit exceeded")
            current_url = urljoin(current_url, location)
        raise OutboundPolicyError("Redirect limit exceeded")


def post_json_https_pinned(
    url: str,
    payload: dict[str, object],
    *,
    headers: Mapping[str, str] | None = None,
    timeout_seconds: float = 10.0,
    max_response_bytes: int = 65_536,
    resolver: Resolver = _resolve_addresses,
    connection_factory: ConnectionFactory = _default_connection_factory,
) -> int:
    """POST JSON strictly to a validated, IP-pinned public HTTPS host with redirects disabled."""
    clean_url = validate_outbound_url_syntax(url, allow_http=False)
    host, port, pinned_address = validate_https_destination(clean_url, resolver)
    parsed = urlsplit(clean_url)
    target = parsed.path or "/"
    if parsed.query:
        target = f"{target}?{parsed.query}"

    body_bytes = json.dumps(payload).encode("utf-8")
    req_headers: dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "LeadX-Webhook/1.0",
        "Content-Length": str(len(body_bytes)),
    }
    for name, value in (headers or {}).items():
        if "\r" in name or "\n" in name or "\r" in value or "\n" in value:
            raise OutboundPolicyError("Request header contains invalid characters")
        req_headers[name] = value

    ssl_context = ssl.create_default_context()
    connection = connection_factory(host, port, pinned_address, timeout_seconds, ssl_context)
    try:
        connection.request("POST", target, body=body_bytes, headers=req_headers)
        response = connection.getresponse()
        # Drain bounded body without following redirects to internal hosts.
        response.read(max_response_bytes)
        return int(response.status)
    finally:
        connection.close()