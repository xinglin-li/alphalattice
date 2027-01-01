"""How some calls went: counts that stand apart, the seconds of the answered, and a call that
passed after a refusal."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from alphalattice.foundation.data_layer import calls
from alphalattice.foundation.data_layer.calls import Call, Went

TEST_SOURCE = "src/alphalattice/foundation/data_layer/calls.py"
RULE, FIELDS, FAULT = "book.closed", "book.field", "book.lost"
CATEGORY = {RULE: "FAILED_PRECONDITION", FIELDS: "INVALID_ARGUMENT", FAULT: "INTERNAL"}.get
"""What each reason is registered as; every other one has no category."""
NONE = {"rule": 0, "fields": 0, "fault": 0, "unnamed": 0}


def _call(went: Went = "answered", at: float = 0, took: float = 1, **more: Any) -> Call:
    """One call that began at a second and took some."""
    began, ended = round(at * 1e6), round((at + took) * 1e6)
    more = {"command": "strategy judge", "session": "s1", "goal": None, "code": None} | more
    return Call(
        by="agent",
        went=went,
        span=f"{more['command']} {more['session']} {at}",
        began_us=began,
        ended_us=None if went == "unfinished" else ended,
        **more,
    )


COUNTS = {
    "an unfinished call is in no share": (
        [_call(), _call("unfinished", 5)],
        {"asked": 1, "answered": 1, "unfinished": 1, "last_us": 5_000_000},
    ),
    "a call that got no answer is neither answered nor refused": (
        [_call(), _call("unanswered", 2)],
        {"asked": 2, "answered": 1, "refused": 0, "unanswered": 1},
    ),
    "a refusal is what its category says": (
        [_call("refused", code=code) for code in (RULE, RULE, FIELDS, FAULT)],
        {"refused": 4, "refusals": NONE | {"rule": 2, "fields": 1, "fault": 1}},
    ),
    "a reason without a category, and none, are not stated": (
        [_call("refused", code="book.new"), _call("refused")],
        {"refused": 2, "refusals": NONE | {"unnamed": 2}},
    ),
    "nineteen that were answered tell no middle, however many were refused": (
        [*(_call(took=n) for n in range(1, 20)), _call("refused", took=900)],
        {"asked": 20, "answered": 19, "middle": None, "ninetieth": None},
    ),
    "twenty that were answered tell one, of them alone": (
        [*(_call(took=n) for n in range(1, 21)), *(_call("refused", took=900),) * 9],
        {"asked": 29, "answered": 20, "middle": 10.5, "ninetieth": 18.1},
    ),
}


@pytest.mark.proves("data_layer.calls_are_counted_by_how_they_went")
@pytest.mark.parametrize(("made", "told"), COUNTS.values(), ids=COUNTS)
def test_calls_are_counted_by_how_they_went(made: list[Call], told: dict[str, Any]) -> None:
    """Each once, by its end, and a refusal by its registered category alone."""
    counted = calls.count(made, CATEGORY, {})._asdict()
    assert {key: counted[key] for key in told} == told


PASSED = {
    "the same command by another session of the work": ([_call(at=9, goal="g1", session="s2")], 1),
    "another command": ([_call(at=9, goal="g1", command="strategy show")], 0),
    "the same command of another work": ([_call(at=9, goal="g2")], 0),
    "one that began before the refusal came": ([_call(at=0.5, took=9, goal="g1")], 0),
    "one that has not ended, and one that came to nothing": (
        [_call("unfinished", 5, goal="g1"), _call("unanswered", 7, goal="g1")],
        0,
    ),
    "one that was refused too, and then one that passed": (
        [_call("refused", 5, goal="g1"), _call(at=9, goal="g1")],
        1,
    ),
    "two that passed, the second after no refusal": (
        [_call(at=5, goal="g1"), _call(at=9, goal="g1")],
        1,
    ),
}


@pytest.mark.proves("data_layer.calls_are_counted_by_how_they_went")
@pytest.mark.parametrize(("then", "found"), PASSED.values(), ids=PASSED)
def test_a_call_that_passed_after_a_refusal_counts_once(then: list[Call], found: int) -> None:
    """By the same command in the same work, however often it was refused before; the refusals stay
    in their own count."""
    made = [_call("refused", goal="g1", code=RULE), *then]
    counted = calls.count(made, CATEGORY, calls.passed_after(made, lambda one: one.goal))
    refused = sum(one.went == "refused" for one in made)
    assert (counted.retried, counted.refused) == (found, refused)


@pytest.mark.proves("data_layer.calls_are_counted_by_how_they_went")
def test_calls_of_no_known_work_are_held_together_by_their_session() -> None:
    """A second try is looked for where the first was made, and names the refusal it came after."""
    refused = _call("refused", code=RULE)
    for session, after in (("s1", [refused.span]), ("s2", [])):
        made = [refused, _call(at=9, session=session)]
        assert list(calls.passed_after(made, lambda _: None).values()) == after


SAID: dict[str, tuple[tuple[Any, ...], tuple[Any, ...]]] = {
    "an agent's by its session": (("agent", None, 0, None, None), ("agent", "answered", None)),
    "an agent's by its app alone": (
        ("host", "codex", None, None, None),
        ("agent", "unanswered", None),
    ),
    "a person's at the terminal": (
        ("host", "terminal", 0, None, None),
        ("person", "answered", None),
    ),
    "a script's, which names no app": (
        ("host", "unknown", 0, None, None),
        ("other", "answered", None),
    ),
    "one that was refused, with its reason": (
        ("agent", None, 2, RULE, None),
        ("agent", "refused", RULE),
    ),
    "one whose Task is at work": (
        ("agent", None, 3, None, "open"),
        ("agent", "unfinished", None),
    ),
    "one whose Task ended well": (
        ("agent", None, 3, None, "completed"),
        ("agent", "answered", None),
    ),
    "one whose Task failed": (
        ("agent", None, 3, None, "failed"),
        ("agent", "unanswered", None),
    ),
}


@pytest.mark.proves("data_layer.a_call_is_told_with_who_made_it")
@pytest.mark.parametrize(("kept", "told"), SAID.values(), ids=SAID)
def test_a_call_is_told_with_who_made_it(kept: tuple[Any, ...], told: tuple[Any, ...]) -> None:
    """By its actor and its app; and how it went by the code it ended with, or by what the Task it
    queued came to."""
    actor, app, code, why, came = kept
    row = ("s", "completed", actor, "s1", 1, 2, None, "strategy judge", app, code, why, None, came)
    log: Any = SimpleNamespace(read=lambda sql, _: [row] if sql == calls._CALLED else [])
    (one,) = calls.read(log, "w", 0, {0: "answered", 2: "refused"}, 3)
    assert (one.by, one.went, one.code) == told


def _row(span: str, began: int, phase: str = "completed", goal: str | None = None) -> list[Any]:
    """One call as the log gives it: an agent's, by the command line, which was answered a second
    after it began."""
    who = ("agent", "s1", began, began if phase == "started" else began + 1)
    return [span, phase, *who, goal, "strategy judge", None, 0, None, None, None]


@pytest.mark.proves("data_layer.a_call_is_told_with_who_made_it")
def test_a_call_is_for_the_goal_it_names_before_the_one_it_touched() -> None:
    """What it touched counts where it names none, and a call that did neither is for no goal."""
    rows = {
        calls._CALLED: [_row("both", 1, goal="g1"), _row("touched", 2), _row("none", 3)],
        calls._FOR: [("step", "both", "g2"), ("step", "touched", "g2")],
    }
    log: Any = SimpleNamespace(read=lambda sql, _: rows.get(sql, []))
    found = {one.span: one.goal for one in calls.read(log, "w", 0, {0: "answered"}, 3)}
    assert found == {"both": "g1", "touched": "g2", "none": None}


@pytest.mark.proves("data_layer.a_call_is_told_with_who_made_it")
def test_calls_stand_in_the_order_they_ended() -> None:
    """One that has not ended stands by when it began, among the app's and the command line's."""
    rows = {
        calls._CALLED: [_row("late", 9), _row("open", 5, "started")],
        calls._SENT: [_row("first", 1), _row("next", 3)],
    }
    log: Any = SimpleNamespace(read=lambda sql, _: rows.get(sql, []))
    found = [one.span for one in calls.read(log, "w", 0, {0: "answered"}, 3)]
    assert found == ["first", "next", "open", "late"]


@pytest.mark.proves("data_layer.a_call_is_told_with_who_made_it")
def test_the_goals_before_a_span_are_asked_once_and_the_last_named_stands() -> None:
    """Of the sessions named alone; with no session there is nothing to ask."""
    asked: list[tuple[Any, ...]] = []

    def read(_: str, given: tuple[Any, ...]) -> list[tuple[str, str]]:
        asked.append(given)
        return [("s1", "g1"), ("s2", "g3"), ("s1", "g2")]

    log: Any = SimpleNamespace(read=read)
    assert calls.under(log, "w", 7, []) == {}
    assert calls.under(log, "w", 7, {"s2", "s1"}) == {"s1": "g2", "s2": "g3"}
    assert asked == [("w", 7, '["s1", "s2"]')]


VERSIONS = {
    "between two Tasks of one version": (15, "1"),
    "between two versions": (25, None),
    "before the first Task": (5, "1"),
    "after the last Task, under the Host's own": (45, "2"),
}


@pytest.mark.proves("data_layer.a_call_is_told_with_who_made_it")
@pytest.mark.parametrize(("at", "version"), VERSIONS.values(), ids=VERSIONS)
def test_a_call_ended_under_the_version_of_the_tasks_around_it(at: int, version: str) -> None:
    """Each Task keeps the one it started under; between two of two versions nothing is known."""
    log: Any = SimpleNamespace(read=lambda _: [(10, "1"), (20, "1"), (30, "2"), (40, "2")])
    ended = _call()._replace(ended_us=at)
    assert calls.Versions(log, (50, "2")).of(ended) == version
