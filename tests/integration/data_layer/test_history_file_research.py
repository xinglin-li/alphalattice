"""A research read back from the log: its question, and its strategy files' tries in order."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer import history_file_tries as tries
from alphalattice.foundation.data_layer.history_file_research import Research, research
from alphalattice.foundation.data_layer.history_file_results import record_result
from alphalattice.foundation.data_layer.log import HostLog
from tests._support.history_fixtures import FILE_ENTRY as ENTRY
from tests.integration.data_layer.test_history_file_results import AGENT, RESULT
from tests.integration.data_layer.test_history_file_results import log as log

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_file_research.py"

CALM, FAST, ELSEWHERE = (f"00000000-0000-7000-8000-00000000000{end}" for end in "abc")


@pytest.fixture
def two(log: HostLog) -> Iterator[HostLog]:
    """The log with two open goals, and a third of another workspace."""
    log.record("workspace.created", ("workspace", "w2"), {"name": "w2"}, workspace="w2")
    for goal, title, workspace in (
        (CALM, "Calm names", "w1"),
        (FAST, "Fast names", "w1"),
        (ELSEWHERE, "Other names", "w2"),
    ):
        named, asks = {"title": title}, f"Do {title} last?"
        log.record("goal.set", ("goal", goal), named, text=asks, workspace=workspace)
    yield log


def entered(log: HostLog, name: str, goal: str | None, **changed: object) -> str:
    """A file of this name entered for a goal: its try."""
    entry = replace(ENTRY, file=f"blake3:{name}", label=name, goal=goal, **changed)
    return tries.enter(log, "w1", entry, actor=AGENT).trial_id


def judged(log: HostLog, name: str, goal: str | None, **changed: object) -> str:
    """The same, run to its result."""
    trial = entered(log, name, goal, **changed)
    under = {"judge": ENTRY.judge, "costs": ENTRY.costs}
    tries.start(log, "w1", trial, f"blake3:{name}", **under, actor=AGENT)
    record_result(log, "w1", trial, RESULT, actor=AGENT)
    return trial


def shown(found: Research) -> list[tuple[str, str, bool]]:
    """Each try by its label, its state and whether another research had it first."""
    return [(one.label, one.state, one.joined) for one in found.tries]


@pytest.mark.proves("data_layer.a_research_holds_its_own_tries")
def test_a_file_two_researches_share_is_one_try_of_each(two: HostLog) -> None:
    """The second research is answered with the first one's try, which joins it once under the idea
    it was asked with, or by the bare command under its own. The store counts the file once, so the
    later file's bar is the same. A loose try stays loose when a research takes it up."""
    shared = judged(two, "shared", CALM)
    changed = judged(two, "changed", CALM, parent=shared)
    before = two.read("SELECT attrs FROM event WHERE type = 'trial.registered'")

    for idea in ("It holds what is fast.", "It holds what is fast, again."):
        assert entered(two, "shared", FAST, idea=idea) == shared
    loose = entered(two, "loose", None)
    for trial in (shared, loose, loose):
        tries.join(two, "w1", trial, FAST, actor=AGENT)

    calm, fast, none = (research(two, "w1", goal) for goal in (CALM, FAST, None))
    assert shown(calm) == [("shared", "completed", False), ("changed", "completed", False)]
    assert shown(fast) == [("shared", "completed", True), ("loose", "registered", True)]
    assert shown(none) == [("loose", "registered", False)]
    assert [one.parent for one in calm.tries] == [None, shared]
    assert [one.files_then for one in calm.tries] == [1, 2]
    assert [one.idea for one in fast.tries] == ["It holds what is fast.", ENTRY.idea]
    assert [one.files_then for one in fast.tries] == [1, None]
    assert (calm.title, calm.objective) == ("Calm names", "Do Calm names last?")
    assert (none.title, none.tries[0].trial_id) == (None, loose)
    assert {one.files_now for one in (calm, fast, none)} == {2}
    assert two.read("SELECT attrs FROM event WHERE type = 'trial.registered'")[:2] == before
    assert changed == calm.tries[1].trial_id


@pytest.mark.proves("data_layer.a_research_is_read_as_it_was_known")
def test_a_research_reads_as_it_stood_at_an_earlier_moment(two: HostLog) -> None:
    """Between the first try's start and its end it runs, with no result; what came after is not
    there, and a goal renamed since has its old words. Before its goal, or for another workspace's,
    there is no research, and nothing is entered or joined."""
    judged(two, "first", CALM)
    stopped = entered(two, "second", CALM)
    under = {"judge": ENTRY.judge, "costs": ENTRY.costs}
    tries.start(two, "w1", stopped, "blake3:second", **under, actor=AGENT)
    tries.cancel(two, "w1", stopped, person="p1")
    renamed, asks = {"title": "Quiet names"}, "Do quiet names last?"
    two.record("goal.set", ("goal", CALM), renamed, text=asks, workspace="w1")
    started = "SELECT recorded_us FROM event WHERE type = 'trial' AND phase = 'started'"
    running = two.read(started + " ORDER BY seq")[0][0]

    then, now = research(two, "w1", CALM, known_us=running), research(two, "w1", CALM)

    assert (then.title, then.objective) == ("Calm names", "Do Calm names last?")
    assert (now.title, now.objective) == ("Quiet names", asks)
    assert then.began_us == now.began_us
    assert shown(then) == [("first", "running", False)]
    assert (then.tries[0].result, then.files_now) == (None, 1)
    assert shown(now) == [("first", "completed", False), ("second", "cancelled", False)]
    result = now.tries[0].result
    assert result is not None
    assert (result.scorecard, result.lead, result.error) == (RESULT.scorecard, 0.031, 0.012)
    assert now.tries[1].result is None
    for asked in (
        lambda: research(two, "w1", CALM, known_us=now.began_us - 1),
        lambda: research(two, "w1", ELSEWHERE),
        lambda: entered(two, "third", ELSEWHERE),
        lambda: tries.join(two, "w1", stopped, ELSEWHERE, actor=AGENT),
    ):
        with pytest.raises(DataError) as refused:
            asked()
        assert refused.value.failure.code == "experience.goal_unknown"
    assert (research(two, "w1", CALM), research(two, "w2", ELSEWHERE).tries) == (now, ())
    assert two.read("SELECT count(*) FROM trial")[0][0] == 2
