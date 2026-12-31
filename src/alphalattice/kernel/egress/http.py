"""HTTP requests under the installed outbound source policies."""

from __future__ import annotations

import errno
import json
import math
import re
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
from http.cookiejar import CookieJar, DefaultCookiePolicy
from threading import Event
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Protocol, Self
from urllib.parse import quote, quote_plus, urlsplit

from .network import offline
from .pace import PACE, Pace

if TYPE_CHECKING:
    from alphalattice.kernel.config import Secret


class HttpResponse(Protocol):
    """The response operations consumed by outbound source readers."""

    @property
    def status_code(self) -> int:
        """Return the response's HTTP status."""
        ...

    @property
    def headers(self) -> Mapping[str, str]:
        """Return the response headers."""
        ...

    @property
    def content(self) -> bytes:
        """Return the buffered response body."""
        ...

    def iter_bytes(self) -> Iterator[bytes]:
        """Yield the decoded body in chunks."""
        ...

    def read(self) -> bytes:
        """Read and return the complete response body."""
        ...


class _Request(Protocol):
    @property
    def url(self) -> object: ...
    @property
    def extensions(self) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class HttpSource:
    """What one outbound source may reach, and how: the whole of its policy."""

    name: str
    hosts: frozenset[str]
    """Exact HTTPS hosts."""
    connect_seconds: float
    read_seconds: float
    """The longest wait for a read, a write or, unless `pool_seconds` says else, a connection."""
    pool_seconds: float | None = None
    redirects: bool = True
    """Whether a redirect is followed, its target admitted as any other address."""
    per_second: float | None = None
    """The most requests a second, over all its hosts; None for one that has no pace of its own
    and keeps to what another source holds a host to."""
    domains: tuple[str, ...] = ()
    """Registered domains whose every host it admits: the model hub's alone, never a plugin's."""

    MARKET_HISTORY: ClassVar[HttpSource]
    MODEL_HUB: ClassVar[HttpSource]
    SEC: ClassVar[HttpSource]
    UNIVERSE: ClassVar[HttpSource]
    YAHOO_FINANCE: ClassVar[HttpSource]

    def admits(self, host: str | None) -> bool:
        """Whether this exact host is one of its own."""
        return host is not None and (
            host in self.hosts
            or any(host == domain or host.endswith(f".{domain}") for domain in self.domains)
        )


# The hub moves its delivery hosts under its own domains (a pack redirects to us.aws.cdn.hf.co),
# and every pack file is pinned by sha256.
HttpSource.MODEL_HUB = HttpSource(
    "model-hub", frozenset(), 30.0, 60.0, domains=("hf.co", "huggingface.co")
)
# SEC callers can lower or raise their request timeout, and lower the pace.
HttpSource.SEC = HttpSource(
    "sec",
    frozenset({"data.sec.gov", "efts.sec.gov", "www.sec.gov"}),
    15.0,
    15.0,
    redirects=False,
    per_second=5.0,
)
HttpSource.UNIVERSE = HttpSource(
    "universe", frozenset({"en.wikipedia.org"}), 10.0, 30.0, pool_seconds=10.0
)
HttpSource.YAHOO_FINANCE = HttpSource(
    "yfinance",
    frozenset(
        {
            "finance.yahoo.com",
            "query1.finance.yahoo.com",
            "query2.finance.yahoo.com",
            "fc.yahoo.com",
            "guce.yahoo.com",
            "consent.yahoo.com",
        }
    ),
    5.0,
    30.0,
)

HttpSource.MARKET_HISTORY = HttpSource(
    "market-history",
    frozenset({"getmarkethistory.com"}),
    5.0,
    15.0,
    redirects=False,
    per_second=0.5,
)


@dataclass(frozen=True, slots=True)
class SentKey:
    """A person's key for one host, and where it is sent: never in an address or a header this
    side of the send, so nothing that is logged, raised or kept has held it."""

    secret: Secret
    host: str
    """The one host it goes to; a request to another leaves without it."""
    name: str
    location: Literal["query", "header", "cookie", "library"]
    """`library` is no place in a request: a library's process is given it and sends it itself."""

    def spelled(self) -> list[bytes]:
        """The key as an answer or an address may spell it, the longest first."""
        value = self.secret.reveal()
        quoted = {quote(value), quote_plus(value)}
        lower = {re.sub("%[0-9A-F]{2}", lambda one: one[0].lower(), text) for text in quoted}
        in_json = {json.dumps(value)[1:-1], value.replace("/", "\\/")}
        spelled = {one.encode() for one in {value} | quoted | lower | in_json}
        return sorted(spelled, key=len, reverse=True)

    def hidden_bytes(self, body: bytes) -> bytes:
        """`body` with the key taken out by its value."""
        for one in self.spelled():
            body = body.replace(one, KEY_SHOWN.encode())
        return body

    def hidden(self, text: str) -> str:
        """`text` with the key taken out by its value."""
        return self.hidden_bytes(text.encode()).decode()


_BOTH_WAYS = 2  # socket.SHUT_RDWR
KEY_SHOWN = "KEY"
"""What stands where a key's value stood."""


class EgressRefusal(ValueError):
    """A named refusal checked before the transport reaches the network."""

    def __init__(self, code: str, detail: str) -> None:
        """Carry the stable code and its source into the refusal."""
        self.failure_code = code
        super().__init__(f"{code}: {detail}")


class EgressTransportError(RuntimeError):
    """A transport failure while opening or reading the response."""


class EgressTimeout(EgressTransportError, TimeoutError):
    """A transport time bound expired."""


class EgressUnreached(EgressTransportError, ConnectionError):
    """No connection to the host was made, so nothing was asked of it."""


class EgressEnded(EgressTransportError):
    """The session was ended from another thread while a request of it was out."""


_ENDS: ContextVar[float] = ContextVar("the_moment_every_send_ends_by", default=math.inf)
_LEFT: ContextVar[Callable[[], object] | None] = ContextVar("who_is_told_of_a_send", default=None)


@contextmanager
def sends_ending_by(moment: float, left: Callable[[], object] | None = None) -> Iterator[None]:
    """Until it is left, whatever this thread sends ends by `moment` on `time.monotonic`: each
    redirect, each wait for a turn and each read takes what is left of it. `left` is called as a
    request leaves, and never for one that is refused before."""
    ends, told = _ENDS.set(moment), _LEFT.set(left)
    try:
        yield
    finally:
        _LEFT.reset(told)
        _ENDS.reset(ends)


def send_deadline() -> float:
    """The common send deadline of this question, or infinity without a bounded caller."""
    return _ENDS.get()


def request_leaves() -> None:
    """Tell whoever bounds this thread's sends that a request leaves now."""
    if (left := _LEFT.get()) is not None:
        left()


def seconds_left(most: float, *, end: float = math.inf) -> float:
    """`most`, or less where this thread's sends must end sooner.

    Raises:
        EgressTimeout: None is left.
    """
    left = min(_ENDS.get(), end) - time.monotonic()
    if left <= 0.0:
        raise EgressTimeout("the time to ask in is over")
    return min(most, left)


def whole_wait(seconds: float, *, end: float = math.inf) -> float:
    """`seconds`, the wait for a request's turn, where this thread's sends may still leave after it.

    Raises:
        EgressTimeout: Its turn comes too late, so it is told of now.
    """
    if seconds_left(seconds, end=end) < seconds:
        raise EgressTimeout("the turn to ask comes after the time to ask in")
    return seconds


_CONNECTION_WINDOW = 18.0
_CONNECTION_PAUSE = 0.25


def retry_connection[T](
    ask: Callable[[int, float], T],
    interrupted: Callable[[Exception], bool],
    wait: Callable[[float], object],
) -> T:
    """Retry interrupted connections within a question's window, when the caller has one.

    Standalone source requests keep the transport's declared connection and pool limits.
    """
    end = send_deadline()
    if math.isfinite(end):
        end = min(end, time.monotonic() + _CONNECTION_WINDOW)
    for attempt in range(2):
        try:
            return ask(attempt, end)
        except Exception as error:
            if not interrupted(error) or end - time.monotonic() <= _CONNECTION_PAUSE:
                raise
            wait(_CONNECTION_PAUSE)
    return ask(2, end)


def connection_reset(error: BaseException) -> bool:
    """Recognize a reset through the transport's exception wrappers."""
    seen: set[int] = set()
    cause: BaseException | None = error
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, ConnectionResetError) or (
            isinstance(cause, OSError) and cause.errno in (errno.ECONNRESET, 10054)
        ):
            return True
        # The cURL SDK preserves the socket diagnosis in its error text.
        words = str(cause).casefold()
        if "connection reset by peer" in words or "connection was reset" in words:
            return True
        cause = cause.__cause__
    return False


def require_network(source: HttpSource) -> None:
    """Refuse an outbound source by name when networking is disabled."""
    if offline():
        raise EgressRefusal("egress.network_disabled", source.name)


def require_destination(source: HttpSource, url: str) -> None:
    """Admit a source's destination without DNS, including a redirect target."""
    require_network(source)
    require_address(source, url)


def require_address(source: HttpSource, url: str) -> None:
    """Refuse an address that is not HTTPS at one of the source's own hosts."""
    try:
        target = urlsplit(url)
        allowed = (
            target.scheme == "https"
            and source.admits(target.hostname)
            and target.port in (None, 443)
            and target.username is None
            and target.password is None
        )
    except ValueError:
        allowed = False
    if not allowed:
        raise EgressRefusal("egress.host_not_allowed", source.name)


def direct_session(factory: Callable[[], Any] | None = None) -> Any:
    """A Requests session, `factory`'s (an SDK's own) or a new one, that reads no proxy, netrc or
    certificate setting from the environment: a send it makes goes to its destination direct."""
    if factory is None:
        import requests  # lazy: only a sender that needs a direct session

        factory = requests.Session
    session = factory()
    session.trust_env = False
    return session


class HttpEgress:
    """Open one timed source session. A transport can be supplied for offline tests."""

    def __init__(
        self,
        source: HttpSource,
        *,
        headers: Mapping[str, str] | None = None,
        timeout_seconds: float | None = None,
        transport: Any = None,
        key: SentKey | None = None,
        admitted: Callable[[], bool] | None = None,
        per_second: float | None = None,
        pace: Pace = PACE,
        sleep: Callable[[float], object] | None = None,
        count_retry: Callable[[], None] | None = None,
    ) -> None:
        """Open a session for the selected source and its timeout.

        Args:
            source: Its policy.
            headers: Sent with every request.
            timeout_seconds: Its caller's own bound in place of the source's.
            transport: What sends, in place of the network.
            key: The person's key, added as each request to its host leaves.
            admitted: Whether its owner's own yes still holds, read when each request's turn has
                come and before it leaves.
            per_second: A lower pace than the source's.
            pace: The gate its starts are taken from, the process's own unless given.
            sleep: Waits for a start; `end` cuts the default's wait short.
            count_retry: Counts a fresh attempt against the caller's source allowance.
        """
        import httpx  # lazy: only a source opening an HTTP session needs its backend.

        connect, read = source.connect_seconds, source.read_seconds
        pool = read if source.pool_seconds is None else source.pool_seconds
        if timeout_seconds is not None:
            if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
                raise EgressRefusal("egress.timeout_invalid", source.name)
            connect = pool = read = timeout_seconds
        self._source, self._key, self._admitted = source, key, admitted
        rate = source.per_second if per_second is None else per_second
        self._interval = 0.0 if rate is None else 1.0 / rate
        self._pace, self._count_retry = pace, count_retry
        self._ended = Event()
        self._sleep = self._ended.wait if sleep is None else sleep
        self._sockets: list[Any] = []
        cookies = None
        if key is not None:
            # An answer's cookie may hold the key, and a cookie goes to more hosts than one.
            cookies = CookieJar(policy=DefaultCookiePolicy(allowed_domains=[]))

        def client(jar: CookieJar | None) -> httpx.Client:
            return httpx.Client(
                headers=headers,
                timeout=httpx.Timeout(read, connect=connect, pool=pool),
                follow_redirects=source.redirects,
                transport=transport if key is None else _keyed(transport, key),
                cookies=jar,
                trust_env=False,
                event_hooks={"request": [self._before_send]},
            )

        self._client = client(cookies)
        self._fresh = client if transport is None else None
        self._pace.join(source.hosts, self._interval)

    def _before_send(self, request: _Request) -> None:
        # HTTPX runs the request hook on the normalized URL before every send in its redirect loop.
        url = str(request.url)
        require_destination(self._source, url)
        host = urlsplit(url).hostname or ""
        end = request.extensions.get("connect_ends") or math.inf
        self._pace.take(
            host,
            partial(self._permitted, end),
            self._source.hosts,
            self._interval,
            partial(self._wait, end=end),
        )
        bounds = request.extensions.get("timeout", {})
        request.extensions["timeout"] = {
            phase: seconds_left(math.inf if most is None else most, end=end)
            if phase in {"connect", "pool"}
            else (most if most is None else seconds_left(most))
            for phase, most in bounds.items()
        }
        if request.extensions.pop("connection_retry", False) and self._count_retry is not None:
            self._count_retry()
        request_leaves()

    def _wait(self, seconds: float, *, end: float = math.inf) -> object:
        return self._sleep(whole_wait(seconds, end=end))

    def _permitted(self, end: float) -> None:
        """Refuse a request that may not leave now, whatever held when it was asked for."""
        if self._ended.is_set():
            raise EgressEnded(self._source.name)
        require_network(self._source)
        if self._admitted is not None and not self._admitted():
            raise EgressRefusal("egress.network_disabled", self._source.name)
        seconds_left(0.0, end=end)  # last, since its owner's yes takes time to read

    @contextmanager
    def stream(
        self, url: str, *, headers: Mapping[str, str] | None = None
    ) -> Iterator[HttpResponse]:
        """Read a GET response without buffering its body."""
        import httpx  # lazy: translate backend failures only when reading an outbound response.

        def interrupted(error: Exception) -> bool:
            return isinstance(error, httpx.ConnectTimeout) or (
                isinstance(error, (httpx.ConnectError, httpx.ReadError, httpx.WriteError))
                and connection_reset(error)
            )

        with ExitStack() as response_scope:

            def open_response(attempt: int, end: float) -> HttpResponse:
                with ExitStack() as opening:
                    client = self._client
                    if attempt and self._fresh is not None:
                        client = opening.enter_context(self._fresh(client.cookies.jar))
                    response = opening.enter_context(
                        client.stream(
                            "GET",
                            url,
                            headers=headers,
                            extensions={
                                "trace": partial(self._watch, end=end),
                                "connect_ends": end,
                                "connection_retry": bool(attempt),
                            },
                        )
                    )
                    response_scope.enter_context(opening.pop_all())
                    return response

            try:
                yield retry_connection(open_response, interrupted, self._wait)
            except httpx.HTTPError as exc:
                failed = self._failed(exc, timed_out=isinstance(exc, httpx.TimeoutException))
                raise failed from (exc if self._key is None else None)  # its words may hold the key

    def _failed(self, error: Exception, *, timed_out: bool) -> EgressTransportError:
        """The one maker of a transport failure's words, which hold no key."""
        if self._ended.is_set():
            return EgressEnded(self._source.name)
        words = str(error) if self._key is None else self._key.hidden(str(error))
        return EgressTimeout(words) if timed_out else EgressTransportError(words)

    def _watch(self, event: str, info: dict[str, Any], *, end: float) -> None:
        """Bound connection phases and hold the opened socket for cancellation."""
        if event == "connection.connect_tcp.started":
            # HTTP Core uses these arguments as soon as the trace callback returns.
            timeout = info["timeout"]
            info["timeout"] = seconds_left(math.inf if timeout is None else timeout, end=end)
        if event in ("connection.connect_tcp.complete", "connection.start_tls.complete"):
            _keep_to_the_time(info["return_value"], connect_end=end)
            held = info["return_value"].get_extra_info("socket")
            if held is not None:
                self._sockets.append(held)
        if self._ended.is_set() and event.endswith("send_request_headers.started"):
            raise EgressEnded(self._source.name)

    def end(self) -> None:
        """End what is out, from any thread: a wait for a start, or a read of an answer, returns at
        once and nothing more is sent."""
        self._ended.set()
        for held in list(self._sockets):
            with suppress(OSError):
                held.shutdown(_BOTH_WAYS)

    def get(self, url: str) -> HttpResponse:
        """Read a complete GET response."""
        with self.stream(url) as response:
            response.read()
            return response

    def close(self) -> None:
        """Release the transport, any open connections and its hold on its hosts' pace."""
        if not self._client.is_closed:
            self._pace.leave(self._source.hosts, self._interval)
        self._client.close()

    def __enter__(self) -> Self:
        """Return the open session."""
        return self

    def __exit__(self, *_: object) -> None:
        """Release the session after the caller leaves its scope."""
        self.close()


def _keep_to_the_time(line: Any, *, connect_end: float) -> None:
    """Recheck the connection deadline for TLS and the request deadline for each read."""

    def kept(wait: Callable[..., Any], end: float = math.inf) -> Callable[..., Any]:
        def within(*of: Any, timeout: float | None = None, **how: Any) -> Any:
            try:
                if timeout is not None or end != math.inf:
                    timeout = seconds_left(math.inf if timeout is None else timeout, end=end)
            except EgressTimeout:
                if end != math.inf:
                    line.close()
                raise
            return wait(*of, timeout=timeout, **how)

        return within

    line.read = kept(line.read)
    line.write = kept(line.write)
    line.start_tls = kept(line.start_tls, end=connect_end)


def _keyed(transport: Any, key: SentKey) -> Any:
    """`transport`, or the network's own, with `key` added to each request to its host as it
    leaves. The caller's request, which httpx logs and its errors carry, never holds it."""
    import httpx  # lazy: only a session with a key

    inner = httpx.HTTPTransport(trust_env=False) if transport is None else transport

    class Keyed:
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.host != key.host:
                return inner.handle_request(request)
            value = key.secret.reveal()
            url, headers = request.url, request.headers.copy()
            if key.location == "query":
                url = url.copy_set_param(key.name, value)
            elif key.location == "header":
                headers[key.name] = value
            else:
                headers["Cookie"] = f"{key.name}={value}"
            return inner.handle_request(
                httpx.Request(
                    request.method,
                    url,
                    headers=headers,
                    stream=request.stream,
                    extensions=request.extensions,
                )
            )

        def close(self) -> None:
            inner.close()

    return Keyed()
