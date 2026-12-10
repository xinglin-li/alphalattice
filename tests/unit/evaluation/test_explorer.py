"""The path explorer's request mutations: pure functions of a recorded request."""

import pytest

from devtools.evaluation.explorer import mutations

TEST_SOURCE = "src/devtools/evaluation/explorer.py"
pytestmark = pytest.mark.proves("evaluation.the_path_explorer_mutates_a_copy_of_its_request")


def test_strategy_plan_mutations_reach_the_document_owner():
    "A document probe removes its required field while retaining the operation envelope."
    request = dict(operation="RESEARCH_STRATEGY_PLAN", experiment_document={"alpha_task_ids": [1]})
    changed = [v for v in mutations(request, []) if v[0] == "drop-field"]
    assert changed == [("drop-field", {**request, "experiment_document": {}}, "alpha_task_ids")]
    assert request["experiment_document"] == {"alpha_task_ids": [1]}


def test_alias_mistakes_change_the_alias_and_keep_the_members_words() -> None:
    """An alias mutation changes the referenced value without replacing its surrounding words."""
    message = {"kind": "CHALLENGE", "text": "H1 conflicts with T2.", "targets": ["H1"]}
    request = {"operation": "COMMITTEE_SUBMIT", "committee_message": message}
    changed = next(value for kind, value, _ in mutations(request, []) if kind == "alias-number")
    assert changed["committee_message"] == {**message, "text": "1 conflicts with T2."}
    assert request["committee_message"] == message
    reply = next(value for kind, value, _ in mutations(request, []) if kind == "reply")
    assert reply["committee_message"] == {**message, "reply_to": "M9999"}
