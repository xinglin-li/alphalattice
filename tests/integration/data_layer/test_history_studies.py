"""The studies of a research read back from the log, beside its strategy files."""

from __future__ import annotations

import pytest

from alphalattice.foundation.data_layer.history_file_research import (
    files_of,
    goals_of,
    research,
    researched,
)
from alphalattice.foundation.data_layer.history_studies import beside
from alphalattice.foundation.data_layer.log import HostLog, define_in, uuid7
from alphalattice.foundation.data_layer.project import recipe_key
from tests.integration.data_layer.test_experiences import REQUESTED
from tests.integration.data_layer.test_history_file_research import CALM, FAST, entered, judged
from tests.integration.data_layer.test_history_file_research import two as two
from tests.integration.data_layer.test_history_file_results import AGENT
from tests.integration.data_layer.test_history_file_results import log as log

TEST_SOURCE = "src/alphalattice/foundation/data_layer/history_studies.py"

WHO = {"actor": AGENT, "workspace": "w1"}
READ = {"horizon_sessions": 5, "names": "ranked"}


def stated(log: HostLog, goal: str | None, idea: str, **more: str) -> str:
    """An idea stated on a goal, or on none: its id."""
    on, named = uuid7(), more if goal is None else {"goal_id": goal} | more
    log.record("hypothesis.stated", ("hypothesis", on), named, text=idea, **WHO)
    return on


def run_for(log: HostLog, goal: str) -> str:
    """A Task that runs for a goal: its id."""
    task = uuid7()
    asked = REQUESTED | {"goal_id": goal}
    log.record("task.requested", ("task", task), asked, version=2, trace="a" * 32, **WHO)
    return task


def studied(log: HostLog, method: str, *, end="completed", made=True, ic=0.02, **of) -> str:
    """A study run to its end, with its result unless it read an earlier one back: its trial."""
    with log.unit() as con:
        define_in(log, con, "method", method, f"The {method} study.", workspace="w1")
        define_in(log, con, "universe", "sp-500", "The S&P 500.", workspace="w1")
    until = log.read("SELECT max(seq) FROM event")[0][0]  # each study reads a window of its own
    window = {"cutoff_us": until, "universe": "sp-500", "valid_from": "2020-01-02"}
    selection, trial, span = uuid7(), uuid7(), uuid7()[-12:].rjust(16, "0")
    log.record("selection.made", ("selection", selection), window, **WHO)
    key = recipe_key(log.require_lineage("method", method), 1, {"trial": trial})
    defined = {"method": method, "method_version": 1, "params": {"trial": trial}}
    log.record("recipe.defined", ("recipe", uuid7()), defined | {"recipe_key": key}, **WHO)
    entry = {"selection_id": selection, "recipe_key": key, "seeds": [1], "product_version": "x"}
    log.record("trial.registered", ("trial", trial), entry | of, **WHO)
    log.record("trial", ("trial", trial), phase="started", span=span, **WHO)
    if end == "running":
        return trial
    kept = {}
    if end == "completed" and made:
        kept["result_artifact"] = uuid7()
        produced = {"type": "backtest", "type_version": 1, "meaning": "Does it rank?"}
        produced |= {"trial_id": trial, "identity_kind": "recipe", "recipe_key": key}
        produced |= {"storage": "none", "selection_id": selection}
        artifact = ("artifact", kept["result_artifact"])
        log.record("artifact.produced", artifact, produced, **WHO)
        log.record("result.recorded", artifact, {"measures": [["ic_mean", 1, READ, ic]]}, **WHO)
    log.record("trial", ("trial", trial), kept, phase=end, span=span, started_us=1, **WHO)
    return trial


@pytest.mark.proves("data_layer.a_research_holds_its_studies")
def test_a_task_ran_for_its_own_goal_or_that_of_the_task_around_it(two: HostLog) -> None:
    outer, inner, loose = run_for(two, CALM), uuid7(), uuid7()
    named = {name: value for name, value in REQUESTED.items() if name != "goal_id"}
    for task, more in ((inner, {"parent_task_id": outer}), (loose, {})):
        about = {"version": 2, "trace": "a" * 32, **WHO}
        two.record("task.requested", ("task", task), named | more, **about)

    assert goals_of(two, [outer, inner, loose, "unknown"]) == {outer: CALM, inner: CALM}


@pytest.mark.proves("data_layer.a_research_holds_its_studies")
def test_a_study_works_for_the_goal_its_idea_or_its_task_names(two: HostLog) -> None:
    """An idea's own goal comes before its Task's, and one stated on none is loose. The files of
    the research keep their own count, and what a method of no question ran is left out. An idea
    written on the goal is to test until a study runs for it or a file is asked under its words."""
    first = judged(two, "file", CALM)
    calm, none = stated(two, CALM, "Calm lasts.", statement_id="a"), stated(two, None, "It leads.")
    for named, idea in (("b", "Calm rests."), ("c", "Calm pays.")):
        stated(two, CALM, idea, statement_id=named)
    fast = run_for(two, FAST)
    asked = studied(two, "alpha", hypothesis_id=calm, task_id=fast)
    tasked = studied(two, "alpha", task_id=fast)
    untried = [one.text for one in research(two, "w1", CALM).to_test]
    after = entered(two, "after", CALM, idea="Calm pays.", parent=first)
    loose = studied(two, "alpha", hypothesis_id=none)
    alone = studied(two, "factor", ic=0.03)
    studied(two, "surface")

    found = {goal: research(two, "w1", goal, apart={"surface"}) for goal in (CALM, FAST, None)}

    assert {goal: [one.trial_id for one in of.studies] for goal, of in found.items()} == {
        CALM: [asked],
        FAST: [tasked],
        None: [loose, alone],
    }
    (one,) = found[CALM].studies
    assert (one.idea, one.method, one.universe) == ("Calm lasts.", "alpha", "sp-500")
    assert (one.valid_from, one.state) == ("2020-01-02", "completed")
    assert one.measures == (("ic_mean", READ, 0.02),)
    assert [one.measures[0].value for one in found[None].studies] == [0.02, 0.03]
    assert found[FAST].studies[0].question is None
    assert ([len(of.tries) for of in found.values()], found[CALM].files_now) == ([2, 0, 0], 1)
    assert (untried, [one.text for one in found[CALM].to_test]) == (
        ["Calm rests.", "Calm pays."],
        ["Calm rests."],
    )
    assert [one.trial_id for one in beside(two, "w1", fast)] == [asked]  # the idea's goal first
    assert (beside(two, "w2", fast), beside(two, "w1", uuid7())) == ((), ())
    assert researched(two, "w1") == (None, CALM, FAST)
    assert files_of(two, "w1", after) == ("blake3:after", "blake3:file")
    assert (files_of(two, "w1", first)[1], files_of(two, "w2", after)) == (None, (None, None))
    assert found[None].began_us == found[None].studies[0].asked_us
