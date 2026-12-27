"""Retry/backoff loop shared by every provider family.

Every provider request goes through `with_retry`, so a busy, rate-limited, or
transiently failing provider is retried consistently with exponential backoff,
optional jitter, and ``Retry-After`` header awareness.
"""
from __future__ import annotations

import random
import re
from typing import Any, Callable, Optional

from automation_tools.core import cancel
from automation_tools.core.logger import get_logger, print_error, print_warning

logger = get_logger()

MAX_RETRIES = 4
BASE_BACKOFF = 2.0  # seconds; doubled each retry
MAX_RETRY_AFTER = 120.0

_TRANSIENT_HTTP_CODES = frozenset({408, 429, 500, 502, 503, 504})

# Exact phrase/token patterns for transient failures when an SDK error does not
# expose a structured HTTP status code. Word boundaries avoid false positives
# like matching "429" inside an unrelated request ID.
_TRANSIENT_PATTERNS = (
    re.compile(r"\b(429|500|502|503|504)\b"),
    re.compile(
        r"resource_exhausted|service unavailable|unavailable|overloaded|"
        r"rate_limit|rate limit|too many requests|timed? ?out|connection reset",
        re.IGNORECASE,
    ),
)


def _status_code(err: Exception) -> Optional[int]:
    for attr in ("status_code", "code"):
        val = getattr(err, attr, None)
        if isinstance(val, int):
            return val
    resp = getattr(err, "response", None)
    if resp is not None:
        code = getattr(resp, "status_code", None)
        if isinstance(code, int):
            return code
    return None


def retry_after_seconds(err: Exception) -> Optional[float]:
    """Reads a numeric ``Retry-After`` header from an SDK error, if present."""
    resp = getattr(err, "response", None)
    headers = getattr(resp, "headers", None) if resp is not None else None
    if not headers or not hasattr(headers, "get"):
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if not raw:
        return None
    try:
        delay = float(str(raw).strip())
    except ValueError:
        return None
    if delay <= 0:
        return None
    return min(delay, MAX_RETRY_AFTER)


def is_rate_limit(err: Exception) -> bool:
    """True when the error is transient (rate limit, 5xx, timeout) and worth retrying."""
    if isinstance(err, (TimeoutError, ConnectionError)):
        return True
    code = _status_code(err)
    if code is not None:
        return code in _TRANSIENT_HTTP_CODES
    cls_name = type(err).__name__.lower()
    if any(token in cls_name for token in ("ratelimit", "timeout", "apiconnection", "internalserver")):
        return True
    msg = str(err)
    return any(pattern.search(msg) for pattern in _TRANSIENT_PATTERNS)


def with_retry(
    call: Callable[[], Any],
    *,
    label: str,
    max_retries: int = MAX_RETRIES,
    base_backoff: float = BASE_BACKOFF,
    sleep: Callable[[float], None] = cancel.sleep,
    jitter: Optional[float] = None,
) -> Optional[Any]:
    """Runs `call()`, retrying transient failures with exponential backoff.

    Honours ``Retry-After`` response headers when present. Adds slight random
    jitter during real sleeps (``sleep is cancel.sleep``) to avoid thundering
    herds, while remaining deterministic for tests injecting a fake ``sleep``.
    """
    backoff = base_backoff
    last_err: Optional[Exception] = None
    use_jitter = (0.25 if sleep is cancel.sleep else 0.0) if jitter is None else max(0.0, jitter)

    for attempt in range(1, max_retries + 1):
        try:
            return cancel.interruptible(call)
        # Every provider raises its own types: inspect the error to decide whether to retry.
        except Exception as e:
            last_err = e
            if is_rate_limit(e) and attempt < max_retries:
                header_delay = retry_after_seconds(e)
                wait = header_delay if header_delay is not None else backoff
                if use_jitter > 0:
                    wait += random.uniform(0.0, wait * use_jitter)  # nosec B311 - retry jitter
                print_warning(
                    f"{label} busy. Retrying {attempt}/{max_retries - 1} in {wait:.1f}s…"
                )
                logger.warning(f"Retry {attempt} on {label}: {e}")
                sleep(wait)
                backoff *= 2
                continue
            break  # permanent error, or retries exhausted

    print_error(f"{label} API error: {last_err}")
    return None
