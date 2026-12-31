"""How the market SDK's session meets a line that is down."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from time import monotonic
from types import SimpleNamespace

import httpcore
import httpx
import pytest

from alphalattice.kernel.egress import (
    EgressRefusal,
    EgressTimeout,
    EgressUnreached,
    HttpEgress,
    HttpSource,
    Pace,
    sends_ending_by,
    yahoo,
    yahoo_session,
)

TEST_SOURCE = "src/alphalattice/kernel/egress/yahoo.py"
CHART = "https://query1.finance.yahoo.com/v8/finance/chart/AAPL"
OTHER_CHART = "https://query2.finance.yahoo.com/v8/finance/chart/AAPL"
COOKIE = "https://fc.yahoo.com/"


class Session:
    """The SDK's session, whose sends end as a case says."""

    ends: Exception | str
    sent: list[tuple[str, object]]
    cookies: object
    close: Callable[[], None]

    def request(self, _method: str, url: str, *, timeout: object, **_: object) -> SimpleNamespace:
        """A redirect to `ends`, or the failure it is."""
        self.sent.append((url, timeout))
        if isinstance(self.ends, Exception):
            raise self.ends
        headers = {"location": self.ends}
        return SimpleNamespace(url=url, status_code=302, headers=headers, close=lambda: None)


@pytest.fixture(autouse=True)
def _made_up_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every answer here is this file's own; the suite's offline switch would refuse to ask."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")


def _session(ends: Exception | str, now: list[float] | None = None) -> Session:
    made = Session()
    made.ends, made.sent = ends, []
    clock = now or [0.0]
    return yahoo_session(lambda: made, clock=lambda: clock[0])


@pytest.mark.proves("egress.a_dead_line_is_told_soon")
@pytest.mark.parametrize(
    ("error", "rotates"),
    [
        pytest.param(ConnectionRefusedError("refused"), False, id="refused"),
        pytest.param(TimeoutError("curl: (28) Connection timed out after 5 s"), True, id="timeout"),
        pytest.param(ConnectionResetError("reset"), True, id="reset"),
    ],
)
def test_a_host_that_is_not_reached_is_tried_once_in_a_while(
    error: Exception, rotates: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Connect once per origin, including when multiple companies ask within a question."""
    waited: list[float] = []
    monkeypatch.setattr(yahoo, "pause", waited.append)
    now = [0.0]
    monkeypatch.setattr(yahoo, "monotonic", lambda: now[0])
    monkeypatch.setattr(
        "alphalattice.kernel.egress.http.time", SimpleNamespace(monotonic=lambda: now[0])
    )
    session = _session(error, now)
    with sends_ending_by(20.0):
        for _ in range(20):
            for url in (COOKIE, CHART):
                with pytest.raises(EgressUnreached):
                    session.request("GET", url, timeout=9)
        assert session.sent == [
            (COOKIE, (2.0, 7.0)),
            (CHART, (4.375, 4.625)),
            *([(OTHER_CHART, (5.0, 4.0))] if rotates else []),
        ]
        assert waited == ([0.25] if rotates else [])
        now[0] = 11.0
        with pytest.raises(EgressUnreached):
            session.request("GET", COOKIE)
        assert len(session.sent) == 2 + int(rotates)
    with pytest.raises(EgressUnreached):
        session.request("GET", COOKIE, timeout=1)
    assert session.sent[-1] == (COOKIE, 1)


@pytest.mark.proves("egress.a_dead_line_is_told_soon")
@pytest.mark.parametrize("cookies_fail", [False, True], ids=["has-crumb", "no-cookies"])
@pytest.mark.parametrize("twin_answers", [False, True], ids=["both-down", "twin-answers"])
def test_chart_addresses_share_time_after_cookie_requests(
    monkeypatch: pytest.MonkeyPatch, cookies_fail: bool, twin_answers: bool
) -> None:
    """Share one connection budget across twenty names and reserve time for a second address."""
    now = 0.0
    starts: list[tuple[str, float, float]] = []

    def clock() -> float:
        return now

    def wait(seconds: float) -> None:
        nonlocal now
        now += seconds

    class Timed(Session):
        def request(
            self, _method: str, url: str, *, timeout: object, **_: object
        ) -> SimpleNamespace:
            assert isinstance(timeout, tuple)
            connecting, total = timeout
            starts.append((url, now, connecting))
            if url == OTHER_CHART and twin_answers:
                wait(0.05)
                assert connecting + total == pytest.approx(20.0 - starts[-1][1])
                return SimpleNamespace(url=url, status_code=200, headers={})
            wait(connecting)
            raise TimeoutError("connection timed out")

    monkeypatch.setattr(yahoo, "monotonic", clock)
    monkeypatch.setattr(yahoo, "pause", wait)
    monkeypatch.setattr(yahoo, "PACE", Pace(clock))
    monkeypatch.setattr("alphalattice.kernel.egress.http.time", SimpleNamespace(monotonic=clock))
    native = Timed()
    session = yahoo_session(lambda: native, clock=clock)
    cookie_hosts = [COOKIE, "https://guce.yahoo.com/consent"] if cookies_fail else []
    with sends_ending_by(20.0):
        for url in cookie_hosts:
            with pytest.raises(EgressUnreached):
                session.request("GET", url)
        if twin_answers:
            assert session.request("GET", CHART).status_code == 200
            assert now < 9.0
        else:
            for _ in range(20):
                with pytest.raises(EgressUnreached):
                    session.request("GET", CHART)
            assert now == pytest.approx(9.0)
    assert [url for url, _, _ in starts] == [*cookie_hosts, CHART, OTHER_CHART]
    each_chart = 2.375 if cookies_fail else 4.375
    assert [bound for _, _, bound in starts] == [*[2.0] * len(cookie_hosts), each_chart, each_chart]


@pytest.mark.proves("egress.a_dead_line_is_told_soon")
def test_a_connection_timeout_can_be_followed_by_an_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    original, fresh = Session(), Session()
    original.ends, original.sent = TimeoutError("Connection timed out"), []
    fresh.ends, fresh.sent = "", []
    jar, closed = object(), []
    original.cookies = SimpleNamespace(jar=jar)
    fresh.close = lambda: closed.append(True)
    sessions = iter((original, fresh))
    waited: list[float] = []
    monkeypatch.setattr(yahoo, "pause", waited.append)
    session = yahoo_session(lambda: next(sessions))
    session.request("GET", CHART)
    assert [url for url, _ in original.sent] == [CHART]
    assert [url for url, _ in fresh.sent] == [OTHER_CHART]
    assert fresh.cookies is jar and closed == [True]
    assert waited == [0.25]


@pytest.mark.proves("egress.a_dead_line_is_told_soon")
@pytest.mark.parametrize("interrupted", [True, False], ids=["reset", "no-dns"])
def test_a_public_source_retry_keeps_the_sources_pace_and_count(
    interrupted: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    now, sends, retries = [0.0], [], []
    monkeypatch.setattr(
        "alphalattice.kernel.egress.http.time", SimpleNamespace(monotonic=lambda: now[0])
    )
    pace = Pace(lambda: now[0])
    source = HttpSource("public", frozenset({"data.example.org"}), 5.0, 30.0, per_second=0.5)

    def read(_: httpx.Request) -> httpx.Response:
        sends.append(now[0])
        if len(sends) == 1:
            if interrupted:
                raise httpx.ReadError("connection reset by peer")
            raise httpx.ConnectError("no name")
        return httpx.Response(200)

    with HttpEgress(
        source,
        transport=httpx.MockTransport(read),
        pace=pace,
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
        count_retry=lambda: retries.append(now[0]),
    ) as client:
        url = "https://data.example.org/"
        if interrupted:
            assert client.get(url).status_code == 200
            assert sends == [0.0, 2.0] and retries == [2.0]
        else:
            with pytest.raises(RuntimeError, match="no name"):
                client.get(url)
            assert sends == [0.0] and not retries and now[0] == 0.0


@pytest.mark.proves("egress.every_send_of_a_question_ends_by_one_moment")
def test_a_redirect_and_a_turn_take_what_is_left_of_the_time() -> None:
    """A send's bounds are no longer than what is left, and one whose turn is later never leaves."""
    bounds: list[dict[str, float]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        bounds.append(request.extensions["timeout"])
        return httpx.Response(302, headers={"location": "/end"})

    policy = HttpSource("one", frozenset({"a.example.org"}), 0.1, 90.0, per_second=0.01)
    transport, began = httpx.MockTransport(answer), monotonic()
    with (
        HttpEgress(policy, transport=transport, pace=Pace()) as client,
        sends_ending_by(monotonic() + 0.3),
        pytest.raises(EgressTimeout),
    ):
        client.get("https://a.example.org/")
    assert monotonic() - began < 30.0
    (first,) = bounds
    assert first["connect"] == 0.1 and 0.0 < first["read"] <= 0.3


@pytest.mark.proves("egress.every_send_of_a_question_ends_by_one_moment")
def test_a_connection_does_not_wait_for_a_turn_outside_its_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now, waits, sent = [0.0], [], []

    def clock() -> float:
        return now[0]

    monkeypatch.setattr("alphalattice.kernel.egress.http.time", SimpleNamespace(monotonic=clock))
    source = HttpSource("public", frozenset({"a.example.org"}), 12.0, 30.0, per_second=1.0 / 21)

    def wait(seconds: float) -> None:
        waits.append(seconds)
        now[0] += seconds

    def respond(request: httpx.Request) -> httpx.Response:
        sent.append(request.url)
        return httpx.Response(200)

    with (
        HttpEgress(
            source, transport=httpx.MockTransport(respond), pace=Pace(clock), sleep=wait
        ) as client,
        sends_ending_by(clock() + 30.0),
    ):
        assert client.get("https://a.example.org/").status_code == 200
        with pytest.raises(EgressTimeout):
            client.get("https://a.example.org/")
    assert len(sent) == 1 and waits == [] and now[0] == 0.0


@pytest.mark.proves("egress.every_send_of_a_question_ends_by_one_moment")
@pytest.mark.parametrize("left", [30.0, -1.0], ids=["its-turn-comes-later", "none-is-left"])
def test_a_request_that_never_leaves_takes_no_turn(
    monkeypatch: pytest.MonkeyPatch, left: float
) -> None:
    """It is told of at once, and the next asker of its host waits from the last that was sent."""
    now, waited, gate = [0.0], [], Pace(lambda: now[0])
    host = "query1.finance.yahoo.com"
    monkeypatch.setattr(yahoo, "PACE", gate)
    monkeypatch.setattr(yahoo, "pause", waited.append)
    policy = HttpSource("slow", frozenset({host}), 1.0, 1.0, per_second=0.01)
    transport = httpx.MockTransport(lambda _: httpx.Response(200))
    market = _session("https://www.yahoo.com/")
    with HttpEgress(policy, transport=transport, pace=gate, sleep=waited.append) as slow:
        slow.get(CHART)
        now[0] = 0.0 if left > 0.0 else 200.0
        with sends_ending_by(monotonic() + left):
            for ask in (slow.get, lambda url: market.request("GET", url)):
                with pytest.raises(EgressTimeout):
                    ask(CHART)
        assert (waited, market.sent) == ([], [])
        now[0] = 100.0
        slow.get(CHART)
    assert waited == []


@pytest.mark.proves("egress.every_send_of_a_question_ends_by_one_moment")
def test_a_yes_that_is_read_past_the_moment_takes_no_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its owner's yes takes the rest of the time to read, so the request does not leave and the
    next one waits for none."""
    now, waited, left = [0.0], [], []

    def slowly() -> bool:
        now[0] += 10.0
        return True

    monkeypatch.setattr(
        "alphalattice.kernel.egress.http.time", SimpleNamespace(monotonic=lambda: now[0])
    )
    policy = HttpSource("one", frozenset({"a.example.org"}), 1.0, 1.0, per_second=0.01)
    transport = httpx.MockTransport(lambda _: httpx.Response(200))
    gate = Pace(lambda: now[0])
    with HttpEgress(
        policy, transport=transport, admitted=slowly, pace=gate, sleep=waited.append
    ) as client:
        with sends_ending_by(5.0, partial(left.append, 1)), pytest.raises(EgressTimeout):
            client.get("https://a.example.org/")
        assert left == []
        with sends_ending_by(50.0, partial(left.append, 2)):
            client.get("https://a.example.org/")
    assert (waited, left) == ([], [2])


class _Line:
    """A host's connection that gives its reply in drops, each soon and all of them never."""

    def __init__(self, whole: bytes) -> None:
        self.now, self.whole, self.bounds = 0.0, whole, []

    def monotonic(self) -> float:
        """The clock, which each wait for a drop moves."""
        return self.now

    def get_extra_info(self, _: str) -> None:
        return None

    def start_tls(self, **_: object) -> _Line:
        return self

    def write(self, _: bytes, timeout: float) -> None:
        return None

    def read(self, _: int, timeout: float) -> bytes:
        """What is whole of the reply at first, then a drop of what follows it."""
        self.bounds.append(timeout)
        self.now += 4.0
        came, self.whole = self.whole, b""
        return came or (b"x" if self.now < 400.0 else b"")

    def close(self) -> None:
        return None


@pytest.mark.proves("egress.every_send_of_a_question_ends_by_one_moment")
@pytest.mark.parametrize("handshake", [10.0, 5.0], ids=["tls-overruns", "established-response"])
def test_tcp_and_tls_share_the_connection_window(
    monkeypatch: pytest.MonkeyPatch, handshake: float
) -> None:
    connect_bounds: list[float] = []

    class Connection(_Line):
        def start_tls(self, *, timeout: float, **_: object) -> _Line:
            connect_bounds.append(timeout)
            self.now += min(timeout, handshake)
            if timeout < handshake:
                raise httpcore.ConnectTimeout("TLS did not finish")
            return self

    line = Connection(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")

    def connect_tcp(*_: object, timeout: float, **_connection: object) -> _Line:
        connect_bounds.append(timeout)
        line.now += 12.0
        return line

    monkeypatch.setattr("httpcore.SyncBackend.connect_tcp", connect_tcp)
    monkeypatch.setattr("alphalattice.kernel.egress.http.time", line)
    source = HttpSource("public", frozenset({"a.example.org"}), 12.0, 30.0)
    with (
        HttpEgress(source, pace=Pace(line.monotonic)) as client,
        sends_ending_by(line.monotonic() + 60.0),
    ):
        if handshake == 10.0:
            with pytest.raises(EgressTimeout):
                client.get("https://a.example.org/")
            assert line.now == 18.0 and line.bounds == []
        else:
            assert client.get("https://a.example.org/").status_code == 200
            assert line.now == 21.0 and line.bounds == [30.0]
    assert connect_bounds == [12.0, 6.0]


@pytest.mark.proves("egress.every_send_of_a_question_ends_by_one_moment")
@pytest.mark.parametrize(
    "whole",
    [
        pytest.param(b"HTTP/1.1 200 OK\r\nA: ", id="headers"),
        pytest.param(b"HTTP/1.1 200 OK\r\nContent-Length: 9000\r\n\r\n", id="body"),
        pytest.param(
            b"HTTP/1.1 302 Found\r\nLocation: /end\r\nContent-Length: 9000\r\n\r\n",
            id="redirect",
        ),
    ],
)
def test_a_request_that_is_out_ends_at_its_moment(
    monkeypatch: pytest.MonkeyPatch, whole: bytes
) -> None:
    """Each wait for a part of the reply takes what is left, and once none is left none begins."""
    line = _Line(whole)
    monkeypatch.setattr("httpcore.SyncBackend.connect_tcp", lambda *_, **__: line)
    monkeypatch.setattr("alphalattice.kernel.egress.http.time", line)
    policy = HttpSource("one", frozenset({"a.example.org"}), 9.0, 9.0)
    with (
        HttpEgress(policy, pace=Pace(line.monotonic)) as client,
        sends_ending_by(10.0),
        pytest.raises(EgressTimeout),
    ):
        client.get("https://a.example.org/")
    assert line.bounds == [9.0, 6.0, 2.0]


@pytest.mark.proves("egress.every_send_of_a_question_ends_by_one_moment")
def test_a_send_near_the_end_of_its_time_judges_no_line() -> None:
    """Too little was left to tell a dead line from a slow one, so the next asker tries it."""
    session = _session(TimeoutError("curl: (28) Connection timed out"))
    with sends_ending_by(monotonic() + 3.0), pytest.raises(EgressTimeout):
        session.request("GET", CHART, timeout=9)
    ((_, bound),) = session.sent
    assert 0.0 < bound <= 3.0
    with sends_ending_by(monotonic() - 1.0), pytest.raises(EgressTimeout):
        session.request("GET", CHART)
    with pytest.raises(EgressUnreached):
        session.request("GET", CHART)
    assert len(session.sent) == 3


@pytest.mark.proves("egress.a_dead_line_is_told_soon")
def test_an_answer_that_comes_late_is_no_dead_line() -> None:
    """The host was reached, so its error stands as it is and it is asked again."""
    session = _session(TimeoutError("curl: (28) Operation timed out after 9 s"))
    for _ in range(2):
        with pytest.raises(TimeoutError) as late:
            session.request("GET", CHART)
        assert not isinstance(late.value, EgressUnreached)
    assert len(session.sent) == 2


@pytest.mark.proves("egress.a_dead_line_is_told_soon")
def test_the_way_to_a_cookie_ends_where_it_leaves_our_hosts() -> None:
    """The SDK is handed the redirect, which holds no cookie; no other request may leave them."""
    session = _session("https://www.yahoo.com/?guccounter=1")
    assert session.request("GET", COOKIE).status_code == 302
    with pytest.raises(EgressRefusal):
        session.request("GET", CHART)
    assert [url for url, _ in session.sent] == [COOKIE, CHART]
