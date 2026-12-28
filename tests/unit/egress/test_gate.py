"""Which of another program's connections its one way out makes."""

from __future__ import annotations

from base64 import b64encode

import pytest

from alphalattice.kernel.egress import EgressRefusal, HttpSource
from alphalattice.kernel.egress.gate import holds_token, named_host

TEST_SOURCE = "src/alphalattice/kernel/egress/gate.py"
NAMED = "good.example.org"
SOURCE = HttpSource("mine", frozenset({NAMED}), 5.0, 5.0, redirects=False)


@pytest.mark.proves("egress.a_program_reaches_its_named_hosts_alone")
def test_a_sealed_connection_to_a_named_host_is_the_one_that_is_made() -> None:
    """Its name is read whatever its case."""
    for host in (NAMED, NAMED.upper()):
        assert named_host(f"CONNECT {host}:443 HTTP/1.1\r\n\r\n".encode(), SOURCE) == NAMED


@pytest.mark.proves("egress.a_program_reaches_its_named_hosts_alone")
@pytest.mark.parametrize(
    "line",
    [
        "CONNECT other.example.org:443 HTTP/1.1",
        f"CONNECT {NAMED}:80 HTTP/1.1",
        f"GET http://{NAMED}/ HTTP/1.1",
        f"GET {NAMED}:443 HTTP/1.1",
        f"CONNECT {NAMED}.other.org:443 HTTP/1.1",
        f"CONNECT {NAMED}:443",
        "CONNECT",
        "",
    ],
    ids=[
        "another-host",
        "another-port",
        "in-the-clear",
        "another-method",
        "a-longer-name",
        "no-version",
        "one-word",
        "nothing",
    ],
)
def test_anything_else_is_refused_by_name(line: str) -> None:
    """Another host, another port, a request in the clear, or nonsense."""
    with pytest.raises(EgressRefusal, match="mine") as refused:
        named_host(f"{line}\r\n\r\n".encode(), SOURCE)
    assert refused.value.failure_code == "egress.host_not_allowed"


@pytest.mark.proves("egress.a_program_reaches_its_named_hosts_alone")
def test_another_program_of_this_machine_is_not_let_in() -> None:
    """The run's own token opens the gate, however its line is spelled; none, another's or one
    cut short does not."""

    def head(*lines: str) -> bytes:
        return "\r\n".join([f"CONNECT {NAMED}:443 HTTP/1.1", *lines, "", ""]).encode()

    def login(token: str) -> str:
        return b64encode(f"run:{token}".encode()).decode()

    assert holds_token(head("Host: x", f"Proxy-Authorization: Basic {login('mine')}"), "mine")
    assert holds_token(head(f"proxy-authorization:Basic {login('mine')} "), "mine")
    for lines in ([], [f"Authorization: Basic {login('mine')}"]):
        assert not holds_token(head(*lines), "mine")
    for token in ("another", "min", ""):
        assert not holds_token(head(f"Proxy-Authorization: Basic {login(token)}"), "mine")
