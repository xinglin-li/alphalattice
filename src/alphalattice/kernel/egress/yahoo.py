"""Give the market SDK's native session the shared egress policy."""

from __future__ import annotations

import math
from collections.abc import Callable
from contextlib import closing, nullcontext
from dataclasses import dataclass, field
from functools import partial
from threading import Lock
from time import monotonic
from typing import Any
from urllib.parse import urljoin, urlsplit

from alphalattice.kernel.files import pause

from .http import (
    _CONNECTION_PAUSE,
    EgressRefusal,
    EgressTimeout,
    EgressUnreached,
    HttpSource,
    connection_reset,
    direct_session,
    request_leaves,
    require_destination,
    require_network,
    seconds_left,
    send_deadline,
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
"""How long separate questions share the fact that an exact host could not be reached."""
_QUESTION_CONNECT_SECONDS = 9.0
_CHART_TWIN = {
    "query1.finance.yahoo.com": "query2.finance.yahoo.com",
    "query2.finance.yahoo.com": "query1.finance.yahoo.com",
}
"""The two origins of the same chart API. Other Yahoo hosts serve different requests."""


@dataclass
class _Question:
    """A first connection budget shared by all the companies in one bounded question."""

    deadline: float
    connect_end: float
    failed: dict[str, bool] = field(default_factory=dict)
    reached: set[str] = field(default_factory=set)
    chart_answered: bool = False

    @property
    def full_window(self) -> bool:
        return self.connect_end < self.deadline

    @property
    def connection_end(self) -> float:
        return self.deadline if self.chart_answered else self.connect_end


class _TryNextHost(EgressUnreached):
    """A transient connection failure on an origin before the request reached it."""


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
    unreached: dict[str, tuple[float, bool]] = {}
    questions: dict[float, _Question] = {}
    probing = Lock()
    state = Lock()

    def failed(host: str, question: _Question) -> bool | None:
        """Read an exact host's failure under the state lock, whether or not it can rotate."""
        if host in question.failed:
            return question.failed[host]
        if (past := unreached.get(host)) is not None and clock() < past[0]:
            if math.isfinite(question.deadline):
                question.failed[host] = past[1]
            return past[1]
        return None

    def permitted(host: str, question: _Question) -> float:
        """Check the outer answer clock, this host and the current connection deadline."""
        require_network(HttpSource.YAHOO_FINANCE)
        seconds_left(0.0)
        with state:
            if (retry := failed(host, question)) is not None:
                refusal = _TryNextHost if retry else EgressUnreached
                raise refusal(f"{host} could not be reached a moment ago")
            return question.connection_end

    def send(
        method: str,
        url: str,
        *,
        timeout: float,
        question: _Question,
        fresh: bool,
        twin: str | None = None,
        **arguments: Any,
    ) -> Any:
        """One send to the exact host, keeping time for an eligible second chart address."""
        parts = urlsplit(url)
        host = parts.hostname or ""
        connect = (
            _COOKIE_CONNECT_SECONDS
            if host in _COOKIE_HOSTS
            else HttpSource.YAHOO_FINANCE.connect_seconds
        )
        with state:
            warm = host in question.reached
        permit = partial(permitted, host, question)
        permit()
        held = not warm
        if held:
            if not probing.acquire(timeout=seconds_left(timeout)):
                raise EgressTimeout(f"{host}: the connection probe did not finish in time")
            with state:
                if host in question.reached:
                    probing.release()
                    held = False

        def ready() -> float:
            end = permit()
            seconds_left(0.0, end=end)
            return end

        try:
            PACE.take(host, ready, wait=lambda away: pause(whole_wait(away, end=ready())))
            end = ready()
            left = seconds_left(timeout)
            available = left if end == question.deadline else seconds_left(math.inf, end=end)
            with state:
                split = (
                    question.full_window
                    and not question.chart_answered
                    and twin is not None
                    and failed(twin, question) is None
                )
            if split:
                # The pause and the twin's connection have their place before the first leaves.
                share = (available - _CONNECTION_PAUSE) / 2.0
                if share <= 0.0:
                    raise EgressTimeout("the chart addresses have no connection time left")
                available = share
            connecting = min(connect, left, available)
            # Once connected the response keeps the enclosing question's time.
            bounds = (connecting, left - connecting) if connecting < left else connecting
            chart = parts.path.startswith("/v8/finance/chart/")
            if host not in _COOKIE_HOSTS and not url.endswith("/getcrumb"):
                request_leaves()
            another = direct_session(factory) if fresh else session
            keep = nullcontext(another) if another is session else closing(another)
            try:
                with keep:
                    if another is not session:
                        another.cookies = getattr(session.cookies, "jar", session.cookies)
                    transmit = native_send if another is session else another.request
                    response = transmit(method, url, timeout=bounds, **arguments)
            except Exception as error:
                if not _not_connected(error):
                    raise
                full_attempt = connecting >= min(connect, timeout)
                if not full_attempt and not question.full_window:
                    raise EgressTimeout(f"{host}: {error}") from error
                retry = _connection_timeout(error) or connection_reset(error)
                with state:
                    if full_attempt:
                        unreached[host] = (clock() + _UNREACHED_SECONDS, retry)
                    if math.isfinite(question.deadline):
                        question.failed[host] = retry
                    question.reached.discard(host)
                refusal = _TryNextHost if retry else EgressUnreached
                raise refusal(f"{host}: {error}") from error
            with state:
                question.reached.add(host)
                question.chart_answered |= chart
            return response
        finally:
            if held:
                probing.release()

    def request(method: str, url: str, **arguments: Any) -> Any:
        timeout = arguments.pop("timeout", _YAHOO_TIMEOUT_SECONDS)
        if not isinstance(timeout, int | float) or not math.isfinite(timeout) or timeout <= 0:
            raise EgressRefusal("egress.timeout_invalid", HttpSource.YAHOO_FINANCE.name)
        follow = arguments.pop("allow_redirects", True)
        arguments.pop("proxy", None)
        deadline = send_deadline()
        with state:
            now = monotonic()
            for expired in tuple(questions):
                if expired < now:
                    questions.pop(expired)
            end = (
                min(deadline, now + _QUESTION_CONNECT_SECONDS)
                if math.isfinite(deadline)
                else deadline
            )
            question = questions.setdefault(deadline, _Question(deadline, end))
        for _ in range(_MAX_REDIRECTS + 1):
            require_destination(HttpSource.YAHOO_FINANCE, url)
            parts = urlsplit(url)
            host = parts.hostname or ""
            rotate = (
                parts.path.startswith("/v8/finance/chart/")
                and method.upper() in {"GET", "HEAD"}
                and not arguments.get("stream")
            )
            twin = _CHART_TWIN.get(host) if rotate else None
            # Send an empty proxy to libcurl and override host-specific requests defaults.
            arguments["proxies"] = {"all": "", f"https://{host}": ""}
            try:
                response = send(
                    method,
                    url,
                    timeout=timeout,
                    question=question,
                    fresh=False,
                    twin=twin,
                    allow_redirects=False,
                    **arguments,
                )
            except _TryNextHost as error:
                if twin is None:
                    raise
                target = parts._replace(netloc=twin).geturl()
                require_destination(HttpSource.YAHOO_FINANCE, target)
                end = permitted(twin, question)
                if error.__cause__ is not None:
                    pause(whole_wait(_CONNECTION_PAUSE, end=end))
                other = {
                    name: value
                    for name, value in arguments.items()
                    if name not in {"headers", "auth", "cookies"}
                }
                other["proxies"] = {"all": "", f"https://{twin}": ""}
                response = send(
                    method,
                    target,
                    timeout=timeout,
                    question=question,
                    fresh=True,
                    allow_redirects=False,
                    **other,
                )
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
