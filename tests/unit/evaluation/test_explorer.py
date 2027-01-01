"""The path explorer's request mutations and its reading of an answer's ways on: pure functions."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.interface.local_application.request_offers import offered_requests
from devtools.evaluation.explorer import (
    Explorer,
    mutations,
    offers,
    positions_read,
    published_update,
)

TEST_SOURCE = "src/devtools/evaluation/explorer.py"
NO_WAY = "refusal has no filled way back"


def _recorded_line(document: dict, output: Path) -> list[str]:
    output.write_text(json.dumps(document), encoding="utf-8")
    return ["fixture", "--file", str(output)]


@pytest.mark.proves("evaluation.the_path_explorer_reads_a_refusals_repair")
def test_an_answer_offers_the_walk_what_it_offers_the_command_line(tmp_path) -> None:
    """The walk sends each whole repair once and a first use's printed continuation, and no
    command template, part too deep for `--action`, inner offer or form with an empty place."""
    repair = {"operation": "COMMITTEE_SUBMIT", "committee_message": {"kind": "STANCE"}}
    templates = {"corrected": repair, "goal": {"command": "goal open", "choices": ["<title>"]}}
    deep = {"next_templates": {"deep": {"operation": "TASKS"}}}
    for part in ("a", "b", "c", "d", "e", "f"):
        deep = {part: deep}
    inside = {"operation": "TASKS", "next_requests": {"inner": {"operation": "TASK_RESULT"}}}
    answer = {
        "next_templates": templates,
        "data": {"next_templates": {"corrected": repair}},
        "next_requests": {"outer": inside},
        "nested": deep,
    }
    assert offers(answer) == [("outer", inside), ("corrected", repair)]
    assert set(offered_requests(answer)) == {"outer", "corrected"}

    line = "alphalattice --goal g first-use prepare --date 2026-08-03 --output 'an answer.json'"
    asked = {"status": "STILL_RUNNING", "task_id": "t", "first_use": {"continuation": line}}
    asked["next_action"] = "ASK_THE_PERSON_THEN_RUN_THE_CONTINUATION"
    form = {"operation": "GOAL_REVISE", "goal_id": "g", "goal_hash": "h", "goal_declaration": None}
    ended = {"outcome": "OK", "next_requests": {"revise": form}}
    answers, sent = [ended, {"outcome": "PENDING", "data": asked}], []
    scenario = SimpleNamespace(id="asks", forbidden_acts=(), expected_route=())
    walk = Explorer(
        lambda argv: sent.append(argv) or answers.pop(),
        None,
        scenario,
        tmp_path,
        line_of=_recorded_line,
    )
    walk.request_fields = {"GOAL_REVISE": {"required": ["change_reason", "goal_declaration"]}}
    begin = ["first-use", "prepare", "--date", "2026-08-03"]
    assert walk.explore([begin])[0]["passed"] and sent == [begin, begin]


@pytest.mark.proves("evaluation.the_path_explorer_reads_a_refusals_repair")
def test_a_walk_to_a_days_positions_ends_where_it_has_read_them(tmp_path) -> None:
    """It sends none of the evidence requests the read offers, as a bundle's with no directory."""
    bundle = {"operation": "AGENT_BUNDLE_PREPARE", "agent_role": "ANALYST"}
    read = {"operation": "RESEARCH_UPDATE_READBACK", "status": "PROPOSAL_PUBLISHED"}
    answer, sent = {**read, "outcome": "OK", "next_requests": {"analyst_bundle": bundle}}, []
    scenario = SimpleNamespace(id="positions", forbidden_acts=(), expected_route=())
    walk = Explorer(
        lambda argv: sent.append(argv) or answer, None, scenario, tmp_path, line_of=_recorded_line
    )
    walk.terminal = positions_read
    shown = ["research-update", "show"]
    assert walk.explore([shown])[0]["passed"] and sent == [shown]
    assert not positions_read(answer | {"status": "RECOVERY_REQUIRED"})


@pytest.mark.proves("evaluation.the_path_explorer_reads_a_refusals_repair")
def test_a_day_is_published_by_its_own_update_or_by_the_one_a_stop_names() -> None:
    """The workspace's own daily may publish the day a person asked for first: the asked update
    stops, names whose positions stand, and the walk reviews those."""
    kind = "portfolio_public_watermark_advancement"
    own = {"task_kind": kind, "lifecycle": "SUCCEEDED", "task_id": "asked"}
    stopped = {**own, "lifecycle": "BLOCKED", "next_action": "READ_PUBLISHED_POSITIONS"}
    first = {"next_requests": {"positions": {"update_task_id": "the-daily's"}}}
    reused = {"status": "REUSED_EXACT", "publication_task_id": "earlier"}
    assert published_update({"data": own}) == ("asked", False)
    assert published_update({"data": {**stopped, **first}}) == ("the-daily's", True)
    assert published_update({"operation": "RESEARCH_UPDATE_RUN", "data": reused})[0] == "earlier"
    for open_day in (stopped, {**own, "lifecycle": "RUNNING"}, {**own, "lifecycle": "BLOCKED"}):
        assert published_update({"data": open_day}) is None


@pytest.mark.proves("evaluation.the_path_explorer_reads_a_refusals_repair")
@pytest.mark.parametrize(
    ("words", "reason"),
    [
        pytest.param("reply_to: M5, M7 / outcome: ADOPT, REJECT", None, id="every-open-field"),
        pytest.param("outcome: ADOPT, REJECT", NO_WAY, id="a-second-open-field-untold"),
        pytest.param("reply_to: M5, M7", NO_WAY, id="the-first-open-field-untold"),
        pytest.param("reply_to: M5 / outcome: ADOPT, REJECT", NO_WAY, id="not-the-right-value"),
        pytest.param("no correction is offered", NO_WAY, id="no-choice"),
    ],
)
def test_words_are_a_way_back_only_when_they_name_all_that_was_wrong(
    tmp_path, words, reason
) -> None:
    """The author's message is sent again only where the refusal told each field it must change;
    otherwise the missing repair is a named finding and nothing is sent again."""
    message = {"kind": "RULING", "outcome": "REJECT", "reply_to": "M7", "text": "Keep H1."}
    request = {"operation": "COMMITTEE_SUBMIT", "committee_message": message}
    sent = []

    def call(argv: list[str]) -> dict:
        sent.append(json.loads(Path(argv[-1]).read_text("utf-8")))
        if sent[-1] == request:
            return {"outcome": "OK"}
        code, detail = "committee.message_refused:SHAPE", f"Choose what is missing ({words})."
        return {"outcome": "REFUSED", "failure_code": code, "data": {"detail": detail}}

    walk = Explorer(
        call,
        lambda _: {},
        SimpleNamespace(id="floor"),
        tmp_path,
        mutation_limit=None,
        line_of=_recorded_line,
    )
    walk.inject(request, "committee:PM:RULING", kinds={"shape"})
    assert [row["reason"] for row in walk.findings] == [reason] * (reason is not None)
    assert sent[1:] == [request] * (reason is None)


@pytest.mark.proves("evaluation.the_path_explorer_mutates_a_copy_of_its_request")
def test_strategy_plan_mutations_reach_the_document_owner():
    "A document probe removes its required field while retaining the operation envelope."
    request = dict(operation="RESEARCH_STRATEGY_PLAN", experiment_document={"alpha_task_ids": [1]})
    changed = [v for v in mutations(request, []) if v[0] == "drop-field"]
    assert changed == [("drop-field", {**request, "experiment_document": {}}, "alpha_task_ids")]
    assert request["experiment_document"] == {"alpha_task_ids": [1]}


@pytest.mark.proves("evaluation.the_path_explorer_mutates_a_copy_of_its_request")
def test_alias_mistakes_change_the_alias_and_keep_the_members_words() -> None:
    """An alias mutation changes the referenced value without replacing its surrounding words."""
    message = {"kind": "CHALLENGE", "text": "H1 conflicts with T2.", "targets": ["H1"]}
    request = {"operation": "COMMITTEE_SUBMIT", "committee_message": message}
    changed = next(value for kind, value, _ in mutations(request, []) if kind == "alias-number")
    assert changed["committee_message"] == {**message, "text": "1 conflicts with T2."}
    assert request["committee_message"] == message
    reply = next(value for kind, value, _ in mutations(request, []) if kind == "reply")
    assert reply["committee_message"] == {**message, "reply_to": "M9999"}
