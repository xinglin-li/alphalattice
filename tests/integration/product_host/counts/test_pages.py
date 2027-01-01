"""What the two pages of counts read: the calls of each tool, and how the works went. The counts
themselves are `tests/unit/data_layer/test_calls.py`'s; here a workspace's log, its goals, the
shelf of tools and the register of refusals answer together, which no smaller world holds."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from alphalattice.capabilities.domain_contracts import telemetry_names as telemetry
from alphalattice.control.product_host.counts import pages
from alphalattice.control.product_host.counts.pages import (
    read_tool_counts,
    read_work_counts,
)
from alphalattice.control.product_host.strategies.started import StartedFile
from alphalattice.foundation.data_layer.history_entries import goal_spans
from alphalattice.interface.local_application.cli_contract import EXIT_CODES
from alphalattice.interface.local_application.record_report import entry_word
from alphalattice.interface.local_application.web import LocalWebError
from tests._support.history_fixtures import recording_history as recording_history
from tests.integration.composition.test_record_operations import DAY, NOW, Bench
from tests.integration.composition.test_record_operations import bench as bench
from tests.integration.composition.test_record_operations import worked as worked

TEST_SOURCE = "src/alphalattice/control/product_host/counts/pages.py"
TODAY = datetime(2030, 3, 20, 12, tzinfo=UTC)
HELD, FIELDS = "road.update_held", "agent_bundle.analyst_task_required"
"""A refusal by a rule, and one of a field, as they are registered."""


type Calls = Callable[..., str]


@pytest.fixture
def stands(worked: Bench, monkeypatch: pytest.MonkeyPatch) -> Bench:
    """`worked`, whose second try went to work."""
    one = StartedFile("user.calmer", worked.keys["calmer"], "calmer", NOW)
    monkeypatch.setattr(pages, "started_files", lambda _registry, _tasks: {one.runs_as: one})
    worked.host.workspace_session.task_control_registry = None  # `started_files` alone reads it
    worked.host.goals.clock = lambda: datetime.now(UTC)
    return worked


@pytest.fixture
def called(bench: Bench) -> Calls:
    """Writes one call, ended at a moment, and gives its span; the clock stands at `TODAY`. A
    `goal` is one the call names itself."""
    bench.host.goals.clock = lambda: TODAY

    def write(
        command: str,
        at: datetime = TODAY - timedelta(hours=1),
        code: str | None = None,
        *,
        session: str | None = "s1",
        app: str = "codex",
        goal: str | None = None,
        took: int = 2,
    ) -> str:
        ended, ids = round(at.timestamp() * 1e6), {"trace": uuid4().hex, "span": uuid4().hex[:16]}
        attrs = {telemetry.COMMAND: command, telemetry.AGENT_APP: app, telemetry.EXIT_CODE: 0}
        if goal is not None:
            attrs[telemetry.GOAL_ID] = goal
        if code is not None:
            attrs |= {telemetry.EXIT_CODE: EXIT_CODES["REFUSED"], telemetry.FAILURE_CODE: code}
        bench.log.record(
            telemetry.SPAN_CLI_CALL,
            attrs=attrs,
            phase="completed",
            started_us=ended - took * 1_000_000,
            occurred_us=ended,
            workspace=bench.workspace,
            actor=("host", "host") if session is None else ("agent", session),
            **ids,
        )
        return ids["span"]

    return write


def _tools(bench: Bench, **query: str) -> Any:
    return read_tool_counts(bench.host, {key: [value] for key, value in query.items()})


@pytest.mark.proves("product_host.a_tools_calls_are_told_with_why_it_refused")
def test_each_tool_has_the_calls_of_an_agent_for_its_commands(bench: Bench, called: Calls) -> None:
    """The most used first and the commands of no tool last; a person's call is in none."""
    for command in ("bundle prepare", "task list", "task show", "strategy judge", "bundle submit"):
        called(command)
    called("bundle prepare", code=FIELDS)
    called("strategy judge", session=None, app="terminal")
    answer = _tools(bench)
    rows = [(one["id"], one["counted"]["asked"]) for one in answer["tools"]]
    assert rows == [("filing_review", 3), ("strategy_test", 1), ("others", 2)]
    assert answer["counted"]["asked"] == 6
    assert answer["counted"]["refusals"] == {"rule": 0, "fields": 1, "fault": 0, "unnamed": 0}
    names = {one.get("name") for one in answer["tools"]}
    assert answer["unused"] and not names & set(answer["unused"])


@pytest.mark.proves("product_host.a_tools_calls_are_told_with_why_it_refused")
def test_a_reason_names_the_work_and_the_call_it_was_met_on_last(
    bench: Bench, called: Calls
) -> None:
    """The most frequent first, with its words and its kind by the register, the operation its step
    is named by, and the one call that passed after them."""
    goal, first = bench.goal("Calm names"), TODAY - timedelta(hours=9)
    called("goal open", first - timedelta(hours=1), goal=goal)
    called("bundle prepare", first, FIELDS)
    called("evidence run", first, HELD)
    last = called("evidence run", first + timedelta(hours=1), HELD)
    called("evidence run", first + timedelta(hours=2))
    held, field = _tools(bench, tool="filing_review")["reasons"]
    assert {key: held[key] for key in ("operation", "kind", "times", "retried")} == {
        "operation": "EVIDENCE_PREPARE",
        "kind": "rule",
        "times": 2,
        "retried": 1,
    }
    assert (held["work"], held["step"]) == (goal, last)
    assert held["says"]
    assert (field["kind"], field["times"], field["retried"]) == ("fields", 1, 0)


@pytest.mark.proves("product_host.a_tools_calls_are_told_with_why_it_refused")
def test_a_reason_is_told_in_words_or_as_none_and_never_by_its_code(
    bench: Bench, called: Calls
) -> None:
    """The command line's own refusals have its words; what nobody worded is one row a step."""
    for code in ("local_client.usage_invalid:unknown", "made.up", "made.up_too"):
        called("bundle prepare", TODAY, code)
    called("bundle prepare", TODAY)
    unworded, own = _tools(bench, tool="filing_review")["reasons"]
    assert (unworded["says"], unworded["kind"], unworded["times"]) == (None, "unnamed", 2)
    assert own["says"].startswith("The command line does not parse;")
    assert "made.up" not in str(unworded)


@pytest.mark.proves("product_host.a_tools_calls_are_told_with_why_it_refused")
def test_a_call_is_of_the_work_its_session_was_under_when_it_began(
    bench: Bench, called: Calls
) -> None:
    """Never of one the session took up later, or while the call ran; and under what it had last
    called for before the days asked for."""
    before, after = bench.goal("Calm names"), bench.goal("Fast names")
    now = datetime.now(UTC)
    bench.host.goals.clock = lambda: now + timedelta(days=9)
    called("goal take", now + timedelta(days=1), goal=before)
    called("bundle prepare", now + timedelta(days=5), FIELDS)
    called("bundle submit", now + timedelta(days=5), HELD, session="s2")
    called("goal take", now + timedelta(days=6), goal=after)
    called("evidence run", now + timedelta(days=6, seconds=60), HELD, took=90)
    called("road propose", now + timedelta(days=7), HELD)
    for span in ("7", "all"):
        reasons = [
            one
            for tool in ("filing_review", "others")
            for one in _tools(bench, tool=tool, span=span)["reasons"]
        ]
        assert {one["operation"]: one["work"] for one in reasons} == {
            "AGENT_BUNDLE_PREPARE": before,
            "AGENT_ANSWER_SUBMIT": None,
            "EVIDENCE_PREPARE": before,
            "ROAD_PROPOSE": after,
        }


@pytest.mark.proves("product_host.a_tools_calls_are_told_with_why_it_refused")
def test_the_days_are_told_from_twenty_calls_on(bench: Bench, called: Calls) -> None:
    """Fewer are only counted, and a tool nobody called has no figure at all."""
    for n in range(20):
        assert _tools(bench, tool="filing_review")["days"] == []
        called("bundle prepare", TODAY - timedelta(hours=n))
    answer = _tools(bench, tool="filing_review")
    assert sum(one["counts"]["answered"] for one in answer["days"]) == 20
    none = _tools(bench, tool="strategy_test")
    assert (none["counted"]["asked"], none["days"], none["reasons"]) == (0, [], [])


@pytest.mark.proves("product_host.a_tools_calls_are_told_with_why_it_refused")
def test_a_call_is_of_the_day_its_reader_has(bench: Bench, called: Calls) -> None:
    """The days of the span are the reader's own, today the last of them, and a call is of the one
    it began on."""
    for ended in (
        datetime(2030, 3, 13, 16, 30, tzinfo=UTC),
        datetime(2030, 3, 13, 17, 30, tzinfo=UTC),
    ):
        called(
            "bundle prepare", ended, took=3600
        )  # in Shanghai midnight is at four in the afternoon
    for _ in range(20):
        called("bundle prepare", datetime(2030, 3, 14, 15, 30, tzinfo=UTC), took=3600)
    for zone, first, asked, span in (
        ("UTC", 20, 20, "7"),
        ("Asia/Shanghai", 21, 21, "7"),
        ("Asia/Shanghai", 1, 22, "all"),
    ):
        answer = _tools(bench, tool="filing_review", span=span, tz=zone)
        days = [one["counts"]["answered"] for one in answer["days"]]
        assert (answer["last"], len(days)) == ("2030-03-20", 7 if span == "7" else 8)
        assert (days[0], sum(days)) == (first, asked)


@pytest.mark.proves("product_host.a_tools_calls_are_told_with_why_it_refused")
def test_two_versions_are_told_apart_by_the_tasks_around_their_calls(
    bench: Bench, called: Calls
) -> None:
    """A call between two Tasks of one version ended under it; between two of two versions it is
    not known. One version alone is no comparison."""
    now = datetime.now(UTC)
    bench.host.goals.clock = lambda: now + timedelta(minutes=1)
    called("bundle prepare", now)
    assert _tools(bench, tool="filing_review")["versions"] == []
    for version in ("0.0.1", "0.0.1", "0.0.2", "0.0.2"):
        bench.task("research_experiment", "SUCCEEDED", product_version=version)
        called("bundle prepare", datetime.now(UTC))
    told = _tools(bench, tool="filing_review")["versions"]
    assert {one["version"]: one["counted"]["asked"] for one in told} == {
        "0.0.1": 2,  # the first of all, before any Task, and one between two of it
        "0.0.2": 1,
        None: 2,
    }


@pytest.mark.proves("product_host.the_works_are_counted_as_the_record_has_them")
def test_the_works_are_counted_as_the_record_has_them(stands: Bench) -> None:
    """Those that finished by kind, those that stopped by why and the tries behind what stands; of
    fewer than five no day and no middle."""
    few: Any = read_work_counts(stands.host, {})
    assert (few["finished"], few["days"]) == (4, [])
    stands.keys["another day"] = stands.task(DAY, "SUCCEEDED")
    answer: Any = read_work_counts(stands.host, {})
    done = {one["kind"]: one["works"] for one in answer["took"]}
    kinds = [one["counts"] for one in answer["days"]]
    assert sum(done.values()) == answer["finished"] == 5
    assert {kind: sum(day[kind] for day in kinds) for kind in done} == done
    assert {one["middle"] for one in answer["took"]} == {None}
    stopped = {one["state"]: one for one in answer["stopped"]}
    assert stopped["dropped"]["works"] == [stands.keys["Dropped"]]
    assert stopped["dropped"]["says"] is None, "why it was dropped is a person's own words"
    assert stopped["stopped"]["works"] == [stands.keys["Stuck"]]
    assert stopped["stopped"]["says"] == entry_word("why.fault", "en")
    (tried,) = answer["tries"]
    assert (tried["name"], tried["tries"]) == ("calmer", 2)
    assert tried["work"] == stands.keys["Calm names"]


@pytest.mark.proves("product_host.the_works_are_counted_as_the_record_has_them")
def test_a_finished_work_has_the_refused_calls_of_its_sessions(stands: Bench) -> None:
    """Of the session that did it, and of a helper's that named it once; a few by their names, the
    most refused first, and what was called for no work apart."""
    calm, first = stands.keys["Calm names"], stands.keys["First use"]
    at, _ = goal_spans(stands.log, stands.workspace)[calm]
    for ended, session, goal in (
        ("REFUSED", "calm-session", calm),
        ("OK", "calm-session", None),
        ("REFUSED", "another", None),
        ("OK", "helper", calm),
        ("REFUSED", "helper", None),
        ("OK", "first-session", first),
    ):
        at += 1  # while they are at work: what comes after a work's end is of none
        _asked(stands, EXIT_CODES[ended], session, goal, at)
    _asked(stands, EXIT_CODES["REFUSED"], "calm-session", None, at + 60_000_000)
    refused = read_work_counts(stands.host, {})["refused"]
    rows = [(one["id"], one["asked"], one["refused"]) for one in refused["works"]]
    assert rows == [(calm, 4, 2), (first, 1, 0)]
    assert (refused["middle"], refused["alone"]) == (None, {"asked": 2, "refused": 2})
    assert refused["works"][0]["title"] == "Calm names"


@pytest.mark.proves("product_host.the_works_are_counted_as_the_record_has_them")
def test_many_works_have_a_middle_and_no_name(stands: Bench) -> None:
    """From five works and twenty calls on, in the order they ended."""
    goals = [stands.goal(f"Calm {n}") for n in range(5)]
    for goal in goals:
        ended = {"state": "done", "host": "codex"}
        stands.log.record("goal.closed", ("goal", goal), ended, workspace=stands.workspace)
    now = round(datetime.now(UTC).timestamp() * 1e6)
    for n, goal in enumerate(goals):
        assert read_work_counts(stands.host, {})["refused"]["middle"] is None
        for ended in ("OK", *["REFUSED"] * n, *["OK"] * (3 - n)):
            _asked(stands, EXIT_CODES[ended], f"s{n}", goal, now)
    refused = read_work_counts(stands.host, {})["refused"]
    assert (refused["middle"], len(refused["works"])) == (2, 5)
    assert not [one for one in refused["works"] if "title" in one]


def _asked(bench: Bench, exit_code: int, session: str, goal: str | None, at: int) -> None:
    """One ended call of a session at a moment; one that names its goal does."""
    attrs = {telemetry.COMMAND: "strategy judge", telemetry.EXIT_CODE: exit_code}
    if goal is not None:
        attrs[telemetry.GOAL_ID] = goal
    bench.log.record(
        telemetry.SPAN_CLI_CALL,
        attrs=attrs,
        phase="completed",
        started_us=at,
        occurred_us=at,
        workspace=bench.workspace,
        actor=("agent", session),
        trace=uuid4().hex,
        span=uuid4().hex[:16],
    )


ASKED: dict[str, tuple[Callable[..., Any], dict[str, list[str]], str]] = {
    "a span of no page": (read_work_counts, {"span": ["9"]}, "query_parameter_invalid:span"),
    "a tool of no shelf": (read_tool_counts, {"tool": ["none"]}, "query_parameter_invalid:tool"),
    "a field of the other page": (read_work_counts, {"tool": ["look"]}, "query_field_unknown"),
    "a field of no page": (read_tool_counts, {"day": ["1"]}, "query_field_unknown"),
}


@pytest.mark.proves("product_host.a_tools_calls_are_told_with_why_it_refused")
@pytest.mark.parametrize(("read", "query", "code"), ASKED.values(), ids=ASKED)
def test_a_question_neither_page_asks_is_refused_by_name(
    bench: Bench, read: Callable[..., Any], query: dict[str, list[str]], code: str
) -> None:
    """Before anything is read."""
    bench.host.goals.clock = lambda: TODAY
    with pytest.raises(LocalWebError, match=code):
        read(bench.host, query)
