"""One pace for each host, whoever asks it."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from alphalattice.kernel.egress import (
    EgressRefusal,
    HttpEgress,
    HttpSource,
    Pace,
    pace,
    yahoo,
    yahoo_session,
)

TEST_SOURCE = "src/alphalattice/kernel/egress/pace.py"


@pytest.fixture(autouse=True)
def _made_up_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every answer here is this file's own; the suite's offline switch would refuse to ask."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "0")


@pytest.mark.proves("egress.two_sources_on_one_host_share_its_pace")
def test_two_sources_on_one_host_share_its_pace() -> None:
    """The second asker of a host waits for the first, whoever it is; another host does not."""
    now, waited = [0.0], []

    def wait(seconds: float) -> None:
        waited.append(round(seconds, 3))
        now[0] += seconds

    gate = Pace(lambda: now[0])

    def egress(name: str, *hosts: str) -> HttpEgress:
        policy = HttpSource(name, frozenset(hosts), 1.0, 1.0, redirects=False, per_second=2.0)
        answer = httpx.MockTransport(lambda _: httpx.Response(200, json=[]))
        return HttpEgress(policy, transport=answer, pace=gate, sleep=wait)

    one, two = egress("one", "a.example.org"), egress("two", "a.example.org", "b.example.org")
    for client, host in ((one, "a"), (two, "a"), (two, "b"), (one, "a")):
        with client.stream(f"https://{host}.example.org/") as answered:
            assert answered.status_code == 200

    assert waited == [0.5, 0.5]


@pytest.mark.proves("egress.two_sources_on_one_host_share_its_pace")
def test_the_slowest_source_holds_its_host_for_everyone(monkeypatch: pytest.MonkeyPatch) -> None:
    """While a slow source is open, and for its interval after its last request, a faster one, one
    with no pace and the market's own session each keep to it; then the host is as before."""
    now, waited, sent = [0.0], [], []

    def wait(seconds: float) -> None:
        waited.append(round(seconds, 3))
        now[0] += seconds

    class Session:
        """The market SDK's session, whose sends this file answers."""

        def request(self, method: str, url: str, **_: object) -> httpx.Response:
            """Answer at once."""
            sent.append((method, url))
            return httpx.Response(200)

    gate, host = Pace(lambda: now[0]), "query1.finance.yahoo.com"
    monkeypatch.setattr(yahoo, "PACE", gate)
    monkeypatch.setattr(pace, "pause", wait)
    market = yahoo_session(Session)
    answer = httpx.MockTransport(lambda _: httpx.Response(200, json=[]))

    def egress(name: str, rate: float | None) -> HttpEgress:
        policy = HttpSource(name, frozenset({host}), 1.0, 1.0, per_second=rate)
        return HttpEgress(policy, transport=answer, pace=gate, sleep=wait)

    slow, fast, free = egress("slow", 0.5), egress("fast", 10.0), egress("free", None)
    for client in (slow, fast, fast, free):
        client.get(f"https://{host}/")
    market.request("GET", f"https://{host}/")
    slow.close()
    fast.get(f"https://{host}/")
    fast.get(f"https://{host}/")
    fast.close()
    market.request("GET", f"https://{host}/")
    market.request("GET", f"https://{host}/")

    assert (waited, len(sent)) == ([2.0, 2.0, 2.0, 2.0, 2.0, 0.1, 0.1], 3)


@pytest.mark.proves("egress.two_sources_on_one_host_share_its_pace")
def test_a_request_that_waits_keeps_to_what_its_host_is_held_to_when_it_leaves() -> None:
    """A slower source that opens during its wait holds it too, and one that is stopped as it waits
    leaves nothing for the next to wait for."""
    now, waited, stopped = [0.0], [], [False]
    gate = Pace(lambda: now[0])

    def leaves() -> None:
        if stopped[0]:
            raise EgressRefusal("egress.network_disabled", "stopped")

    def joined(seconds: float) -> None:
        if not waited:
            gate.join(["a"], 5.0)
        waited.append(round(seconds, 3))
        now[0] += seconds

    def stop(seconds: float) -> None:
        now[0] += seconds
        stopped[0] = True

    gate.take("a", leaves, seconds=1.0)
    gate.take("a", leaves, seconds=1.0, wait=joined)
    assert (waited, now[0]) == ([1.0, 4.0], 5.0)
    with pytest.raises(EgressRefusal):
        gate.take("a", leaves, seconds=1.0, wait=stop)
    stopped[0], waited[:] = False, []
    gate.take("a", leaves, seconds=1.0, wait=joined)
    assert waited == [] and now[0] == 10.0


@pytest.mark.proves("egress.two_sources_on_one_host_share_its_pace")
def test_of_two_that_wake_together_one_leaves_and_the_other_waits_again() -> None:
    """The start they both waited for is given once."""
    now, left = [0.0], []
    gate = Pace(lambda: now[0])

    def leave(name: str, wait: Callable[[float], object]) -> None:
        gate.take("a", lambda: None, seconds=1.0, wait=wait)
        left.append((name, now[0]))

    def pass_time(seconds: float) -> None:
        now[0] += seconds

    def beside(seconds: float) -> None:
        pass_time(seconds)
        if len(left) == 1:  # the second wakes at the same moment, and is first at the gate
            leave("second", pass_time)

    leave("first", pass_time)
    leave("third", beside)
    assert left == [("first", 0.0), ("second", 1.0), ("third", 2.0)]


@pytest.mark.proves("egress.two_sources_on_one_host_share_its_pace")
def test_a_yes_that_lapses_while_a_request_waits_stops_it() -> None:
    """The owner's yes is read when the request's turn has come, not when it was asked for."""
    now, open_, sent = [0.0], [True], []

    def wait(seconds: float) -> None:
        now[0] += seconds
        open_[0] = False

    def serve(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json=[])

    policy = HttpSource("one", frozenset({"a.example.org"}), 1.0, 1.0, per_second=1.0)
    client = HttpEgress(
        policy,
        transport=httpx.MockTransport(serve),
        admitted=lambda: open_[0],
        pace=Pace(lambda: now[0]),
        sleep=wait,
    )
    client.get("https://a.example.org/")
    with pytest.raises(EgressRefusal, match=r"egress\.network_disabled"):
        client.get("https://a.example.org/")

    assert len(sent) == 1
