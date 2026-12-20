"""HTTP fetching with retries, used by every source parser and by ``doctor``.

Written because of a real failure: the NYC Open Data endpoint returned 503 on
one request and 200 on the next three for the same URL. Public feeds are
throttled and occasionally flaky, so a single response is not evidence that a
source is broken. Without a retry here, a Sunday run would report "source
dead" on a blip and plan nothing.

Retries are capped, only applied to genuinely transient statuses, and never
applied to a 4xx that means the request itself is wrong. Backoff is jittered,
which affects timing but never output: the bytes returned decide the plan.
"""

from __future__ import annotations

import random
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

USER_AGENT = "anticipation/0.1 (personal event planner)"

# Worth retrying: the server is busy, rate-limiting, or a proxy hiccuped.
TRANSIENT_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})

DEFAULT_TIMEOUT = 30.0
DEFAULT_RETRIES = 2
MAX_BYTES = 8_000_000
BACKOFF_BASE_SECONDS = 1.5
MAX_BACKOFF_SECONDS = 20.0

_CONTEXTS: dict[str | None, ssl.SSLContext] = {}


class FetchError(RuntimeError):
    """A fetch that failed after exhausting retries."""

    def __init__(self, message: str, *, status: int | None = None, url: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.url = url


@dataclass(frozen=True)
class Response:
    url: str
    status: int
    body: bytes
    attempts: int

    @property
    def text(self) -> str:
        return self.body.decode("utf8", "replace")

    @property
    def kilobytes(self) -> int:
        return len(self.body) // 1024


def ssl_context(ca_bundle: Path | str | None) -> ssl.SSLContext:
    """A verifying SSL context, cached per bundle path.

    Verification is never disabled. If a machine does TLS inspection, the
    answer is to trust its root CA explicitly, not to stop checking.
    """
    key = str(ca_bundle) if ca_bundle else None
    if key not in _CONTEXTS:
        _CONTEXTS[key] = (
            ssl.create_default_context(cafile=key)
            if key
            else ssl.create_default_context()
        )
    return _CONTEXTS[key]


def build_url(url: str, params: dict[str, str] | None = None) -> str:
    """Append query parameters in sorted order, so the URL is stable.

    Sorting matters: the URL is the cache key, and an unordered dict would
    produce a different key for the same request on a different run.
    """
    if not params:
        return url
    query = urllib.parse.urlencode(sorted(params.items()), safe="$")
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}{query}"


def _sleep_for(attempt: int, retry_after: str | None) -> float:
    if retry_after:
        try:
            return min(float(retry_after), MAX_BACKOFF_SECONDS)
        except ValueError:
            pass
    return min(
        BACKOFF_BASE_SECONDS * (2**attempt) + random.uniform(0, 0.5),
        MAX_BACKOFF_SECONDS,
    )


def fetch(
    url: str,
    *,
    params: dict[str, str] | None = None,
    ca_bundle: Path | str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    max_bytes: int = MAX_BYTES,
    sleep=time.sleep,
) -> Response:
    """GET a URL, retrying transient failures. Raises FetchError on giving up."""
    target = build_url(url, params)
    context = ssl_context(ca_bundle)
    request = urllib.request.Request(target, headers={"User-Agent": USER_AGENT})
    last: str = "no attempt made"

    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
                return Response(
                    url=target,
                    status=response.status,
                    body=response.read(max_bytes),
                    attempts=attempt + 1,
                )
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code} {exc.reason}"
            if exc.code not in TRANSIENT_STATUSES:
                raise FetchError(last, status=exc.code, url=target) from exc
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
        except ssl.SSLCertVerificationError as exc:
            # Never retried: a trust problem will not fix itself, and the
            # operator needs to see it rather than wait through a backoff.
            raise FetchError(
                f"certificate verification failed: {exc.verify_message or exc}. "
                "If this machine runs TLS-inspecting software, trust its root "
                "CA via SSL_CERT_FILE.",
                url=target,
            ) from exc
        except (urllib.error.URLError, socket.timeout, OSError) as exc:
            last = f"{type(exc).__name__}: {exc}"
            retry_after = None

        if attempt < retries:
            sleep(_sleep_for(attempt, retry_after))

    raise FetchError(
        f"{last} after {retries + 1} attempt(s)", url=target
    )
