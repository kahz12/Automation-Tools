"""Shared HTTP safety helpers: SSRF URL checks and bounded downloads."""
from __future__ import annotations

import ipaddress
import socket
from typing import Any, Callable, Optional
from urllib.parse import urljoin, urlparse

from automation_tools.core import cancel

DEFAULT_MAX_BYTES = 10 * 1024 * 1024  # 10 MiB
DEFAULT_MAX_REDIRECTS = 5

_BLOCKED_HOSTNAMES = frozenset({
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
})


def _is_non_public_ip(raw_ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(raw_ip.strip("[]"))
    except ValueError:
        return False
    return bool(
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def is_unsafe_host(host: str) -> bool:
    """True when ``host`` clearly targets loopback, LAN, or cloud metadata."""
    cleaned = host.strip().rstrip(".").lower()
    if not cleaned:
        return True
    if cleaned in _BLOCKED_HOSTNAMES:
        return True
    if cleaned.endswith((".localhost", ".local", ".internal")):
        return True
    return _is_non_public_ip(cleaned)


def validate_public_url(url: str, *, resolve_dns: bool = True) -> str:
    """Validates that ``url`` is an http(s) URL pointing at a public host.

    Raises ``ValueError`` for invalid schemes, missing hosts, local/private
    literals, metadata endpoints, or hostnames resolving to non-public IPs.
    Offline DNS failures (``socket.gaierror``) do not raise here so callers
    and offline tests report normal network errors instead.
    """
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Unsupported or invalid URL: {url}")

    host = parsed.hostname
    if not host or is_unsafe_host(host):
        raise ValueError(f"Refusing to access non-public or invalid host: {url}")

    if resolve_dns:
        port = parsed.port or (443 if scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            infos = []
        for _family, _type, _proto, _canon, sockaddr in infos:
            ip_str = str(sockaddr[0])
            if _is_non_public_ip(ip_str):
                raise ValueError(
                    f"Refusing to access non-public address ({ip_str}) for {url}"
                )
    return url


def read_bounded_bytes(response: Any, max_bytes: int = DEFAULT_MAX_BYTES) -> bytes:
    """Reads up to ``max_bytes`` from a ``requests.Response`` (or test double)."""
    if hasattr(response, "iter_content"):
        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_content(chunk_size=65536):
            cancel.check()
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(
                    f"Response exceeds maximum allowed size ({max_bytes} bytes)"
                )
            chunks.append(chunk)
        return b"".join(chunks)

    raw = getattr(response, "content", b"") or b""
    if len(raw) > max_bytes:
        raise ValueError(f"Response exceeds maximum allowed size ({max_bytes} bytes)")
    return raw


def safe_get(
    url: str,
    *,
    getter: Callable[..., Any],
    headers: Optional[dict[str, str]] = None,
    timeout: float = 15.0,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    stream: bool = True,
) -> Any:
    """Performs an SSRF-checked GET, validating each redirect hop."""
    current = validate_public_url(url)
    for _ in range(max_redirects + 1):
        cancel.check()
        resp = getter(
            current,
            headers=headers,
            timeout=timeout,
            stream=stream,
            allow_redirects=False,
        )
        status = getattr(resp, "status_code", None)
        resp_headers = getattr(resp, "headers", None) or {}
        location = resp_headers.get("Location") or resp_headers.get("location")
        if status in (301, 302, 303, 307, 308) and location:
            close = getattr(resp, "close", None)
            if callable(close):
                close()
            current = validate_public_url(urljoin(current, location))
            continue

        final_url = getattr(resp, "url", None)
        if isinstance(final_url, str) and final_url:
            validate_public_url(final_url)
        return resp

    raise ValueError(f"Too many redirects while fetching {url}")


__all__ = [
    "DEFAULT_MAX_BYTES",
    "DEFAULT_MAX_REDIRECTS",
    "is_unsafe_host",
    "read_bounded_bytes",
    "safe_get",
    "validate_public_url",
]
