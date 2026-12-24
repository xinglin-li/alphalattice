"""A capped wait observes the last interval through the CLI, with no wall-clock delay."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts import waits
from alphalattice.interface.local_application import cli, client


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0
        self.sleeps.append(seconds)
        self.now += seconds


def _fake_time(monkeypatch: pytest.MonkeyPatch, clock: _Clock) -> None:
    """The client's clock and sleep, and the wait clock bound at import, all read the fake."""
    monkeypatch.setattr(client.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(client.time, "sleep", clock.sleep)
    monkeypatch.setattr(waits, "clock", clock.monotonic)


def host_sleeps(host: _Host) -> list[float]:
    """The waits the fake Host itself spent: each request's long poll."""
    return [float(r["wait_seconds"]) for r in host.requests if r.get("wait_seconds")]


class _Host:
    goal = None
    workspace_purpose = None
    timeout = 60

    def __init__(
        self,
        workspace: Path,
        clock: _Clock,
        kind: str,
        arrival: float | None,
        restart: bool = False,
    ) -> None:
        self.workspace, self.clock, self.kind = workspace, clock, kind
        self.arrival, self.restart = arrival, restart
        self.open_until = float("inf")  # when the person closes the Workbench
        self.reads: list[float] = []
        self.requests: list[dict[str, Any]] = []
        self.task, self.trial, self.goal_id = (str(uuid4()) for _ in range(3))

    def request(self, document: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        self.requests.append(dict(document))
        if self.restart:
            self.restart = False
            self.clock.now = 0.9
            self.reads.append(self.clock.now)
            raise client.LocalResearchClientError("local_client.service_not_running")
        self.clock.sleep(float(document.get("wait_seconds", 0)))
        self.reads.append(self.clock.now)
        assert self.clock.now <= 3600.0, "a wait read past the hour every wait is capped at"
        arrived = self.arrival is not None and self.clock.now >= self.arrival
        if self.kind == "goal":
            conversation = (
                [
                    {
                        "observation_id": "reply",
                        "message_id": "reply",
                        "message_kind": "answer",
                        "agent_id": "child",
                        "recipient_id": "lead",
                    }
                ]
                if arrived
                else []
            )
            return {
                "status": "GOAL_NARRATIVE",
                "state": "OPEN",
                "narrative_mark": ("1" if arrived else "0") * 16,
                "record": {"tasks": [], "conversation": conversation},
            }
        if self.kind == "committee":
            return {"status": "COMMITTEE_FLOOR", "for_you": [1] if arrived else []}
        if self.kind == "question":
            body = {"status": "PENDING_DECISIONS", "decision_id": self.task, "detail": "Asked."}
            if arrived:
                return {**body, "answered": {"choice": "approve", "road": "page"}}
            return {**body, "workbench_open": self.open_until > self.clock.now}
        if self.kind == "trial":
            return {
                "status": "FEATURE_TRIAL",
                "feature_trial_id": self.trial,
                "state": "COMPLETED" if arrived else "RUNNING",
            }
        return {
            "status": "SUCCEEDED" if arrived else "RUNNING",
            "task_id": self.task,
            "lifecycle": "SUCCEEDED" if arrived else "RUNNING",
        }

    def exchange(self, document: dict[str, Any]) -> tuple[dict[str, Any], None]:
        return self.request(document), None


@pytest.mark.parametrize(
    "kind",
    [
        pytest.param("goal", id="goal-wait"),
        pytest.param("activity-task", id="activity-task-wait"),
        pytest.param("task", id="task-show-wait"),
        pytest.param("trial", id="trial-show-wait"),
        pytest.param("committee", id="committee-wait"),
    ],
)
@pytest.mark.parametrize(
    ("arrival", "cap"),
    [
        pytest.param(None, 1.0, id="none-arrives"),
        pytest.param(0.5, 1.0, id="arrives-mid-cap"),
        pytest.param(1.0, 1.0, id="arrives-at-cap"),
        pytest.param(None, None, id="omitted-cap-is-the-hour"),
        pytest.param(None, 3600.5, id="past-the-hour-is-refused"),
    ],
)
def test_every_cli_wait_reads_at_its_cap(
    tmp_path, monkeypatch, capsys, kind, arrival, cap, native_host_services
) -> None:
    """every wait reaches its cap, sees the final interval and never extends it; a wait with no
    --max-wait has the hour every wait is capped at, and one past the hour is refused unread."""
    limit = cap or 3600.0
    clock = _Clock()
    host = _Host(tmp_path, clock, "goal" if kind == "goal" else kind, arrival)
    _fake_time(monkeypatch, clock)
    monkeypatch.setattr(client, "LocalResearchClient", lambda *_a, **_k: host)
    monkeypatch.setenv("CODEX_THREAD_ID", "lead")
    command = {
        "goal": ["activity", "wait", "--goal", host.goal_id],
        "activity-task": ["activity", "wait", "--task", host.task],
        "task": ["task", "show", host.task, "--wait"],
        "trial": ["trial", "show", host.trial, "--wait"],
        "committee": ["committee", "wait", "--update", host.task, "--role", "PM", "--key", "k"],
    }[kind]
    code = cli.main(
        [
            "--workspace",
            str(tmp_path),
            *command,
            *(["--max-wait", str(cap)] if cap else []),
            "--view",
            "full",
        ],
        serve=lambda _: pytest.fail("no serve"),
    )
    answer = json.loads(capsys.readouterr().out)
    if cap and cap > 3600.0:  # refused before any wait; a show answers first, the refusal beside it
        refused = answer.get("failure_code") or answer["local_failure"]["failure_code"]
        assert refused == "local_client.max_wait_invalid"
        assert host.reads == ([0.0] if kind in {"task", "trial"} else [])
        return
    expected = "MAX_WAIT_REACHED" if arrival is None else "MESSAGE" if kind == "goal" else "ENDED"
    got = answer["data"].get("wait_event", {}).get("event") or answer["data"].get("wait_status")
    assert (got or "ENDED") == expected  # a committee floor answers itself, with no event
    assert code == (3 if arrival is None else 0)
    if arrival is None or arrival == 1.0 or kind != "trial":
        assert host.reads[-1] == pytest.approx(limit)
        assert clock.now == pytest.approx(limit)
    else:
        assert arrival <= clock.now <= limit
    # A floor's wait is the Host's from its first read, so one long poll may span the cap.
    assert len(host.reads) >= (1 if kind == "committee" else 2)
    assert all(t <= limit for t in host.reads)
    if kind in {"goal", "committee"}:  # each later read waits at the Host, never at the client
        later = host.requests[1:] if kind == "goal" else host.requests
        assert all(0 < r["wait_seconds"] <= 20 for r in later), later
        assert all(r["goal_seen"] == "0" * 16 for r in later if kind == "goal")
        assert [s for s in clock.sleeps if s] == host_sleeps(host)


@pytest.mark.proves("local_application.a_questions_wait_ends_by_itself")
@pytest.mark.parametrize(
    ("answered", "closed", "ends", "code"),
    [
        pytest.param(30.0, None, 40.0, 0, id="at-the-answer"),
        pytest.param(None, 30.0, 40.0, 0, id="when-the-workbench-closes"),
        pytest.param(None, None, 110.0, 3, id="at-its-two-minutes"),
    ],
)
def test_a_questions_wait_ends_by_itself(
    tmp_path, monkeypatch, capsys, answered, closed, ends, code, native_host_services
) -> None:
    """`decision wait` holds an agent's turn only while the answer can still come on the page,
    inside a tool call's two minutes; each of its reads waits at the Host."""
    clock = _Clock()
    host = _Host(tmp_path, clock, "question", answered)
    host.open_until = closed or float("inf")
    _fake_time(monkeypatch, clock)
    monkeypatch.setattr(client, "LocalResearchClient", lambda *_a, **_k: host)
    command = ["decision", "wait", "--decision", host.task, "--view", "full"]
    ended = cli.main(
        ["--workspace", str(tmp_path), *command], serve=lambda _: pytest.fail("no serve")
    )
    answer = json.loads(capsys.readouterr().out)
    assert (ended, clock.now) == (code, pytest.approx(ends)), answer
    assert bool(answer["data"].get("answered")) is (answered is not None)
    assert (answer["data"].get("wait_status") == "MAX_WAIT_REACHED") is (code == 3)
    assert all(0 < r["wait_seconds"] <= 20 for r in host.requests)


@pytest.mark.parametrize("kind", ["goal", "activity-task", "committee"])
@pytest.mark.parametrize("available", [False, True])
def test_a_restart_near_the_cap_gets_its_last_cli_read(
    tmp_path, monkeypatch, capsys, kind, available
) -> None:
    """a reconnect at 0.9 seconds still attempts its last read at one second."""
    clock = _Clock()
    host = _Host(tmp_path, clock, kind, None, restart=True)
    request = host.request

    def read(document, timeout=None):
        if not available and host.reads:
            host.reads.append(clock.now)
            raise client.LocalResearchClientError("local_client.service_not_running")
        return request(document, timeout)

    monkeypatch.setattr(host, "request", read)
    _fake_time(monkeypatch, clock)
    monkeypatch.setattr(client, "LocalResearchClient", lambda *_a, **_k: host)
    command = {
        "goal": ["activity", "wait", "--goal", host.goal_id],
        "activity-task": ["activity", "wait", "--task", host.task],
        "committee": ["committee", "wait", "--update", host.task, "--role", "PM", "--key", "k"],
    }[kind]
    code = cli.main(
        [
            "--workspace",
            str(tmp_path),
            *command,
            "--max-wait",
            "1",
            "--view",
            "full",
        ],
        serve=lambda _: pytest.fail("no serve"),
    )
    answer = json.loads(capsys.readouterr().out)
    reached = answer["data"].get("wait_event", {}).get("event") or answer["data"]["wait_status"]
    assert code == 3 and reached == "MAX_WAIT_REACHED"
    assert host.reads[0] == pytest.approx(0.9)
    assert host.reads[-1] == pytest.approx(1.0)
    # the read at the cap asks the Host for no long poll: never a zero the Host would refuse
    assert all(r.get("wait_seconds", 1) > 0 for r in host.requests), host.requests
    assert clock.now == pytest.approx(1.0)
    assert clock.sleeps[0] == pytest.approx(0.1)


@pytest.mark.parametrize("cap", [0.05, 1.0, 2.0, 3.0, 17.0])
@pytest.mark.parametrize("delay", [0.25, 1.0, 2.0, 15.0, 30.0])
def test_the_shared_pause_reserves_a_final_read(monkeypatch, cap, delay) -> None:
    """All client polling/backoff delays share the cap rule, including sub-delay caps."""
    clock = _Clock()
    _fake_time(monkeypatch, clock)
    reads = [clock.now]
    while client._sleep_before_read(delay, cap):
        reads.append(clock.now)
    assert reads[-1] == pytest.approx(cap)
    assert all(t <= cap for t in reads)
    assert len(reads) >= 2
