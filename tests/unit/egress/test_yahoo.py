"""How the market SDK's session meets a line that is down."""

from __future__ import annotations

from time import monotonic
from types import SimpleNamespace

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
    yahoo_session,
)

TEST_SOURCE = "src/alphalattice/kernel/egress/yahoo.py"
CHART, COOKIE = "https://query1.finance.yahoo.com/", "https://fc.yahoo.com/"
OTHER_CHART = "https://query2.finance.yahoo.com/"


class Session:
    """The SDK's session, whose sends end as a case says."""

    ends: Exception | str
    sent: list[tuple[str, object]]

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
    "error",
    [ConnectionRefusedError("refused"), TimeoutError("curl: (28) Connection timed out after 5 s")],
    ids=("refused", "no-connection-in-time"),
)
def test_a_host_that_is_not_reached_is_tried_once_in_a_while(error: Exception) -> None:
    """Connecting has a bound of its own, shorter for a cookie. The next asker of a chart is told
    at once at either host; the cookie's is still tried, and a little later the first is too."""
    now = [0.0]
    session = _session(error, now)
    for url in (CHART, OTHER_CHART, COOKIE):
        with pytest.raises(EgressUnreached):
            session.request("GET", url, timeout=9)
    assert session.sent == [(CHART, (5.0, 4.0)), (COOKIE, (2.0, 7.0))]
    now[0] = 11.0
    with pytest.raises(EgressUnreached):
        session.request("GET", CHART, timeout=1)
    assert session.sent[2:] == [(CHART, 1)]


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
        sends_ending_by(began + 0.3),
        pytest.raises(EgressTimeout),
    ):
        client.get("https://a.example.org/")
    assert monotonic() - began < 30.0
    (first,) = bounds
    assert first["connect"] == 0.1 and 0.0 < first["read"] <= 0.3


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
    assert len(session.sent) == 2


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
