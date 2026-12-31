"""Give the market SDK's native session the shared egress policy."""

from __future__ import annotations

import math
from collections.abc import Callable
from contextlib import closing
from functools import partial
from time import monotonic
from typing import Any
from urllib.parse import urljoin, urlsplit

from alphalattice.kernel.files import pause

from .http import (
    EgressRefusal,
    EgressTimeout,
    EgressUnreached,
    HttpSource,
    connection_reset,
    direct_session,
    request_leaves,
    require_destination,
    require_network,
    retry_connection,
    seconds_left,
    whole_wait,
)
from .pace import PACE

_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 20
_YAHOO_TIMEOUT_SECONDS = 30.0
_COOKIE_HOSTS = frozenset({"fc.yahoo.com", "guce.yahoo.com", "consent.yahoo.com"})
"""Where the SDK looks for a cookie, which the chart answers without."""
_COOKIE_CONNECT_SECONDS = 2.0
_UNREACHED_SECONDS = 10.0
"""How long a host that could not be reached is not tried again: the SDK asks for its cookie one
thread at a time, and for a chart at two hosts, so each company of a question would wait out the
same dead line."""


def _line(host: str) -> str:
    """The line a host is reached by: its charts' hosts are one service, a cookie's each its own."""
    return host if host in _COOKIE_HOSTS else "finance.yahoo.com"


def _connection_timeout(error: Exception) -> bool:
    return any(kind.__name__ == "ConnectTimeout" for kind in type(error).__mro__) or any(
        words in str(error).casefold()
        for words in ("connection timed out", "connection timeout", "resolving timed")
    )


def _not_connected(error: Exception) -> bool:
    """Whether a send ended before its host was reached, by the SDK's own error names."""
    return (
        any(kind.__name__ == "ConnectionError" for kind in type(error).__mro__)
        or _connection_timeout(error)
        or connection_reset(error)
    )


def yahoo_session(factory: Callable[[], Any], *, clock: Callable[[], float] = monotonic) -> Any:
    """Keep the SDK's session and cookie jar, so the transport applies to its own requests."""
    session = direct_session(factory)
    native_send = session.request
    unreached: dict[str, float] = {}

    def permitted(host: str, end: float) -> None:
        """Refuse a request that would not be sent, before it takes a turn at its host."""
        require_network(HttpSource.YAHOO_FINANCE)
        seconds_left(0.0, end=end)
        if clock() < unreached.get(_line(host), -math.inf):
            raise EgressUnreached(f"{host} could not be reached a moment ago")

    def send(method: str, url: str, *, timeout: float, **arguments: Any) -> Any:
        """Retry a transient interruption before recording this line as unreachable."""
        host = urlsplit(url).hostname or ""
        connect = (
            _COOKIE_CONNECT_SECONDS
            if host in _COOKIE_HOSTS
            else HttpSource.YAHOO_FINANCE.connect_seconds
        )
        short = False

        def ask(attempt: int, end: float) -> Any:
            nonlocal short
            PACE.take(
                host,
                partial(permitted, host, end),
                wait=lambda away: pause(whole_wait(away, end=end)),
            )
            left = seconds_left(timeout, end=end if attempt else math.inf)
            connecting = seconds_left(connect, end=end)
            short = min(left, connecting) < min(connect, timeout)
            # The SDK adds the two up, and the whole request keeps its caller's bound.
            bounds = (connecting, left - connecting) if connect < left else min(left, connecting)
            if host not in _COOKIE_HOSTS and not url.endswith("/getcrumb"):
                request_leaves()  # what the SDK fetches first asks for no company
            if attempt:
                fresh = direct_session(factory)
                if fresh is not session:
                    with closing(fresh):
                        fresh.cookies = getattr(session.cookies, "jar", session.cookies)
                        return fresh.request(method, url, timeout=bounds, **arguments)
            return native_send(method, url, timeout=bounds, **arguments)

        def interrupted(error: Exception) -> bool:
            return not short and (_connection_timeout(error) or connection_reset(error))

        try:
            if method.upper() in {"GET", "HEAD"} and not arguments.get("stream"):
                return retry_connection(ask, interrupted, lambda away: pause(whole_wait(away)))
            return ask(0, math.inf)
        except EgressUnreached:
            raise
        except Exception as error:
            if not _not_connected(error):
                raise
            if short:  # what was left was too short to tell
                raise EgressTimeout(f"{host}: {error}") from error
            unreached[_line(host)] = clock() + _UNREACHED_SECONDS
            raise EgressUnreached(f"{host}: {error}") from error

    def request(method: str, url: str, **arguments: Any) -> Any:
        timeout = arguments.pop("timeout", _YAHOO_TIMEOUT_SECONDS)
        if not isinstance(timeout, int | float) or not math.isfinite(timeout) or timeout <= 0:
            raise EgressRefusal("egress.timeout_invalid", HttpSource.YAHOO_FINANCE.name)
        follow = arguments.pop("allow_redirects", True)
        arguments.pop("proxy", None)
        for _ in range(_MAX_REDIRECTS + 1):
            require_destination(HttpSource.YAHOO_FINANCE, url)
            host = urlsplit(url).hostname or ""
            # Send an empty proxy to libcurl and override host-specific requests defaults.
            arguments["proxies"] = {"all": "", f"https://{host}": ""}
            response = send(method, url, timeout=timeout, allow_redirects=False, **arguments)
            location = response.headers.get("location")
            if not follow or not location or response.status_code not in _REDIRECT_CODES:
                return response
            target = urljoin(response.url, location)
            if urlsplit(url).hostname in _COOKIE_HOSTS and not HttpSource.YAHOO_FINANCE.admits(
                urlsplit(target).hostname
            ):
                return response  # the way to a cookie ends here, and the SDK goes on without one
            if urlsplit(target).netloc != urlsplit(response.url).netloc:
                for name in ("headers", "auth", "cookies"):
                    arguments.pop(name, None)
            if response.status_code in (301, 302, 303) and method.upper() == "POST":
                method = "GET"
                for name in ("data", "json", "files"):
                    arguments.pop(name, None)
            arguments.pop("params", None)
            response.close()
            url = target
        raise EgressRefusal("egress.redirect_limit", HttpSource.YAHOO_FINANCE.name)

    session.request = request
    return session
