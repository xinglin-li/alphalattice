"""Goals ledger and exact-read references; numerical owners are stand-ins (OP13, GR1)."""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from threading import Barrier, Timer, local
from types import SimpleNamespace
from typing import Any, Literal
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from alphalattice.capabilities.domain_contracts import project_layout, spawn
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.product_host.composition.goals import GoalApplication
from alphalattice.control.product_host.composition.portfolio_operations_dispatch import (
    PortfolioOperationsDispatch,
)
from alphalattice.control.product_host.composition.roads import UpdateRoad
from alphalattice.control.product_host.publication.goals import (
    GoalStore,
    session_work_declaration,
)
from alphalattice.interface.local_application.activity import ExternalActivityEventDocument
from alphalattice.interface.local_application.answers import declaration_problem
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
    worded_refusal,
)
from alphalattice.interface.local_application.failure_codes import located_failure
from alphalattice.interface.local_application.goals import GoalDeclaration, GoalSession
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument,
    decision_hash,
)
from alphalattice.interface.local_application.questions import PersonConfirmation
from alphalattice.kernel.execution import EVENTS
from tests._support.goal_stores import damaged, goal_store
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.cli_support import cli_environment
from tests.portfolio_strategy_lab.goal_support import (
    DECLARATION,
    NOW,
    _attach,
    _reference,
    _submission,
)
from tests.portfolio_strategy_lab.goal_support import goal_app as goal_app

SESSION = RequestProvenance(vendor="claude-code", session="00000000-0000-4000-8000-000000000001")
SCRIPT = Path(__file__).resolve().parents[3] / "scripts/run_alphalattice.py"


@pytest.mark.parametrize("selector", ["preview", "publication", "receipt", "case"])
def test_goal_attribution_retains_exact_decision_selectors(
    goal_app, monkeypatch, selector: str
) -> None:
    """UIFOLLOW: real request attribution supplies exact selectors, including reused Tasks;
    equal declarations do not associate another Goal, and reading never fills legacy absence.
    """
    app, opened, _calls, _body, _tasks = goal_app
    first = app.store.load(opened["goal_hash"])
    task_id, plan_hash, publication_hash, case_token = (
        str(UUID(int=20)),
        fixture_digest("a"),
        fixture_digest("b"),
        fixture_digest("c"),
    )
    request, body, exact = {
        "preview": (
            Request(operation="EXPERIMENT_PLAN"),
            {"status": "PLANNED", "task_id": None, "plan_hash": plan_hash},
            ("plan_hash", plan_hash),
        ),
        "publication": (
            Request(operation="CRO_REVIEW"),
            {"disposition": "REUSED_EXACT", "review_publication_hash": publication_hash},
            ("review_publication_hash", publication_hash),
        ),
        "receipt": (
            Request(operation="AGENT_ANSWER_SUBMIT", bundle_directory="bundle", agent_answer={}),
            {"status": "ACCEPTED", "receipt": {"task_id": task_id}},
            ("task_id", task_id),
        ),
        "case": (
            Request(
                operation="DATA_ISSUE_PREVIEW",
                data_issue_case_token=case_token,
                data_issue_evidence_hash=fixture_digest("d"),
                data_issue_option_id="option",
                data_issue_option_hash=fixture_digest("e"),
            ),
            {"status": "PREVIEWED"},
            ("case_token", case_token),
        ),
    }[selector]
    app.attribute(first, request, body, SESSION)
    another = {**DECLARATION, "title": "Another study"}
    second = app.operate(Request(operation="GOAL_OPEN", goal_declaration=another), "HUMAN")
    second_id = UUID(str(second["goal_id"]))
    app.store.attribute(second_id, {"operation": request.operation, "task_id": None})
    assert app.decision_attribution()[exact] == {str(first.goal_id)}
    app.attribute(app.store.load(second["goal_hash"]), request, body, SESSION)
    legacy = app.store.attributed(second_id)[0]
    assert all(key not in legacy for key in ("plan_hash", "review_publication_hash", "case_token"))
    before = [app.store.attributed(UUID(int=n)) for n in (1, 2)]
    reads: list[UUID] = []
    original = app.store.attributed

    def attributed(goal_id: UUID):
        reads.append(goal_id)
        return original(goal_id)

    monkeypatch.setattr(app.store, "attributed", attributed)
    assert app.decision_attribution()[exact] == {str(UUID(int=1)), str(UUID(int=2))}
    assert reads == [UUID(int=1), UUID(int=2)], "each retained attribution is read once"
    assert [original(UUID(int=n)) for n in (1, 2)] == before


@pytest.mark.parametrize("malformed", ["entry", "selector"])
def test_decision_attribution_preserves_the_named_corruption_refusal(goal_app, malformed) -> None:
    """An unreadable retained attribution cannot become empty or guessed Goal membership."""
    app, opened, _calls, _body, _tasks = goal_app
    app.attribute(
        app.store.load(opened["goal_hash"]),
        Request(operation="CRO_REVIEW"),
        {"review_publication_hash": fixture_digest("a")},
        SESSION,
    )
    held = [] if malformed == "entry" else {"operation": "CRO_REVIEW", "task_id": []}
    damaged(UUID(int=1), json.dumps(held), entry=0)
    with pytest.raises(ValueError, match=r"^goal\.attribution_invalid$"):
        app.decision_attribution()


@pytest.mark.proves("composition.achieved_goal_has_a_deliverable")
@pytest.mark.parametrize(
    "daily", [None, False, True], ids=["no-committee-offered", "daily-off", "daily-on"]
)
def test_an_achieved_first_use_without_a_declared_slot_still_delivers(goal_app, daily, request):
    from contextlib import ExitStack

    from alphalattice.control.product_host.composition import committee
    from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW
    from alphalattice.control.product_host.composition.goal_check import (
        completion_template,
        resubmit,
    )
    from alphalattice.control.product_host.composition.roads import RoadLedger
    from alphalattice.foundation.data_layer import create_data_root
    from alphalattice.foundation.data_layer.log import HostLog
    from alphalattice.interface.local_application.goals import GoalEnding

    app = goal_app[0]
    declaration = {
        "title": "First use",
        "objective": "Review positions",
        "kind": "FIRST_USE",
        "criteria": [{"criterion_id": "folds", "text": "The result stands for the person"}],
    }
    opened = app.operate(Request(operation="GOAL_OPEN", goal_declaration=declaration), "HUMAN")
    _attach(app, opened)
    goal = app.store.head(UUID(str(opened["goal_id"])))
    task = str(UUID(int=19))
    root = app.workspace / "road-log"
    create_data_root(root)
    resources = ExitStack()
    request.addfinalizer(resources.close)
    log = resources.enter_context(HostLog.open(root))
    roads = RoadLedger("workspace", log=lambda: log)
    app.roads = lambda: roads
    inputs = {"book_task_id": str(UUID(int=20)), "update_task_id": task}
    road = roads.approve(
        EVIDENCE_REVIEW, inputs, caller="EXTERNAL_AUTOMATION", wake=None, requester={}
    )
    app.store.attribute(goal.goal_id, {"review_road": road})
    terminal = {"status": "REVIEW_PUBLISHED"}
    if daily is not None:
        committee.set_daily(app.workspace, enabled=daily, relayed_by="claude-code:fixture")
        selector = {
            "update_task_id": task,
            "update_publication_hash": fixture_digest("e"),
            "position_basis": "CONDITIONAL_ESTIMATE",
        }
        offered = {"operation": "COMMITTEE_OPEN", "update_task_id": task}
        terminal.update(
            next_requests={"committee": offered},
            publication={"subject": selector, "review_publication_hash": fixture_digest("d")},
        )
    roads.ended(road, "ENDED", terminal)
    if daily is not None:
        valid = Request(
            operation="GOAL_SUBMIT",
            goal_id=goal.goal_id,
            goal_submission=_submission(
                deliverables=[{"deliverable_id": "result", "references": ["alpha"]}]
            ),
        )
        held = app.operate(valid, "HUMAN")
        assert held.get("next_action") == "CONVENE_THE_COMMITTEE", held
        assert held["status"] == "REFUSED"
        assert held["next_requests"] == {"committee": offered}
        assert app.store.head(goal.goal_id).state == "OPEN"
        shown = app.operate(Request(operation="GOAL_SHOW", goal_id=goal.goal_id), "HUMAN")
        assert declaration_problem("GOAL_SHOW", shown) is None
        assert shown["next_requests"]["committee"] == offered
        assert not {"submit", "complete"} & shown["next_requests"].keys()
        assert app.first_use_ready_to_complete() is None
        app.store.place_committee(task, goal.goal_id)
        app.store.attribute(
            goal.goal_id,
            {
                "committee_open": {
                    "update_task_id": task,
                    "selector": selector,
                    "closes_at": (NOW + timedelta(minutes=1)).isoformat(),
                }
            },
        )
        assert app.operate(valid, "HUMAN")["next_requests"] == {"committee": offered}
        app.store.attribute(
            goal.goal_id, {"committee_message": {"update_task_id": task, "kind": "VERDICT"}}
        )
        assert app.first_use_ready_to_complete() == app.store.head(goal.goal_id)
    assert 'deliverable_id: "result"' in completion_template(goal)
    bare = GoalEnding.model_validate(
        _submission(
            outcome="PARTLY_ACHIEVED",
            deliverables=[],
            criteria=[{"criterion_id": "folds", "answer": "MET", "evidence": []}],
        )
    )
    corrected = resubmit(
        goal,
        bare,
        [
            {"code": "goal.outcome_contradicts_criteria", "outcome": "ACHIEVED"},
            {"code": "goal.criterion_evidence_required", "criterion_id": "folds"},
        ],
        {"attach:positions": {"goal_reference": {"reference_id": "positions"}}},
    )["goal_submission"]
    assert corrected["deliverables"] == [{"deliverable_id": "result", "references": ["positions"]}]
    empty = app.operate(
        Request(
            operation="GOAL_SUBMIT",
            goal_id=UUID(int=2),
            goal_submission=_submission(deliverables=[]),
        ),
        "HUMAN",
    )
    assert empty["status"] == "INCOMPLETE"
    assert any(item["code"] == "goal.deliverable_missing" for item in empty["missing"])
    partly = app.operate(
        Request(
            operation="GOAL_SUBMIT",
            goal_id=UUID(int=2),
            goal_submission=_submission(outcome="PARTLY_ACHIEVED", deliverables=[]),
        ),
        "HUMAN",
    )
    retry = partly["next_requests"]["resubmit"]
    assert retry["goal_submission"]["deliverables"] == [
        {"deliverable_id": "result", "references": ["alpha"]}
    ]
    done = app.operate(
        PortfolioResearchRequestDocument.model_validate(retry).to_operation_request(), "HUMAN"
    )
    assert done["status"] == "COMPLETE" and done["outcome"] == "ACHIEVED"


def test_a_bound_session_names_neither_its_goal_nor_its_hash(goal_app):
    """A bound session names neither its goal nor its hash."""

    app = goal_app[0]
    taken = app.operate(
        Request(operation="GOAL_TAKE", goal_id=UUID(int=1)), "EXTERNAL_AUTOMATION", SESSION
    )
    assert taken["bound_session"]["session_id"] == SESSION.session
    attached = app.operate(
        Request(
            operation="GOAL_ATTACH",
            change_reason="Attach exact result",
            goal_reference=_reference(),
        ),
        "EXTERNAL_AUTOMATION",
        SESSION,
    )
    assert attached["goal_id"] == str(UUID(int=1)) and attached["revision"] == 2
    shown = app.operate(Request(operation="GOAL_SHOW"), "EXTERNAL_AUTOMATION", SESSION)
    assert shown["goal_hash"] == attached["goal_hash"]
    submitted = app.operate(
        Request(operation="GOAL_SUBMIT", goal_submission=_submission()),
        "EXTERNAL_AUTOMATION",
        SESSION,
    )
    assert submitted.get("failure_code") is None and submitted["goal_id"] == str(UUID(int=1))
    with pytest.raises(ValueError, match=r"goal\.goal_id_required"):
        app.operate(Request(operation="GOAL_SHOW"), "EXTERNAL_AUTOMATION", None)


def test_a_held_reference_declared_again_is_refused_with_its_way_on(goal_app):
    """A held reference declared again is refused with its way on."""

    app, opened = goal_app[:2]
    held = _attach(app, opened)
    again = _reference()
    refused = app.operate(
        Request(
            operation="GOAL_SUBMIT",
            goal_id=UUID(int=1),
            goal_submission=_submission(references=[again]),
        ),
        "EXTERNAL_AUTOMATION",
    )
    assert refused["failure_code"] == "goal.reference_id_already_used"
    assert refused["fields"] == [["goal_submission", "references", 0, "reference_id"]]
    assert refused["expected"] == {"attached_reference_ids": ["alpha"]} and refused["detail"]
    offered = refused["next_requests"]["submit"]
    assert offered["goal_hash"] == held["goal_hash"]
    assert offered["goal_submission"]["references"] == []
    assert offered["goal_submission"]["criteria"][0]["evidence"] == ["alpha"]
    other = {**again, "request": {"operation": "EXPERIMENT_READBACK", "task_id": str(UUID(int=3))}}
    conflict = app.operate(
        Request(
            operation="GOAL_SUBMIT",
            goal_id=UUID(int=1),
            goal_submission=_submission(references=[other]),
        ),
        "EXTERNAL_AUTOMATION",
    )
    assert conflict["failure_code"] == "goal.reference_id_already_used"
    assert "next_requests" not in conflict
    attached = app.operate(
        Request(
            operation="GOAL_ATTACH",
            goal_hash=held["goal_hash"],
            change_reason="Attach again",
            goal_reference=again,
        ),
        "EXTERNAL_AUTOMATION",
    )
    assert attached["fields"] == [["goal_reference", "reference_id"]]
    assert app.store.head(UUID(int=1)).goal_hash == held["goal_hash"]  # nothing was saved
    resent = app.operate(
        PortfolioResearchRequestDocument.model_validate(offered).to_operation_request(),
        "EXTERNAL_AUTOMATION",
    )
    assert resent.get("failure_code") != "goal.reference_id_already_used"


def test_a_revision_conflict_reads_the_goals_latest_revision_by_its_id() -> None:
    """A revision conflict reads the goal's latest revision by its identity."""

    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        goal_refusal,
    )

    goal = uuid4()
    request = SimpleNamespace(operation="GOAL_REVISE", goal_id=goal, goal_hash=fixture_digest("a"))
    answer = goal_refusal(ValueError("goal.revision_conflict_read_latest"), request)  # type: ignore[arg-type]
    assert answer["failure_code"] == "goal.revision_conflict_read_latest"
    assert answer["detail"] == (
        "This goal changed after the revision this request started "
        "from, so nothing was changed. Read its latest revision by the goal's id "
        "(`next_requests.show`), then make the change on that revision."
    )
    assert answer["next_requests"] == {"show": {"operation": "GOAL_SHOW", "goal_id": str(goal)}}


def test_the_goal_schema_offers_a_declaration_to_edit(goal_app, tmp_path, capsys):
    """The goal schema offers a declaration to edit."""

    from alphalattice.interface.local_application.cli import main
    from alphalattice.protocols.research_authoring.selection import load_safe_yaml_document

    app, opened, *_ = goal_app
    target = tmp_path / "goal.yaml"
    assert (
        main(["schema", "show", "goal", "--save-declaration", str(target)], serve=lambda _: 99) == 0
    )
    answer = json.loads(capsys.readouterr().out)
    expected = json.loads(json.dumps(app.operate(Request(operation="GOAL_SCHEMA"), "HUMAN")))
    assert answer["data"] == expected
    assert answer["declaration_file"] == str(target)
    written = target.read_text(encoding="utf-8")
    declaration = GoalDeclaration.model_validate(load_safe_yaml_document(written))
    assert declaration.kind == "RESEARCH" and declaration.criteria[0].criterion_id == "done"

    goal_id = UUID(str(opened["goal_id"]))
    for operation in ("GOAL_OPEN", "GOAL_REVISE", "GOAL_SUBMIT"):
        if operation == "GOAL_SUBMIT":
            reference = {"goal_id": goal_id, "goal_hash": opened["goal_hash"]}
            document = _submission(criteria=[{"criterion_id": "folds", "answer": "UNKNOWN"}])
            field = ["criteria", "0", "answer"]
            request = Request(operation=operation, goal_submission=document, **reference)
        else:
            reference = (
                {}
                if operation == "GOAL_OPEN"
                else {
                    "goal_id": goal_id,
                    "goal_hash": opened["goal_hash"],
                    "change_reason": "Clarify the title",
                }
            )
            document = {**DECLARATION, "title": None}
            field = ["title"]
            request = Request(operation=operation, goal_declaration=document, **reference)
        refused = PortfolioOperationsDispatch._execute_goal(
            SimpleNamespace(goals=app), request, "HUMAN"
        )
        assert refused["failure_code"] == "goal.document_invalid", (operation, refused)
        assert refused["fields"] == [field]
        violations = refused["error_info"]["field_violations"]
        assert [list(map(str, violation["field"])) for violation in violations] == [field]
        assert ".".join(field) in worded_refusal(refused)["detail"]


def test_a_formula_factors_trial_and_packet_are_goal_evidence(goal_app):
    """regression: a goal could not cite a formula factor's trial or review packet, so
    AX11 marked its review criterion MET on a text file listing its exports; both are exact
    reads a goal attaches under DATA_FEATURES, and another stage is refused."""

    from alphalattice.control.product_host.composition.goal_check import goal_refusal

    app, head, calls, _body, _tasks = goal_app
    for reference_id, request in (
        (
            "packet",
            {
                "operation": "FEATURE_REVIEW",
                "feature_plan_hash": fixture_digest("c"),
                "feature_factor_id": "formula_x",
            },
        ),
        ("trial", {"operation": "FEATURE_TRIAL_READBACK", "feature_trial_id": fixture_digest("d")}),
    ):
        reference = {"reference_id": reference_id, "label": reference_id, "request": request}
        wrong_stage = Request(
            operation="GOAL_ATTACH",
            goal_hash=head["goal_hash"],
            change_reason="Another stage",
            goal_reference={**reference, "stage": "ALPHA"},
        )
        with pytest.raises(ValueError, match="reference_operation_not_admitted") as error:
            app.operate(wrong_stage, "HUMAN")
        refusal = goal_refusal(error.value, wrong_stage)
        schema_request = {"operation": "GOAL_SCHEMA"}
        assert (refusal.get("next_requests") or {}).get("schema") == schema_request
        schema = app.operate(Request(**schema_request), "HUMAN")
        assert "in the language of the person's own sentence" in str(schema["detail"])
        assert request["operation"] in schema["grammar"]["stage_reads"]["DATA_FEATURES"]
        head = app.operate(
            Request(
                operation="GOAL_ATTACH",
                goal_hash=head["goal_hash"],
                change_reason="The exact read",
                goal_reference={**reference, "stage": "DATA_FEATURES"},
            ),
            "EXTERNAL_AUTOMATION",
        )
    assert {"FEATURE_REVIEW", "FEATURE_TRIAL_READBACK"} <= {op for op, _caller in calls}
    held = {ref.reference_id: ref.stage for ref in app.store.load(head["goal_hash"]).references}
    assert held == {"packet": "DATA_FEATURES", "trial": "DATA_FEATURES"}

    # regression (the fresh-folder run): a read's field it does not take was refused with an
    # empty path; it is located under the reference's request and names the fields it takes.
    update = {"operation": "RESEARCH_UPDATE_READBACK", "update_task_id": str(UUID(int=4))}
    reference = {"reference_id": "positions", "label": "Positions", "stage": "PORTFOLIO"}
    attach = Request(
        operation="GOAL_ATTACH",
        goal_hash=head["goal_hash"],
        change_reason="The positions",
        goal_reference={**reference, "request": update},
    )
    with pytest.raises(ValidationError) as refused:
        app.operate(attach, "EXTERNAL_AUTOMATION")
    located = located_failure(refused.value, "goal.document_invalid")
    assert located["fields"] == [["request", "update_task_id"]], located
    assert located["allowed_fields"] == {"request": ["strategy_package_id", "task_id"]}
    assert "task_id" in str(located["message"]).partition("update_task_id")[2]

    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )
    from alphalattice.interface.local_application.cli_contract import ANSWER_LANGUAGE

    malformed = Request(
        operation="GOAL_ATTACH",
        goal_hash=head["goal_hash"],
        change_reason="The positions",
        goal_reference={
            **reference,
            "request": {
                "operation": "RESEARCH_UPDATE_READBACK",
                "task_id": "~0000000-0000-0000-0000-000000000000",
                "private_field": "private-value",
                "committee_message": {"kind": "STANCE", "text": "Hold", "positions": [0]},
            },
        },
    )
    for language in ("en", "zh"):
        token = ANSWER_LANGUAGE.set(language)
        try:
            body = PortfolioResearchOperations._execute_goal(
                SimpleNamespace(goals=app), malformed, "EXTERNAL_AUTOMATION"
            )
        finally:
            ANSWER_LANGUAGE.reset(token)
        assert body["failure_code"] == "goal.document_invalid"
        assert body["next_requests"]["schema"] == {"operation": "GOAL_SCHEMA"}
        assert body["reasons"].get("request.task_id") == "uuid_parsing"
        assert "committee_positions_shape" in body["reasons"].values()
        info = body["error_info"]
        paths = [field["field"] for field in info["field_violations"]]
        assert ["request", "task_id"] in paths and ["request", "<unrecognized>"] in paths
        encoded = json.dumps(body)
        assert all(marker not in encoded for marker in ("private_field", "private-value", "~"))
        assert any("\u4e00" <= char <= "\u9fff" for char in info["message"]) == (language == "zh")


def test_goal_revision_reopen_narrative_no_work_and_tamper(goal_app, monkeypatch):
    app, opened, calls, body, _tasks = goal_app
    assert not calls and opened["status"] == "GOAL_SAVED" and opened["state"] == "OPEN"
    attached = _attach(app, opened)
    revised = app.operate(
        Request(
            operation="GOAL_REVISE",
            goal_id=UUID(int=1),
            goal_hash=attached["goal_hash"],
            goal_declaration={**DECLARATION, "title": "Readable title"},
            change_reason="Title only",
        ),
        "HUMAN",
    )
    assert len(calls) == 1  # revisions never invoke execution, PLAN or even another report
    retry = app.operate(
        Request(
            operation="GOAL_REVISE",
            goal_id=UUID(int=1),
            goal_hash=attached["goal_hash"],
            goal_declaration={**DECLARATION, "title": "Readable title"},
            change_reason="Title only",
        ),
        "HUMAN",
    )
    assert retry["goal_hash"] == revised["goal_hash"]
    old = app.store.load(opened["goal_hash"])
    new = app.store.load(revised["goal_hash"])
    assert old.declaration.title == "A study" and new.declaration.title == "Readable title"
    assert new.intent_registered_at == old.intent_registered_at
    assert new.references[0].intent_relation == "QUESTION_RECORDED_BEFORE_TASK_ADMISSION"
    with pytest.raises(ValueError, match="revision_conflict"):
        app.operate(
            Request(
                operation="GOAL_REVISE",
                goal_id=UUID(int=1),
                goal_hash=opened["goal_hash"],
                goal_declaration=DECLARATION,
                change_reason="Stale write",
            ),
            "HUMAN",
        )
    reopened = GoalApplication(
        GoalStore(app.workspace / "artifacts", "workspace"),
        lambda: NOW,
        app.read,
        app.admitted_at,
        app.task_facts,
        workspace=app.workspace,
    )
    from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digests
    from alphalattice.control.workspace_runtime.content_store import full_content_proof
    from alphalattice.interface.local_application import goals as goal_contract

    original = goal_contract.canonical_hash
    digest_calls: list[object] = []

    def counted(value: object) -> str:
        digest_calls.append(value)
        return original(value)

    with monkeypatch.context() as check:
        check.setattr(goal_contract, "canonical_hash", counted)
        for _ in range(2):
            with stage_digests():
                assert reopened.store.load(new.goal_hash) == new
        assert not digest_calls
        with stage_digests(), full_content_proof():
            assert reopened.store.load(new.goal_hash) == new
        assert len(digest_calls) == 1
    report = app.operate(Request(operation="GOAL_EXPORT", goal_hash=new.goal_hash), "HUMAN")
    assert report["gaps"] == [{"stage": "RISK", "failure_code": "goal.stage_not_evidenced"}]
    assert report["portfolio_deliveries"] == [] and "Readable title" in report["html"]
    shown = app.operate(Request(operation="GOAL_SHOW", goal_hash=old.goal_hash), "HUMAN")
    assert shown["goal"]["declaration"]["title"] == "A study"
    assert shown["head"]["goal_hash"] == new.goal_hash
    assert (shown["head"]["state"], shown["head"]["outcome"]) == ("OPEN", None)
    assert app.operate(Request(operation="GOAL_SHOW", goal_id=UUID(int=1)), "HUMAN")[
        "goal_hash"
    ] == (new.goal_hash)
    body["evidence"]["evidence_hash"] = fixture_digest("c")
    assert app.readback(new, "HUMAN")["references"][0]["state"] == "UNAVAILABLE"
    said = new.model_dump_json().replace("Readable title", "Tampered title")
    damaged(new.goal_id, said)
    with pytest.raises(ValueError, match=r"^goal\.text_damaged:"):
        app.store.load(new.goal_hash)


def test_goal_reference_cannot_execute_or_mislabel_and_a_note_rereads_it(goal_app, monkeypatch):
    app, opened, _calls, _body, _tasks = goal_app
    with pytest.raises(ValueError, match="exact_review_required"):
        app.operate(
            Request(
                operation="GOAL_ATTACH",
                goal_hash=opened["goal_hash"],
                change_reason="No implicit latest book",
                goal_reference=_reference(
                    "review",
                    "Review",
                    "EVIDENCE_CRO",
                    operation="EVIDENCE_CRO_EXPORT",
                    review_publication_hash=fixture_digest("a"),
                ),
            ),
            "HUMAN",
        )
    assert not _calls
    for op, stage in (("EXPERIMENT_RUN", "ALPHA"), ("EXPERIMENT_READBACK", "RISK")):
        with pytest.raises(ValueError, match=r"not_admitted|stage_mismatch"):
            app.operate(
                Request(
                    operation="GOAL_ATTACH",
                    goal_hash=opened["goal_hash"],
                    change_reason="Bad reference",
                    goal_reference=_reference(
                        "bad", "Bad", stage, operation=op, task_id=str(UUID(int=2))
                    ),
                ),
                "HUMAN",
            )
    another = _reference("tries", operation="EXPERIENCE_RESEARCH", goal_id=str(UUID(int=9)))
    attach = {"goal_hash": opened["goal_hash"], "change_reason": "Another goal's research"}
    with pytest.raises(ValueError, match=r"^goal\.research_of_another_goal$"):
        app.operate(Request(operation="GOAL_ATTACH", goal_reference=another, **attach), "HUMAN")
    attached = _attach(app, opened)
    note = {
        "statement_id": "reviewed",
        "kind": "DECISION",
        "attribution": "Risk reviewer",
        "text": "No independent validation",
        "evidence": ["alpha"],
        "disposition": "INSUFFICIENT",
    }
    _calls.clear()
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        goal_refusal,
    )
    from alphalattice.interface.local_application.cli_contract import refusal_words

    unsupported = Request(
        operation="GOAL_NOTE",
        goal_hash=attached["goal_hash"],
        change_reason="File attributed review",
        goal_statement={**note, "disposition": "SUPPORTS", "evidence": []},
    )
    with pytest.raises(ValueError, match=r"goal\.conclusion_requires_evidence") as stop:
        app.operate(unsupported, "EXTERNAL_AUTOMATION")
    refusal = goal_refusal(stop.value, unsupported)
    assert refusal["detail"] == refusal_words("goal.conclusion_requires_evidence")["detail"]
    assert refusal["next_action"] == "ATTACH_EVIDENCE_AND_CITE_IT"
    assert refusal["expected"]["attached_reference_ids"] == ["alpha"]
    retry = refusal["next_requests"]["note"]
    assert retry["goal_statement"] == {**unsupported.goal_statement, "evidence": None}
    retry["goal_statement"]["evidence"] = ["alpha"]
    accepted = app.operate(
        PortfolioResearchRequestDocument.model_validate(retry).to_operation_request(),
        "EXTERNAL_AUTOMATION",
    )
    assert app.store.load(accepted["goal_hash"]).statements[0].text == note["text"]
    assert _calls == [("EXPERIMENT_READBACK", "EXTERNAL_AUTOMATION")]
    _body["evidence"]["evidence_hash"] = fixture_digest("e")
    with pytest.raises(ValueError, match="reference_changed"):
        app.operate(
            Request(
                operation="GOAL_NOTE",
                goal_hash=accepted["goal_hash"],
                change_reason="Never cache evidence across requests",
                goal_statement={**note, "statement_id": "reviewed-again"},
            ),
            "EXTERNAL_AUTOMATION",
        )

    # The saved Goal survives a lost history acknowledgement, with one issued hypothesis.
    from alphalattice.interface.local_application import goal_history

    monkeypatch.setattr(goal_history.history, "recording", lambda: True)
    issued: dict[tuple[str, str], str] = {}
    interrupt = {"when": "before"}

    def record_once(goal_id, name, text, attribution):
        key = (goal_id, name)
        if interrupt["when"] == "before":
            interrupt["when"] = "done"
            raise OSError("lost history reply")
        if key not in issued:
            issued[key] = str(goal_history.uuid7())
            if interrupt["when"] == "after":
                interrupt["when"] = "done"
                raise OSError("lost history reply")
        return issued[key]

    def old_record(exists, args, event_type, subject, attrs, **more):
        if event_type == "hypothesis.stated":
            record_once(attrs["goal_id"], attrs["statement_id"], more["text"], more["actor"][1])
        return 1

    monkeypatch.setattr(goal_history.history, "record_new", old_record)
    monkeypatch.setattr(goal_history.history, "record_hypothesis", record_once, raising=False)
    for when in ("before", "after"):
        declared = {**DECLARATION, "title": f"{DECLARATION['title']} ({when})"}
        opened_retry = app.operate(
            Request(operation="GOAL_OPEN", goal_declaration=declared), "HUMAN"
        )
        number = UUID(str(opened_retry["goal_id"]))
        interrupt["when"] = when
        document = {
            "kind": "HYPOTHESIS",
            "attribution": "researcher",
            "text": "Does it work?",
            "disposition": "OPEN",
        }
        if when == "after":
            document["statement_id"] = "named-claim"
        selector = (
            {"goal_hash": opened_retry["goal_hash"]} if when == "before" else {"goal_id": number}
        )
        request = Request(
            operation="GOAL_NOTE",
            change_reason="state the question",
            goal_statement=document,
            **selector,
        )
        with pytest.raises(OSError, match="lost history reply"):
            app.operate(request, "HUMAN")
        answer = app.operate(request, "HUMAN")
        repeated = app.operate(request, "HUMAN")
        assert answer["hypothesis_id"] == repeated["hypothesis_id"]
        assert len(app.store.head(number).statements) == 1
        assert sum(goal == str(number) for goal, _name in issued) == 1


def _team_event(sequence: int, text: str = "A message.", **subject: str) -> Any:
    return ExternalActivityEventDocument(
        event_kind="NATIVE_COORDINATION_MESSAGE",
        producer_id="claude-code-native",
        producer_session="team-session",
        producer_sequence=sequence,
        occurred_at=NOW,
        summary=text,
        subject={"native_host": "claude-code", "native_session_id": SESSION.session, **subject},
    )


def _filed(app: GoalApplication, document: Any) -> dict[str, Any]:
    filed, goal, session = app.file_event(document, None)
    assert goal is not None
    return app.record_event(goal, filed, f"observation-{document.producer_sequence}", session)


def _bundle(app, goal, operation, status, bundle_reference, *, role="ALPHA"):
    """Record one bundle request the goal's Session made, as the Host's attribute does."""
    fields = (
        {"agent_role": role, "bundle_directory": "D:/out/bundle"}
        if operation == "AGENT_BUNDLE_PREPARE"
        else {"agent_answer": {"text": "Read."}, "bundle_directory": "D:/out/bundle"}
    )
    app.attribute(
        goal,
        Request(operation=operation, **fields),
        {"status": status, "bundle_reference": bundle_reference, "agent_role": role},
        SESSION,
    )


@pytest.mark.parametrize("channel", ("PRODUCT_ACCEPTED_ANSWER", "PRODUCT_REVIEW"))
def test_team_events_and_product_facts_are_filed_under_the_goal_their_session_holds(
    goal_app, channel
):
    """Team events and product facts are filed under the goal their session holds."""

    app, opened, _calls, _body, _tasks = goal_app
    _attach(app, opened)
    app.operate(Request(operation="GOAL_TAKE", goal_id=UUID(int=1)), "EXTERNAL_AUTOMATION", SESSION)
    lead = {"native_agent_id": SESSION.session, "role": "research_lead"}
    note = _team_event(
        1, "Costs first.", message_kind="decision", message_id="n-1", goal_id=str(uuid4()), **lead
    )
    filed, _goal, _session = app.file_event(note, None)
    assert filed.subject["goal_id"] == str(UUID(int=1))
    assert _filed(app, note) == {"goal_id": str(UUID(int=1))}
    goal = app.store.head(UUID(int=1))
    _bundle(app, goal, "AGENT_BUNDLE_PREPARE", "AGENT_BUNDLE_READY", fixture_digest("a"))
    record = app.record(app.store.head(UUID(int=1)))
    (assignment,) = record["open_assignments"]
    fields = ("bundle_reference", "agent_role", "task_id", "state")
    assert [assignment[k] for k in fields] == [fixture_digest("a"), "ALPHA", None, "OPEN"]
    assert assignment["prepared_at"] == NOW.isoformat()
    assert assignment["reason"] == "No accepted answer is recorded."
    assert "next_action" not in assignment, "whether to ask for it again is the lead's"
    _bundle(app, goal, "AGENT_ANSWER_SUBMIT", "CORRECT", fixture_digest("a"))
    assert len(app.record(app.store.head(UUID(int=1)))["open_assignments"]) == 1
    _bundle(app, goal, "AGENT_ANSWER_SUBMIT", "ACCEPTED", fixture_digest("a"))
    assert app.record(app.store.head(UUID(int=1)))["open_assignments"] == []
    _bundle(
        app, goal, "AGENT_BUNDLE_PREPARE", "AGENT_BUNDLE_READY", fixture_digest("b"), role="RISK"
    )
    record = app.record(app.store.head(UUID(int=1)))
    kinds = [m["message_kind"] for m in record["conversation"]]
    prepare, submit = "AGENT_BUNDLE_PREPARE", "AGENT_ANSWER_SUBMIT"
    assert kinds == ["decision", prepare, submit, submit, prepare]
    operations = [m for m in record["conversation"] if m["input_channel"] == "PRODUCT_OPERATION"]
    assert {m["agent_session"] for m in operations} == {SESSION.session}
    ready = "AGENT_BUNDLE_READY"
    assert [m["summary"] for m in operations] == [ready, "CORRECT", "ACCEPTED", ready]
    assert record["message_count"] == 5 and record["request_count"] == 4
    page = app.operate(Request(operation="GOAL_EXPORT", goal_id=UUID(int=1)), "HUMAN")["html"]
    assert "<h2>Conversation</h2>" in page and "Costs first." in page
    review = channel == "PRODUCT_REVIEW"
    _filed(
        app,
        _team_event(
            10,
            message_kind="acceptance" if review else "answer",
            input_channel=channel,
            bundle_reference=fixture_digest("b"),
            answer_reference=fixture_digest("c"),
            authorship_basis="HOST_ACCEPTED" if review else "NOT_OBSERVED",
            **lead,
        ),
    )
    follow_up = app.operate(
        Request(
            operation="GOAL_OPEN",
            goal_declaration={**DECLARATION, "title": "A follow-up"},
            change_reason="The next question",
        ),
        "EXTERNAL_AUTOMATION",
        SESSION,
    )
    replayed, _goal, _session = app.file_event(note, None)
    assert replayed.subject["goal_id"] == str(UUID(int=1))
    _later, held, _session = app.file_event(
        _team_event(5, message_kind="plan", message_id="plan-1", **lead), None
    )
    assert held is not None and str(held.goal_id) == follow_up["goal_id"]
    _bundle(
        app, goal, "AGENT_BUNDLE_PREPARE", "AGENT_BUNDLE_READY", fixture_digest("e"), role="CRO"
    )
    pending = app.record(goal)
    assert [a["bundle_reference"] for a in pending["open_assignments"]] == [fixture_digest("e")]
    completed = {a["bundle_reference"]: a for a in pending["closed_assignments"]}
    assert completed[fixture_digest("b")]["state"] == "COMPLETED"
    assert completed[fixture_digest("b")]["receipt"]["answer_reference"] == fixture_digest("c")
    sealed = app.operate(
        Request(operation="GOAL_SUBMIT", goal_id=UUID(int=1), goal_submission=_submission()),
        "EXTERNAL_AUTOMATION",
    )
    assert sealed["status"] == "COMPLETE" and sealed["open_assignments"] == []
    shown = app.operate(Request(operation="GOAL_SHOW", goal_hash=opened["goal_hash"]), "HUMAN")
    assert shown["record"]["open_assignments"] == []
    archived = next(a for a in shown["record"]["closed_assignments"] if a["state"] == "ARCHIVED")
    assert archived["bundle_reference"] == fixture_digest("e")
    assert archived["receipt"] == {"goal_id": sealed["goal_id"], "goal_hash": sealed["goal_hash"]}
    with pytest.raises(ValueError, match="closed_open_a_follow_up"):
        app.file_event(
            _team_event(6, message_kind="plan", message_id="plan-2", **lead),
            RequestProvenance(goal_id=str(UUID(int=1))),
        )
    alone, nothing, _session = app.file_event(
        _team_event(
            7,
            native_session_id="unbound-session",
            native_agent_id="unbound-session",
            role="research_lead",
            message_kind="plan",
            message_id="plan-3",
        ),
        None,
    )
    assert nothing is None and "goal_id" not in alone.subject


def _reading(sequence: int, kind: str = "NATIVE_AGENT_USAGE", **subject: str) -> Any:
    return ExternalActivityEventDocument(
        event_kind=kind,
        producer_id="claude-code-native",
        producer_session="team-session",
        producer_sequence=sequence,
        occurred_at=NOW,
        summary="A reading.",
        subject={"native_host": "claude-code", "native_session_id": SESSION.session, **subject},
    )


def test_a_goal_record_gives_its_sessions_models_and_tokens(goal_app):
    """requirement (AU; LAWS ID7): a goal's record gives each participant's latest
    reading by model, the bridge's mark where a reading differs from the role card, and each
    session's totals by model; an older reading of the same agent and model is replaced."""

    app, opened, _calls, _body, _tasks = goal_app
    _attach(app, opened)
    app.operate(Request(operation="GOAL_TAKE", goal_id=UUID(int=1)), "EXTERNAL_AUTOMATION", SESSION)
    child = {"native_agent_id": "child", "role": "alphalattice_cro"}
    counts = {
        "responses": "2",
        "input_tokens": "6",
        "cache_read_tokens": "2000",
        "cache_write_tokens": "400",
        "output_tokens": "47",
    }
    _filed(app, _reading(1, "NATIVE_SUBAGENT_STOP_HOOK", native_hook_event="SubagentStop", **child))
    old = {"model": "claude-sonnet-5", "efforts": "high", "pin_differs": "model"}
    _filed(app, _reading(2, **old, **counts, **child))
    _filed(app, _reading(3, **old, **{**counts, "responses": "3", "output_tokens": "50"}, **child))
    lead = {"native_agent_id": SESSION.session, "role": "research_lead"}
    _filed(app, _reading(4, model="claude-opus-5-5", efforts="max", **counts, **lead))

    record = app.record(app.store.head(UUID(int=1)))
    (session,) = record["session_usage"]
    assert (session["vendor"], session["session_id"]) == ("claude-code", SESSION.session)
    by_agent = {p["agent_id"]: p for p in session["participants"]}
    assert by_agent["child"]["pin_differs"] == ["model"]
    assert by_agent["child"]["models"] == [
        {
            "model": "claude-sonnet-5",
            "efforts": ["high"],
            "responses": 3,
            "input_tokens": 6,
            "cache_read_tokens": 2000,
            "cache_write_tokens": 400,
            "output_tokens": 50,
            "last_at": None,
        }
    ]
    assert by_agent[SESSION.session]["pin_differs"] == []
    assert session["aggregation"] == "NOT_COMBINED" and "by_model" not in session
    assert record["event_count"] == 4 and record["message_count"] == 0


@pytest.mark.parametrize("host", ("codex", "claude-code"))
@pytest.mark.parametrize("legacy_metadata", (False, True))
def test_goal_usage_projects_the_actual_source_and_latest_record_time(
    goal_app, host, legacy_metadata
):
    app, *_ = goal_app
    provenance = RequestProvenance(vendor=host, session=SESSION.session)
    app.operate(
        Request(operation="GOAL_TAKE", goal_id=UUID(int=1)), "EXTERNAL_AUTOMATION", provenance
    )
    channel = "CODEX_SESSION_FILE" if host == "codex" else "CLAUDE_CODE_SESSION_FILE"
    last_at = "2026-10-06T12:00:00+00:00"
    subject = {
        "native_host": host,
        "native_agent_id": SESSION.session,
        "role": "research_lead",
        "model": "synthetic-model",
        "input_channel": channel,
        "sample_time_kind": "LATEST_USAGE_RECORD_AT",
        "last_at": last_at,
        "responses": "2",
        "input_tokens": "15",
        "cache_read_tokens": "3",
        "cache_write_tokens": "4",
        "output_tokens": "5",
    }
    if legacy_metadata:
        subject.update(source_kind=channel, sampled_at="2026-10-06T11:00:00+00:00")
    _filed(app, _reading(1, **subject))
    (entry,) = app.store.attributed(UUID(int=1))
    assert entry["source_kind"] == channel
    assert entry["sample_time_kind"] == "LATEST_USAGE_RECORD_AT"
    assert entry["last_at"] == entry["sampled_at"] == last_at
    (session,) = app.record(app.store.head(UUID(int=1)))["session_usage"]
    (participant,) = session["participants"]
    (model,) = participant["models"]
    assert session["vendor"] == host and session["aggregation"] == "NOT_COMBINED"
    assert model["source_kind"] == channel
    assert model["sample_time_kind"] == "LATEST_USAGE_RECORD_AT"
    assert model["last_at"] == model["sampled_at"] == last_at
    assert {
        name: model[name]
        for name in (
            "responses",
            "input_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "output_tokens",
        )
    } == {
        "responses": 2,
        "input_tokens": 15,
        "cache_read_tokens": 3,
        "cache_write_tokens": 4,
        "output_tokens": 5,
    }


def test_goal_usage_omits_unknown_latest_counts_and_preserves_genuine_zero(goal_app):
    app, *_ = goal_app
    app.operate(Request(operation="GOAL_TAKE", goal_id=UUID(int=1)), "EXTERNAL_AUTOMATION", SESSION)
    member = {"native_agent_id": "child", "role": "alphalattice_risk", "model": "synthetic-model"}
    _filed(
        app,
        _reading(
            1,
            **member,
            responses="3",
            input_tokens="7",
            cache_read_tokens="4",
            cache_write_tokens="5",
            output_tokens="9",
        ),
    )
    _filed(
        app,
        _reading(
            2,
            **member,
            input_tokens="unobserved",
            cache_read_tokens="0",
            cache_write_tokens="²",
            output_tokens="2",
        ),
    )
    (session,) = app.record(app.store.head(UUID(int=1)))["session_usage"]
    (participant,) = session["participants"]
    (model,) = participant["models"]
    assert session["aggregation"] == "NOT_COMBINED" and "by_model" not in session
    assert model["cache_read_tokens"] == 0 and model["output_tokens"] == 2
    assert {"responses", "input_tokens", "cache_write_tokens"}.isdisjoint(model)
    assert participant["agent_id"] == "child" and model["model"] == "synthetic-model"


@pytest.mark.parametrize("original_goal", (None, UUID(int=1)))
def test_legacy_accepted_goal_context_keeps_an_unknown_packet_without_backfill(
    goal_app, original_goal
):
    app, *_ = goal_app
    key = canonical_hash(["legacy-accepted-context", str(original_goal)])
    assert app.store.event_goal(key, lambda: original_goal) == original_goal

    def must_not_decide_again():
        pytest.fail("A legacy accepted context cannot be replaced by a later dispatch.")

    context = app.store.accepted_answer_context(key, must_not_decide_again)
    assert context.goal_id == original_goal
    assert context.assignment_packet_hash is None and context.assignment_diagnostic is None
    assert app.store.event_goal(key, must_not_decide_again) == original_goal


def test_goal_request_fields_and_other_operations_remain_distinct():
    from alphalattice.interface.local_application.cli import request_of, schema
    from alphalattice.interface.local_application.cli_contract import command_table

    installed = {
        "result_hash": fixture_digest("a"),
        "report_hash": fixture_digest("b"),
        "readouts": {"cumulative_net_wealth": 0.9},
        "window": {"selected_session_count": 42},
    }
    assert GoalApplication._summary(installed) == installed
    request = PortfolioResearchRequestDocument(
        operation="GOAL_LIST", history_limit=5
    ).to_operation_request()
    assert request.operation == "GOAL_LIST"
    assert request.history_limit == 5 and request.page_size is None
    goal_list = schema("GOAL_LIST")
    new_fields = {"page_size", "page_token"}
    assert new_fields <= goal_list["properties"].keys()
    assert "next_page_token" in goal_list["answer_schema"]["properties"]
    assert "next_page_token" not in goal_list["answer_schema"]["required"]
    assert new_fields <= set(command_table()["fields"]["GOAL_LIST"]["allowed"])
    assert request_of(["goal", "list", "--page-size", "3", "--page-token", "opaque"]) == {
        "operation": "GOAL_LIST",
        "page_size": 3,
        "page_token": "opaque",
    }
    for sibling in ("GOAL_SHOW", "TASKS", "DATA_ISSUES", "RESEARCH_HISTORY", "EXPERIENCE_READ"):
        assert new_fields.isdisjoint(Request.field_contract(sibling)[1])
        assert new_fields.isdisjoint(command_table()["fields"][sibling]["allowed"])
        assert new_fields.isdisjoint(schema(sibling)["properties"])
        with pytest.raises(ValueError, match=r"operation_field_not_allowed:page_size,page_token"):
            PortfolioResearchRequestDocument(operation=sibling, page_size=1, page_token="opaque")
    with pytest.raises(ValueError, match=r"^goal\.pagination_modes_conflict$"):
        Request(operation="GOAL_LIST", page_size=1, history_cursor="old")
    with pytest.raises(ValueError, match=r"^goal\.page_size_outside_1_50$"):
        Request(operation="GOAL_LIST", page_size=51)
    with pytest.raises(ValueError, match="not_allowed"):
        PortfolioResearchRequestDocument(
            operation="EXPERIMENT_RUN",
            experiment_plan_hash=fixture_digest("a"),
            goal_hash=fixture_digest("b"),
        )
    with pytest.raises(ValueError, match="not_allowed"):
        PortfolioResearchRequestDocument(
            operation="GOAL_SHOW", goal_hash=fixture_digest("b"), spec={}
        )


def test_changed_objective_does_not_relabel_old_intent_and_comparison_refusal_is_evidence(
    goal_app,
):
    app, opened, _calls, body, _tasks = goal_app
    attached = _attach(app, opened)
    revised = app.operate(
        Request(
            operation="GOAL_REVISE",
            goal_id=UUID(int=1),
            goal_hash=attached["goal_hash"],
            goal_declaration={**DECLARATION, "objective": "A different post-observation question"},
            change_reason="Changed research design",
        ),
        "HUMAN",
    )
    assert app.store.load(revised["goal_hash"]).references[0].intent_relation == "POST_HOC"
    assert (
        app.store.load(attached["goal_hash"]).references[0].intent_relation
        == "QUESTION_RECORDED_BEFORE_TASK_ADMISSION"
    )
    body.clear()
    body.update(
        status="REFUSED", failure_code="portfolio_research.comparison_completed_books_required"
    )
    outcome = app.operate(
        Request(
            operation="GOAL_ATTACH",
            goal_hash=revised["goal_hash"],
            change_reason="Preserve incompatibility",
            goal_reference=_reference(
                "incompatible",
                "Not comparable",
                "PORTFOLIO",
                operation="EXPERIMENT_COMPARE",
                left_task_id=str(UUID(int=2)),
                right_task_id=str(UUID(int=3)),
            ),
        ),
        "HUMAN",
    )
    row = app.readback(app.store.load(outcome["goal_hash"]), "HUMAN")["references"][1]
    assert row["state"] == "VERIFIED_REFUSAL"
    assert row["summary"]["owner_refusal"] == body
    assert "dimensions" not in row["summary"]


def test_goal_keeps_descriptive_alpha_comparison_fold_evidence(goal_app):
    app, opened, _calls, body, _tasks = goal_app
    body.clear()
    body.update(
        status="COMPARABLE",
        disposition="DESCRIPTIVE_ALPHA_COMPARISON_NO_SELECTION",
        left={"task_id": str(UUID(int=2)), "candidate_id": "ridge-alpha-1"},
        right={"task_id": str(UUID(int=3)), "candidate_id": "ridge-alpha-100"},
        declared_parameter_difference={"left": {"alpha": 1.0}, "right": {"alpha": 100.0}},
        score_support={"scored_row_count": 12, "common_surface_row_count": 12},
        folds=[
            {
                "fold_commitment_hash": fixture_digest("a"),
                "left": {"status": "DEVELOPMENT_EVALUATED", "metrics": {"rank_ic": 0.1}},
                "right": {"status": "DEVELOPMENT_EVALUATED", "metrics": {"rank_ic": 0.2}},
            }
        ],
        limitations=["NO_STATISTICAL_SIGNIFICANCE_OR_SELECTION_CLAIM"],
    )
    outcome = app.operate(
        Request(
            operation="GOAL_ATTACH",
            goal_hash=opened["goal_hash"],
            change_reason="Attach exact descriptive Alpha comparison",
            goal_reference=_reference(
                "alpha-comparison",
                "Ridge regularization comparison",
                operation="EXPERIMENT_ALPHA_COMPARE",
                left_task_id=str(UUID(int=2)),
                left_candidate_id="ridge-alpha-1",
                right_task_id=str(UUID(int=3)),
                right_candidate_id="ridge-alpha-100",
            ),
        ),
        "HUMAN",
    )
    row = app.readback(app.store.load(outcome["goal_hash"]), "HUMAN")["references"][0]
    assert row["state"] == "VERIFIED_READBACK"
    assert row["summary"]["disposition"] == "DESCRIPTIVE_ALPHA_COMPARISON_NO_SELECTION"
    assert row["summary"]["folds"] == body["folds"]
    assert row["summary"]["score_support"] == body["score_support"]


def test_goal_show_reuses_identical_owner_read_but_verifies_every_reference(goal_app):
    app, opened, calls, _body, _tasks = goal_app
    attached = _attach(app, opened)
    duplicated = _attach(app, attached, reference_id="alpha-again")
    calls.clear()

    report = app.operate(Request(operation="GOAL_SHOW", goal_hash=duplicated["goal_hash"]), "HUMAN")

    assert [row["state"] for row in report["references"]] == [
        "VERIFIED_READBACK",
        "VERIFIED_READBACK",
    ]
    assert report["verification_counts"] == {
        "request_scoped": True,
        "reference_verification_count": 2,
        "owner_read_count": 1,
        "owner_read_cache_hits": 1,
    }
    assert calls == [("EXPERIMENT_READBACK", "HUMAN")]


@pytest.mark.proves("composition.goal_export_proves_its_sources")
@pytest.mark.parametrize(
    "operation",
    ["GOAL_SHOW", "GOAL_EXPORT", "GOAL_REFERENCE"],
    ids=["GOAL_SHOW", "GOAL_EXPORT", "GOAL_REFERENCE"],
)
def test_composed_goal_reads_answer_from_kept_sources_and_an_export_refuses_tamper(
    live, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str, kept_here: bool
):
    """tamper: a Goal read answers from its sealed source kept since the attach until the file's
    change stamp moves, and a Goal export proves it in full; both refuse a change by name."""
    from alphalattice.control.workspace_runtime.content_store import (
        ContentAddressedStore,
        verified_model_read_scope,
    )
    from alphalattice.kernel.identity import file_stamp
    from tests.workspace_task_runner.task_control_support import task_contract

    envelope, task_goal, plan = task_contract(salt=f"goal-source-reuse-{operation}")
    task = live.session.task_control_registry.admit(
        input_envelope=envelope,
        goal=task_goal,
        plan=plan,
        observed_at=NOW,
    ).record

    class FrozenResult(BaseModel):
        model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

        content_hash: str
        text: Literal["sealed"]
        score: float

    store = ContentAddressedStore(tmp_path / "results", uri_prefix="artifact://goal-test")
    value = FrozenResult(content_hash=fixture_digest("b"), text="sealed", score=-1.0)
    store.publish_model(category="results", value=value, identity_field="content_hash")
    path = store.artifact_path(category="results", content_hash=value.content_hash)
    calls = []
    current = {"status": "EXPERIMENT_PUBLISHED"}

    def read(request, caller):
        calls.append((request.operation, caller))
        assert request.operation == "EXPERIMENT_READBACK"
        assert request.task_id == task.task_id
        # A nested numerical owner's opt-in joins the Host's outer policy.
        with verified_model_read_scope():
            result = store.load_model(
                category="results",
                content_hash=value.content_hash,
                model=FrozenResult,
                identity_field="content_hash",
            )
        return {
            "status": current["status"],
            "task_id": str(task.task_id),
            "program": {"program_hash": fixture_digest("a"), "kind": "alpha.model-development"},
            "evidence": {"evidence_hash": result.content_hash},
            "result": {"score": result.score},
        }

    # This is GoalApplication's public reader dependency, composed by the real Host.
    live.operations.goals.read = read
    opened = live.operations.execute(
        Request(
            operation="GOAL_OPEN",
            goal_declaration=DECLARATION,
            change_reason="Register before execution",
        )
    )
    attached = live.operations.execute(
        Request(
            operation="GOAL_ATTACH",
            goal_hash=opened["goal_hash"],
            change_reason="Attach the exact result",
            goal_reference=_reference(operation="EXPERIMENT_READBACK", task_id=str(task.task_id)),
        )
    )
    assert attached.get("failure_code") is None, attached
    calls.clear()
    source_reads = []
    original_open = Path.open

    def open_file(self, mode="r", *args, **kwargs):
        if self == path and mode == "rb":
            source_reads.append(self)
        return original_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_file)
    request = Request(
        operation=operation,
        goal_hash=attached["goal_hash"],
        goal_reference_id="alpha" if operation == "GOAL_REFERENCE" else None,
    )

    def reference(answer):
        return answer["reference"] if operation == "GOAL_REFERENCE" else answer["references"][0]

    exported = operation == "GOAL_EXPORT"
    first = live.operations.execute(request)
    first_reads = len(source_reads)
    second = live.operations.execute(request)
    # A read answers from the value kept since the attach; an export, or a file system that keeps
    # nothing, reads the bytes each time.
    assert first_reads == (1 if exported or not kept_here else 0)
    assert len(source_reads) == 2 * first_reads
    assert calls == [("EXPERIMENT_READBACK", "HUMAN")] * 2
    assert first == second
    assert reference(second)["state"] == "VERIFIED_READBACK"
    assert reference(second)["summary"]["result"] == {"score": -1.0}
    if operation != "GOAL_REFERENCE":
        assert second["gaps"] == [{"stage": "RISK", "failure_code": "goal.stage_not_evidenced"}]

    # The immutable leaf can be reused; a live owner's Task standing and gaps cannot.
    current["status"] = "EXPERIMENT_RUNNING"
    pending = live.operations.execute(request)
    assert len(calls) == 3
    assert reference(pending)["state"] == "VERIFIED_TASK_STATE"
    assert reference(pending)["summary"]["status"] == "EXPERIMENT_RUNNING"
    if operation != "GOAL_REFERENCE":
        assert pending["gaps"][0] == {
            "reference_id": "alpha",
            "failure_code": "goal.task_not_succeeded",
        }

    original = path.read_bytes()
    stat, seen = path.stat(), file_stamp(path)
    changed = original.replace(b'"sealed"', b'"broken"')
    assert changed != original and len(changed) == len(original)
    path.write_bytes(changed)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert (path.stat().st_size, path.stat().st_mtime_ns) == (stat.st_size, stat.st_mtime_ns)
    tampered = live.operations.execute(request)
    assert len(calls) == 4
    # A rewrite in place moves the change time even with its modification time put back, so a
    # read takes the changed bytes and refuses them by name; only a rewrite inside the same tick
    # of that clock leaves the stamp, and the kept value, as they were.
    if not exported and kept_here and file_stamp(path) == seen:
        assert reference(tampered)["state"] == "VERIFIED_TASK_STATE"
        return
    assert reference(tampered)["state"] == "UNAVAILABLE"
    assert reference(tampered)["failure_code"] == "content_store.artifact_tampered"
    assert "summary" not in reference(tampered)
    if operation != "GOAL_REFERENCE":
        assert tampered["gaps"][0] == {
            "reference_id": "alpha",
            "failure_code": "content_store.artifact_tampered",
        }


def test_goal_reference_verifies_only_selected_owner_and_preserves_full_readback(
    goal_app, monkeypatch
):
    """regression: opening one saved reference read every reference's owner."""
    app, opened, calls, _body, _tasks = goal_app
    original_read = app.read
    comparison = {
        "status": "REFUSED",
        "failure_code": "portfolio_research.comparison_completed_books_required",
    }

    def read(request, caller):
        if request.operation == "EXPERIMENT_COMPARE":
            calls.append((request.operation, caller))
            return deepcopy(comparison)
        return original_read(request, caller)

    monkeypatch.setattr(app, "read", read)
    attached = _attach(app, opened)
    duplicated = _attach(app, attached, reference_id="alpha-again")
    complete = app.operate(
        Request(
            operation="GOAL_ATTACH",
            goal_hash=duplicated["goal_hash"],
            change_reason="Retain the unrelated comparison refusal",
            goal_reference=_reference(
                "comparison",
                "Unrelated comparison",
                "PORTFOLIO",
                operation="EXPERIMENT_COMPARE",
                left_task_id=str(UUID(int=2)),
                right_task_id=str(UUID(int=3)),
            ),
        ),
        "HUMAN",
    )
    calls.clear()

    selected = app.operate(
        Request(
            operation="GOAL_REFERENCE",
            goal_hash=complete["goal_hash"],
            goal_reference_id="alpha-again",
        ),
        "HUMAN",
    )

    assert selected["status"] == "GOAL_REFERENCE_READBACK"
    assert selected["goal_hash"] == complete["goal_hash"]
    assert selected["reference"]["reference"]["reference_id"] == "alpha-again"
    assert selected["reference"]["state"] == "VERIFIED_READBACK"
    assert selected["evidence_verification"] == "SELECTED_REFERENCE"
    assert "gaps" not in selected and "references" not in selected
    assert selected["verification_counts"] == {
        "request_scoped": True,
        "reference_verification_count": 1,
        "owner_read_count": 1,
        "owner_read_cache_hits": 0,
    }
    assert calls == [("EXPERIMENT_READBACK", "HUMAN")]

    calls.clear()
    whole = app.operate(Request(operation="GOAL_SHOW", goal_hash=complete["goal_hash"]), "HUMAN")
    assert whole["evidence_verification"] == "COMPLETE"
    assert selected["reference"] == whole["references"][1]
    assert whole["verification_counts"] == {
        "request_scoped": True,
        "reference_verification_count": 3,
        "owner_read_count": 2,
        "owner_read_cache_hits": 1,
    }
    assert calls == [("EXPERIMENT_READBACK", "HUMAN"), ("EXPERIMENT_COMPARE", "HUMAN")]

    calls.clear()
    refused = app.operate(
        Request(
            operation="GOAL_REFERENCE",
            goal_hash=complete["goal_hash"],
            goal_reference_id="comparison",
        ),
        "HUMAN",
    )
    assert calls == [("EXPERIMENT_COMPARE", "HUMAN")]
    assert refused["reference"] == whole["references"][2]
    assert refused["reference"]["state"] == "VERIFIED_REFUSAL"
    assert refused["reference"]["summary"]["owner_refusal"] == comparison


@pytest.mark.parametrize(
    ("change", "expected_code"),
    [
        ("identity", "goal.reference_changed_reattach_explicitly"),
        ("refusal", "research_experiment.publication_evidence_mismatch"),
    ],
)
def test_goal_reference_rechecks_identity_and_preserves_named_owner_unavailability(
    goal_app, change, expected_code
):
    app, opened, calls, body, _tasks = goal_app
    attached = _attach(app, opened)
    request = Request(
        operation="GOAL_REFERENCE",
        goal_hash=attached["goal_hash"],
        goal_reference_id="alpha",
    )
    assert app.operate(request, "HUMAN")["reference"]["state"] == "VERIFIED_READBACK"
    if change == "identity":
        body["evidence"]["evidence_hash"] = fixture_digest("c")
    else:
        body.clear()
        body.update(status="REFUSED", failure_code=expected_code)
    calls.clear()

    selected = app.operate(request, "HUMAN")

    assert calls == [("EXPERIMENT_READBACK", "HUMAN")]
    assert selected["reference"]["state"] == "UNAVAILABLE"
    assert selected["reference"]["failure_code"] == expected_code
    assert "summary" not in selected["reference"]
    assert selected["verification_counts"] == {
        "request_scoped": True,
        "reference_verification_count": 1,
        "owner_read_count": 1,
        "owner_read_cache_hits": 0,
    }
    whole = app.operate(Request(operation="GOAL_SHOW", goal_hash=attached["goal_hash"]), "HUMAN")
    assert selected["reference"] == whole["references"][0]
    assert whole["gaps"][0] == {"reference_id": "alpha", "failure_code": expected_code}


@pytest.mark.parametrize("reference_id", ["absent", "alpha-again"])
def test_goal_reference_requires_a_reference_in_the_exact_saved_revision(goal_app, reference_id):
    app, opened, calls, _body, _tasks = goal_app
    attached = _attach(app, opened)
    _attach(app, attached, reference_id="alpha-again")
    calls.clear()

    with pytest.raises(ValueError, match=r"^goal\.reference_not_found$"):
        app.operate(
            Request(
                operation="GOAL_REFERENCE",
                goal_hash=attached["goal_hash"],
                goal_reference_id=reference_id,
            ),
            "HUMAN",
        )

    assert calls == []


def _relay_pm_response(app, document, monkeypatch):
    """The recorded requester is the relay's session, even when the note names its speaker."""
    from alphalattice.interface.local_application import goal_history

    goal = app.store.load(document["goal_hash"])
    goal_id = goal.goal_id
    app.store.bind(GoalSession(vendor=SESSION.vendor, session_id=SESSION.session), goal_id)
    words = document["goal_statement"]["text"]
    request = Request(**document)
    refused = r"^person_confirmation\.not_the_persons_words$"
    with pytest.raises(ValueError, match=refused):
        app.operate(request, "EXTERNAL_AUTOMATION", SESSION)
    assert app.store.head(goal_id) == goal

    confirmation = PersonConfirmation(
        question="What do you make of this conclusion?",
        words=words,
        decision_hash=decision_hash(document),
    )
    relayed = PortfolioResearchRequestDocument.model_validate(
        document | {"person_confirmation": confirmation.model_dump(mode="json")}
    ).to_operation_request()
    with pytest.raises(ValueError, match=refused):
        app.operate(relayed, "EXTERNAL_AUTOMATION", SESSION)
    wrong = replace(
        relayed, person_confirmation=confirmation.model_copy(update={"words": "Different words"})
    )
    checked = replace(SESSION, relayed=True)
    with pytest.raises(ValueError, match=refused):
        app.operate(wrong, "EXTERNAL_AUTOMATION", checked)
    assert app.store.head(goal_id) == goal

    witnesses: list[tuple] = []
    monkeypatch.setattr(
        goal_history.history,
        "record",
        lambda name, subject, attributes, *, text, actor: witnesses.append(
            (name, subject, attributes, text, actor)
        ),
    )
    receipt = app.relayed(relayed, "EXTERNAL_AUTOMATION", None, SESSION)
    assert receipt is not None and receipt["words"] == words
    dispatcher = SimpleNamespace(
        observer=None,
        _recovery_context=lambda request: None,
        _execute_within_memory=lambda request, caller, **_: app.operate(
            request, caller, REQUEST_PROVENANCE.get()
        ),
    )
    scope = REQUEST_PROVENANCE.set(checked)
    try:
        answer = PortfolioOperationsDispatch._execute_observed(
            dispatcher, relayed, caller="EXTERNAL_AUTOMATION"
        )
    finally:
        REQUEST_PROVENANCE.reset(scope)
    saved = app.store.load(answer["goal_hash"])
    assert saved.submitted_by == "EXTERNAL_AUTOMATION"
    assert saved.statements[0].text == words
    assert witnesses == [
        (
            "feedback.given",
            ("goal", str(goal_id)),
            {"adopted": False, "relayed": True},
            words,
            ("agent", f"{SESSION.vendor}:{SESSION.session}"),
        )
    ]
    return answer


@pytest.mark.parametrize("kind", ["DECISION", "PM_RESPONSE"])
def test_goal_narrative_reads_the_saved_revision_without_any_owner_read(
    goal_app, monkeypatch, kind
):
    app, opened, calls, body, _tasks = goal_app
    attached = _attach(app, opened)
    document = {
        "operation": "GOAL_NOTE",
        "goal_hash": attached["goal_hash"],
        "change_reason": "Record what the evidence leaves open",
        "goal_statement": {
            "statement_id": "open-question",
            "kind": kind,
            "attribution": "Researcher",
            "text": "Costs remain unmeasured",
            "evidence": ["alpha"],
            "disposition": "REJECTED" if kind == "PM_RESPONSE" else "OPEN",
        },
    }
    if kind == "PM_RESPONSE":
        noted = _relay_pm_response(app, document, monkeypatch)
    else:
        noted = app.operate(Request(**document), "HUMAN")
    calls.clear()
    body["evidence"]["evidence_hash"] = fixture_digest(
        "c"
    )  # the owner has moved on since the attach

    narrative = app.operate(
        Request(operation="GOAL_NARRATIVE", goal_hash=noted["goal_hash"]), "HUMAN"
    )

    assert calls == []
    assert narrative["status"] == "GOAL_NARRATIVE"
    assert narrative["evidence_verification"] == "NOT_PERFORMED"
    assert "gaps" not in narrative and "verification_counts" not in narrative
    assert [row["state"] for row in narrative["references"]] == ["SAVED_NOT_VERIFIED"]
    assert narrative["goal"]["statements"][0]["text"] == "Costs remain unmeasured"
    assert [choice["statement_id"] for choice in narrative["open_choices"]] == (
        [] if kind == "PM_RESPONSE" else ["open-question"]
    )
    assert narrative["statement_context"]["open-question"]["design"] == "CURRENT_DESIGN"
    assert narrative["head_hash"] == noted["goal_hash"]
    assert narrative["next_requests"]["show"] == {
        "operation": "GOAL_SHOW",
        "goal_id": str(UUID(int=1)),
    }

    verified = app.operate(Request(operation="GOAL_SHOW", goal_hash=noted["goal_hash"]), "HUMAN")
    assert calls == [("EXPERIMENT_READBACK", "HUMAN")]
    assert verified["evidence_verification"] == "COMPLETE"
    assert verified["references"][0]["state"] == "UNAVAILABLE"
    assert verified["gaps"][0]["reference_id"] == "alpha"
    for key in ("goal", "statement_context", "head_hash", "outcome", "open_choices", "record"):
        assert verified[key] == narrative[key]
    listed = app.operate(Request(operation="GOAL_LIST"), "HUMAN")["goals"]
    assert [(row["state"], row["outcome"]) for row in listed] == [("OPEN", None)]

    held = app.store.load(noted["goal_hash"])
    damaged(held.goal_id, held.model_dump_json().replace("Costs remain", "Costs never"))
    with pytest.raises(ValueError, match=r"^goal\.text_damaged:"):
        app.operate(Request(operation="GOAL_NARRATIVE", goal_hash=noted["goal_hash"]), "HUMAN")


@pytest.mark.proves("product_host.a_narrative_wait_answers_when_its_goal_moves")
def test_a_narrative_wait_answers_on_its_goals_or_its_tasks_event(goal_app, monkeypatch):
    """requirement: GOAL_NARRATIVE with wait_seconds answers at once when its mark moved from
    goal_seen, on a row its goal keeps or any Task's move (within one millisecond too), and with
    the mark unchanged at its bound when nothing moves; each read traverses its goal once."""
    app, opened, _calls, _body, tasks = goal_app
    task_id = UUID(int=31)
    goal = app.store.load(opened["goal_hash"])
    tasks[task_id] = ("factor_research", "RUNNING", NOW, None, 1)
    app.attribute(
        goal,
        Request(operation="EXPERIMENT_RUN", experiment_plan_hash=fixture_digest("p")),
        {"status": "ADMITTED", "task_id": str(task_id)},
        SESSION,
    )

    def narrative(seen: str | None = None, wait: float | None = None) -> tuple[str, float]:
        began = time.monotonic()
        request = Request(
            operation="GOAL_NARRATIVE", goal_id=goal.goal_id, goal_seen=seen, wait_seconds=wait
        )
        return app.operate(request, "HUMAN")["narrative_mark"], time.monotonic() - began

    traversals, attributed = [], app.store.attributed
    monkeypatch.setattr(
        app.store, "attributed", lambda key: traversals.append(key) or attributed(key)
    )
    mark, _ = narrative()
    assert traversals == [goal.goal_id]  # the rows and the mark come from one traversal
    moved, seconds = narrative("0" * 16, 10.0)  # moved on from that mark already
    assert moved == mark and seconds < 5, seconds
    still, seconds = narrative(mark, 0.3)
    assert still == mark and seconds >= 0.3

    def finish() -> None:
        tasks[task_id] = ("factor_research", "SUCCEEDED", NOW, None, 2)  # the same clock
        EVENTS.publish(("task", str(task_id)))  # as Task Control's row about the Task does

    def file() -> None:
        _bundle(app, goal, "AGENT_BUNDLE_PREPARE", "AGENT_BUNDLE_READY", fixture_digest("a"))

    for move in (finish, file):
        timer = Timer(0.2, move)
        timer.start()
        moved, seconds = narrative(mark, 10.0)
        timer.join(5)
        assert moved != mark and seconds < 5, (move.__name__, seconds)
        mark = moved


def test_a_submission_is_checked_against_the_record_and_names_what_is_missing(goal_app):
    """requirement (OP13): the Host checks only what it can decide, against its own record of
    the goal's Tasks, and answers each missing item; a complete record seals the goal."""

    app, opened, _calls, _body, tasks = goal_app
    attached = _attach(app, opened)
    goal = app.store.load(attached["goal_hash"])
    done, running, stuck, resent = UUID(int=11), UUID(int=12), UUID(int=13), UUID(int=14)
    # A stopped install the same request finished later, and an install for another request
    # that the later success does not continue.
    installed, superseded, alone = UUID(int=15), UUID(int=16), UUID(int=17)
    tasks.update(
        {
            done: ("alpha_research.development", "SUCCEEDED", None),
            running: ("alpha_research.development", "RUNNING", None),
            stuck: ("alpha_research.development", "RECOVERY_REQUIRED", None),
            resent: ("alpha_research.development", "BLOCKED", None, done),  # done continued it
            installed: ("evidence_install", "SUCCEEDED", NOW + timedelta(minutes=2), None, 1, "a"),
            superseded: ("evidence_install", "BLOCKED", NOW + timedelta(minutes=1), None, 1, "a"),
            alone: ("evidence_install", "BLOCKED", NOW + timedelta(minutes=1), None, 1, "b"),
        }
    )
    for task in (done, running, stuck, resent, installed, superseded, alone):
        app.attribute(
            goal,
            Request(operation="EXPERIMENT_RUN", experiment_plan_hash=fixture_digest("p")),
            {"status": "ADMITTED", "task_id": str(task)},
            SESSION,
        )
    shown = app.operate(Request(operation="GOAL_SHOW", goal_id=UUID(int=1)), "HUMAN")
    assert shown["record"]["request_count"] == 7
    assert shown["record"]["sessions"] == [{"vendor": "claude-code", "session_id": SESSION.session}]
    listed = app.operate(Request(operation="GOAL_LIST"), "HUMAN")["goals"]
    assert listed[0]["sessions"] == shown["record"]["sessions"], "U23: a row names its sessions"
    # an open goal has no deliverables and no check yet; a session lists its own goals.
    assert listed[0]["deliverables"] is None and listed[0]["completion"] is None
    mine = app.operate(Request(operation="GOAL_LIST", agent_session=SESSION.session), "HUMAN")
    assert [row["goal_id"] for row in mine["goals"]] == [str(UUID(int=1))]
    assert mine["goals"][0]["sessions"] == shown["record"]["sessions"]
    others = app.operate(Request(operation="GOAL_LIST", agent_session="nobody"), "HUMAN")
    assert others["goals"] == [] and others["next_cursor"] is None

    first = app.operate(
        Request(
            operation="GOAL_SUBMIT",
            goal_id=UUID(int=1),
            goal_submission=_submission(
                criteria=[{"criterion_id": "folds", "answer": "MET"}],
                deliverables=[],
                findings=[{"finding_id": "f", "text": "Cited", "evidence": ["nowhere"]}],
            ),
        ),
        "EXTERNAL_AUTOMATION",
    )
    assert first["status"] == "INCOMPLETE"
    assert {
        (
            m["code"],
            m.get("task_id")
            or m.get("criterion_id")
            or m.get("deliverable_id")
            or m.get("reference_id"),
        )
        for m in first["missing"]
    } == {
        ("goal.criterion_evidence_required", "folds"),
        ("goal.deliverable_missing", "evidence"),
        ("goal.reference_absent", "nowhere"),
        ("goal.task_running", str(running)),
        ("goal.task_unaccounted", str(stuck)),
        ("goal.task_unaccounted", str(alone)),
    }
    assert app.store.head(UUID(int=1)).state == "OPEN"  # nothing was sealed

    tasks[running] = ("alpha_research.development", "SUCCEEDED", None)
    tasks[alone] = ("evidence_install", "CANCELLED", NOW + timedelta(minutes=3))  # closed by them
    sealed = app.operate(
        Request(
            operation="GOAL_SUBMIT",
            goal_id=UUID(int=1),
            goal_submission=_submission(
                problems=[
                    {"problem_id": "stuck", "text": "Needs recovery", "task_ids": [str(stuck)]}
                ],
                files=[
                    {
                        "reference_id": "notes",
                        "name": "notes.md",
                        "media_type": "text/markdown",
                        "text": "# Decision notes",
                    }
                ],
            ),
        ),
        "EXTERNAL_AUTOMATION",
    )
    assert sealed["status"] == "COMPLETE" and sealed["outcome"] == "ACHIEVED"
    closed = app.store.head(UUID(int=1))
    assert closed.state == "COMPLETE" and closed.submission.files[0].text == "# Decision notes"
    assert {(t.task_id, t.continued_by) for t in closed.completion.tasks} == {
        (done, None),
        (running, None),
        (stuck, None),
        (resent, done),
        (installed, None),
        (superseded, installed),
        (alone, None),
    }
    assert closed.completion.sessions[0].session_id == SESSION.session
    # a complete goal's row names its deliverables and when the Host checked it.
    (row,) = app.operate(Request(operation="GOAL_LIST", agent_session=SESSION.session), "HUMAN")[
        "goals"
    ]
    assert row["deliverables"] == [
        {
            "deliverable_id": "evidence",
            "kind": "RESULT",
            "description": "The exact result",
            "reference_count": 1,
        }
    ]
    assert row["completion"] == {"checked_at": closed.completion.checked_at.isoformat()}
    for operation, extra in (
        ("GOAL_SUBMIT", {"goal_id": UUID(int=1), "goal_submission": _submission()}),
        ("GOAL_ABANDON", {"goal_id": UUID(int=1), "change_reason": "Too late"}),
    ):
        with pytest.raises(ValueError, match="closed"):
            app.operate(Request(operation=operation, **extra), "HUMAN")
    with pytest.raises(ValueError, match="closed"):
        _attach(app, sealed, reference_id="late")
    with pytest.raises(ValueError, match="closed"):
        app.attributed_goal(RequestProvenance(goal_id=str(UUID(int=1))))


def test_goal_task_fact_refetches_its_offset_update_time_after_restart(goal_app):
    """A goal reads the current Task Control clock each time and preserves its UTC offset."""

    app, opened, _calls, _body, tasks = goal_app
    task_id = UUID(int=31)
    first = datetime.fromisoformat("2026-10-05T13:14:15+05:45")
    goal = app.store.load(opened["goal_hash"])
    tasks[task_id] = ("factor_research", "QUEUED", first)
    app.attribute(
        goal,
        Request(operation="EXPERIMENT_RUN", experiment_plan_hash=fixture_digest("p")),
        {"status": "ADMITTED", "task_id": str(task_id)},
        SESSION,
    )

    expected = {
        "task_id": str(task_id),
        "kind": "factor_research",
        "state": "QUEUED",
        "updated_at": first.isoformat(),
    }
    shown = app.operate(Request(operation="GOAL_SHOW", goal_id=goal.goal_id), "HUMAN")
    assert shown["record"]["tasks"] == [expected]

    refreshed = datetime.fromisoformat("2026-10-06T02:03:04-07:00")
    tasks[task_id] = ("factor_research", "SUCCEEDED", refreshed)
    expected.update(state="SUCCEEDED", updated_at=refreshed.isoformat())
    refetched = app.operate(Request(operation="GOAL_SHOW", goal_id=goal.goal_id), "HUMAN")
    assert refetched["record"]["tasks"] == [expected]

    reopened = GoalApplication(
        GoalStore(app.workspace / "artifacts", "workspace"),
        lambda: NOW,
        app.read,
        app.admitted_at,
        app.task_facts,
        workspace=app.workspace,
    )
    readback = reopened.operate(Request(operation="GOAL_SHOW", goal_id=goal.goal_id), "HUMAN")
    assert readback["record"]["tasks"] == [expected]


def test_a_complete_goal_without_task_update_time_reads_its_legacy_seal(goal_app):
    """A pre-field COMPLETE payload has no clock key, so its existing goal hash still proves."""

    app, opened, _calls, _body, tasks = goal_app
    attached = _attach(app, opened)
    task_id = UUID(int=32)
    tasks[task_id] = ("factor_research", "SUCCEEDED", None)
    goal = app.store.load(attached["goal_hash"])
    app.attribute(
        goal,
        Request(operation="EXPERIMENT_RUN", experiment_plan_hash=fixture_digest("p")),
        {"status": "ADMITTED", "task_id": str(task_id)},
        SESSION,
    )
    sealed = app.operate(
        Request(
            operation="GOAL_SUBMIT",
            goal_id=goal.goal_id,
            goal_submission=_submission(),
        ),
        "EXTERNAL_AUTOMATION",
    )
    assert sealed["status"] == "COMPLETE"
    payload = json.loads(app.store.record.revision(sealed["goal_hash"]).text)
    (legacy_task,) = payload["completion"]["tasks"]
    assert legacy_task == {
        "task_id": str(task_id),
        "kind": "factor_research",
        "state": "SUCCEEDED",
    }

    reopened = GoalApplication(
        GoalStore(app.workspace / "artifacts", "workspace"),
        lambda: NOW,
        app.read,
        app.admitted_at,
        app.task_facts,
        workspace=app.workspace,
    )
    loaded = reopened.store.load(sealed["goal_hash"])
    assert loaded.state == "COMPLETE" and loaded.completion.tasks[0].updated_at is None
    shown = reopened.operate(Request(operation="GOAL_SHOW", goal_hash=sealed["goal_hash"]), "HUMAN")
    assert shown["goal_hash"] == sealed["goal_hash"]
    assert shown["goal"]["completion"]["tasks"] == [legacy_task]
    assert shown["record"]["tasks"] == [legacy_task]


def test_goal_task_fact_uses_the_live_registry_record_update_time(live):
    """The product composition hands the Goal owner Task Control's persisted TaskRecord clock."""

    from tests.workspace_task_runner.task_control_support import task_contract

    observed_at = datetime.fromisoformat("2026-10-05T13:14:15+05:45")
    refreshed = datetime.fromisoformat("2026-10-06T02:03:04-07:00")
    envelope, task_goal, plan = task_contract(salt="goal-task-current-update-time")
    registry = live.session.task_control_registry
    task = registry.admit(
        input_envelope=envelope,
        goal=task_goal,
        plan=plan,
        observed_at=observed_at,
    ).record
    canonical = registry.task(task.task_id)
    app = live.operations.goals
    opened = app.operate(
        Request(
            operation="GOAL_OPEN",
            goal_declaration=DECLARATION,
            change_reason="Register before execution",
        ),
        "HUMAN",
    )
    goal_id = UUID(str(opened["goal_id"]))
    goal = app.store.load(opened["goal_hash"])
    app.attribute(
        goal,
        Request(operation="EXPERIMENT_RUN", experiment_plan_hash=fixture_digest("p")),
        {"status": "ADMITTED", "task_id": str(task.task_id)},
        SESSION,
    )

    expected = {
        "task_id": str(canonical.task_id),
        "kind": canonical.task_kind,
        "state": canonical.lifecycle.value,
        "updated_at": canonical.updated_at.isoformat(),
    }
    shown = live.operations.execute(Request(operation="GOAL_SHOW", goal_id=goal_id))
    assert shown["record"]["tasks"] == [expected]

    registry.request_cancel(
        task_id=task.task_id,
        expected_task_hash=canonical.record_hash,
        observed_at=refreshed,
    )
    updated = registry.task(task.task_id)
    assert updated.updated_at.isoformat() == refreshed.isoformat()
    expected.update(state=updated.lifecycle.value, updated_at=updated.updated_at.isoformat())
    refetched = live.operations.execute(Request(operation="GOAL_SHOW", goal_id=goal_id))
    assert refetched["record"]["tasks"] == [expected]

    # A second Host composes a fresh TaskControl registry from the same workspace root.
    live.stop()
    live.start()
    restarted_registry = live.session.task_control_registry
    restarted_task = restarted_registry.task(task.task_id)
    assert restarted_task == updated
    restarted = live.operations.execute(Request(operation="GOAL_SHOW", goal_id=goal_id))
    assert restarted["record"]["tasks"] == [expected]


def test_goal_task_fact_rejects_a_naive_update_time():
    from alphalattice.interface.local_application.goals import GoalTaskFact

    with pytest.raises(ValueError, match=r"goal\.task_updated_at_must_be_aware"):
        GoalTaskFact(
            task_id=UUID(int=33),
            kind="factor_research",
            state="QUEUED",
            updated_at=datetime(2026, 10, 6, 2, 3, 4),
        )


def _a_trials_close_names_what_is_unanswered_unread_then_unproved(goal_app):
    """A trial answered MET needs its closed committee report among the evidence that answer cites;
    a criterion left out is named first, with nothing read."""
    app, _opened, calls, body, _tasks = goal_app
    app.tryout = True
    declared = {**DECLARATION, "kind": "TRYOUT"}
    del declared["research"]
    opened = app.operate(Request(operation="GOAL_OPEN", goal_declaration=declared), "HUMAN")
    review = {"holdings": 8, "units": 1, "analyst_bundles": 0, "floor_passes": 1}
    body.update(goal_id=opened["goal_id"], stage="CLOSED", tryout_review=review)
    _attach(app, opened)
    names = ("folds", "evidence-scope", "analyst-bundle", "committee-pass")
    met = [{"criterion_id": name, "answer": "MET", "evidence": ["alpha"]} for name in names]

    def missing(criteria):
        calls.clear()
        submission = _submission(criteria=criteria)
        goal_id = UUID(opened["goal_id"])
        answer = app.operate(
            Request(operation="GOAL_SUBMIT", goal_id=goal_id, goal_submission=submission), "HUMAN"
        )
        return [(item["code"], item["criterion_id"]) for item in answer["missing"]]

    assert missing(met[:-1]) == [("goal.criterion_unanswered", "committee-pass")]
    assert calls == []
    assert missing(met) == [("tryout.committee_report_required", "analyst-bundle")]
    assert calls != []


@pytest.mark.proves("product_host.a_close_names_what_it_lacks_before_reading_evidence")
@pytest.mark.parametrize("resolution", ["corrected_outcome", "unmet_criterion", "trial"])
def test_an_unmet_objective_completes_but_an_answer_that_contradicts_it_does_not(
    goal_app, resolution: str
):
    """requirement (OP13): complete is the record's, not the objective's; NOT_ACHIEVED seals,
    and ACHIEVED beside a criterion NOT_MET, or NOT_ASSESSED without a reason, is missing."""

    from alphalattice.interface.local_application.cli_contract import answer_json, envelope
    from alphalattice.interface.local_application.client import compact_display

    if resolution == "trial":
        return _a_trials_close_names_what_is_unanswered_unread_then_unproved(goal_app)
    app, opened, calls, _body, tasks = goal_app
    _attach(app, opened)

    def submit(**fields):
        return app.operate(
            Request(
                operation="GOAL_SUBMIT", goal_id=UUID(int=1), goal_submission=_submission(**fields)
            ),
            "EXTERNAL_AUTOMATION",
        )

    contradicted = submit(
        criteria=[{"criterion_id": "folds", "answer": "NOT_MET", "evidence": ["alpha"]}]
    )
    assert [m["code"] for m in contradicted["missing"]] == ["goal.outcome_contradicts_criteria"]
    # regression (the fresh-folder run): PARTLY_ACHIEVED beside its only criterion MET was sealed;
    # the outcome is the criteria's, so the answer offers the same submission with it corrected.
    evidence = ["positions", "review"]
    partly = _submission(
        outcome="PARTLY_ACHIEVED",
        criteria=[{"criterion_id": "folds", "answer": "MET", "evidence": evidence}],
        deliverables=[{"deliverable_id": "evidence", "references": evidence}],
        references=[
            _reference(
                "positions",
                "Dated positions",
                "PORTFOLIO",
                operation="RESEARCH_UPDATE_READBACK",
                task_id=str(UUID(int=2)),
            ),
            _reference(
                "review",
                "Dated review",
                "EVIDENCE_CRO",
                operation="EVIDENCE_CRO_EXPORT",
                result_hash=fixture_digest("book"),
                review_publication_hash=fixture_digest("review"),
            ),
        ],
    )
    calls.clear()
    understated = submit(**partly)
    assert understated["status"] == "INCOMPLETE", understated
    (missing,) = understated["missing"]
    assert (missing["code"], missing["outcome"]) == (
        "goal.outcome_contradicts_criteria",
        "ACHIEVED",
    )
    assert calls == []
    shown = compact_display(understated, budget=1400)["data"]
    assert shown.get("missing") == understated["missing"], shown
    answer = envelope(operation="GOAL_SUBMIT", outcome="OK", body=understated, elapsed_seconds=0)
    answer["next_commands"] = {"complete": "alphalattice " + "x" * 5000}
    headline = answer_json(answer)[:5000]
    assert "ACHIEVED" in headline and "NOT_MET" in headline, headline[:300]
    assert missing["detail"] == answer["detail"]
    corrected = understated["next_requests"]["resubmit"]["goal_submission"]
    assert corrected == {**partly, "outcome": "ACHIEVED"}
    unreasoned = submit(
        outcome="PARTLY_ACHIEVED",
        criteria=[{"criterion_id": "folds", "answer": "NOT_ASSESSED"}],
    )
    assert [m["code"] for m in unreasoned["missing"]] == ["goal.criterion_reason_required"]
    if resolution == "corrected_outcome":
        calls.clear()
        unresolved = submit(**{**corrected, "references": partly["references"][:1]})
        assert unresolved["status"] == "INCOMPLETE"
        assert {"code": "goal.reference_absent", "reference_id": "review"} in unresolved["missing"]
        # Its repair is offered from the update's names, with the update itself unread, whoever
        # made the day: the schedule, whose update a review of this goal read, or a session of it.
        update, reviewed = UUID(int=77), UUID(int=78)
        review = {"update_publication_hash": "blake3:" + "7" * 64}
        standing = {"status": "REVIEWED", "review_publication_hash": "blake3:" + "8" * 64}
        named = {"review_selector": review, "review_standing": standing}
        app.update_names = {update: named}.__getitem__
        app.update_reviewed = {reviewed: update}.get
        exported = {"operation": "EVIDENCE_CRO_EXPORT", **review}
        proofs = [
            {"operation": "RESEARCH_UPDATE_READBACK", "task_id": str(update)},
            exported | {"review_publication_hash": standing["review_publication_hash"]},
        ]
        tasks[reviewed] = ("chief_risk_officer.portfolio_review", "SUCCEEDED", None)
        tasks[update] = ("portfolio_public_watermark_advancement", "SUCCEEDED", None)
        for own in (reviewed, update):  # the second beside the first: offered once all the same
            app.attribute(
                app.store.head(UUID(int=1)),
                Request(operation="EXPERIMENT_RUN", experiment_plan_hash=fixture_digest("p")),
                {"status": "ADMITTED", "task_id": str(own)},
                SESSION,
            )
            answer = submit(**{**corrected, "references": partly["references"][:1]})
            offers = [v for k, v in answer["next_requests"].items() if k.startswith("attach:")]
            assert [offer["goal_reference"]["request"] for offer in offers] == proofs
        assert calls == []
    else:
        corrected = _submission(
            outcome="NOT_ACHIEVED",
            summary="Costs erase the signal.",
            criteria=[{"criterion_id": "folds", "answer": "NOT_MET", "evidence": ["alpha"]}],
        )
    sealed = submit(**corrected)
    assert (sealed["status"], sealed["outcome"]) == ("COMPLETE", corrected["outcome"])


def _cli(live: Any, *arguments: str) -> tuple[int, dict[str, Any]]:
    result = spawn.run(
        [
            sys.executable,
            str(SCRIPT),
            "--workspace",
            str(live.workspace),
            "--view",
            "full",
            *arguments,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        env=cli_environment(),
    )
    return result.returncode, json.loads(result.stdout)


def test_a_session_takes_a_goal_and_its_requests_are_recorded_under_it(
    live, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement (OP13): a goal opened in an agent session binds it, so each request
    the session sends is the goal's record with no agent effort; a closed goal takes none."""

    declaration = tmp_path / "goal.json"
    declaration.write_text(
        json.dumps({**DECLARATION, "kind": "DATA", "research": None}), encoding="utf-8"
    )
    spec = tmp_path / "spec.yaml"
    spec.write_text("{}", encoding="utf-8")
    code, refused = _cli(live, "goal", "take", str(uuid4()))
    assert code == 2 and refused["data"]["failure_code"] == "goal.not_found"
    continuing = tmp_path / "continuing.json"
    research = {**DECLARATION["research"], "purpose": "CONTINUATION"}  # type: ignore[dict-item]
    continuing.write_text(json.dumps({**DECLARATION, "research": research}), encoding="utf-8")
    code, refused = _cli(live, "goal", "open", "--file", str(continuing))
    assert refused["data"]["failure_code"] == "goal.continuation_requires_parent_goal"
    # the refusal names the field and the way on.
    assert refused["data"]["fields"] == [["research", "purpose"], ["parent_goal_id"]]
    assert refused["data"]["next_requests"]["goals"]["operation"] == "GOAL_LIST"
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SESSION.session)
    monkeypatch.setenv("ALPHALATTICE_SHELL", "posix")
    before = live.operations.goals.store.goal_ids()
    with monkeypatch.context() as unavailable:
        from unittest.mock import Mock

        unavailable.setattr(
            project_layout,
            "bundle_tool_command",
            Mock(side_effect=ValueError("local_client.bundle_launcher_unavailable")),
        )
        code, refused = _cli(live, "goal", "open", "--file", str(declaration))
        assert (
            code == 2
            and refused["data"]["failure_code"] == "local_client.bundle_launcher_unavailable"
        )
        assert live.operations.goals.store.goal_ids() == before
    code, opened = _cli(live, "goal", "open", "--file", str(declaration))
    assert code == 0, opened
    goal_id = opened["data"]["goal_id"]
    assert opened["data"]["bound_session"] == {
        "vendor": "claude-code",
        "session_id": SESSION.session,
    }
    assert opened["data"]["goal_prompt"].startswith("/goal ")
    assert len(opened["data"]["goal_prompt"]) <= 4000
    # The handoff's first command runs as written: it names the workspace every command needs,
    # quoted as the CLI quotes its commands.

    take = opened["data"]["goal_prompt"].split("First run `", 1)[1].split("`", 1)[0]
    assert shlex.split(take) == [
        Path(project_layout.bundle_tool_command()[0]).as_posix(),
        "--workspace",
        str(live.workspace),
        "goal",
        "take",
        goal_id,
    ]
    code, _planned = _cli(live, "strategy-book", "preview", "--file", str(spec))
    assert code == 0
    code, shown = _cli(live, "goal", "show", goal_id)
    assert code == 0 and shown["data"]["record"]["request_count"] == 1
    assert shown["data"]["record"]["sessions"] == [
        {"vendor": "claude-code", "session_id": SESSION.session}
    ]
    code, abandoned = _cli(live, "goal", "abandon", goal_id, "--reason", "Superseded")
    assert code == 0 and abandoned["data"]["state"] == "ABANDONED"
    code, _planned = _cli(live, "strategy-book", "preview", "--file", str(spec))
    assert code == 0  # a closed goal binds no more work: the request runs unattributed
    code, shown = _cli(live, "goal", "show", goal_id)
    assert shown["data"]["record"]["request_count"] == 1
    code, named = _cli(live, "--goal", goal_id, "strategy-book", "preview", "--file", str(spec))
    assert code == 2 and named["data"]["failure_code"] == "goal.closed_open_a_follow_up"
    from alphalattice.interface.local_application.cli import request_of
    from alphalattice.interface.local_application.client import LocalResearchClient

    offers = named["data"]["next_requests"]
    assert offers["show"] == {"operation": "GOAL_SHOW", "goal_id": goal_id}
    retry = offers["retry"]
    assert retry == request_of(["strategy-book", "preview", "--file", str(spec)])
    assert "--goal" not in shlex.split(named["next_commands"]["retry"])
    assert "--data-root" not in shlex.split(named["next_commands"]["retry"])
    continued = LocalResearchClient(live.workspace).request(retry)
    assert (continued["spec_hash"], continued["admission_hash"]) == (
        _planned["data"]["spec_hash"],
        _planned["data"]["admission_hash"],
    )
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    code, refused = _cli(live, "goal", "take", goal_id)
    assert code == 2 and refused["data"]["failure_code"] == "goal.closed_open_a_follow_up"


def test_only_a_sealing_answer_offers_experience_with_sendable_owner_reads(live):
    """A served sealing answer offers experience recording once with exact owner reads."""
    from alphalattice.interface.local_application.cli_contract import choices, command
    from alphalattice.interface.local_application.client import LocalResearchClient, compact_display
    from alphalattice.interface.local_application.message_catalog import catalog_words
    from tests.portfolio_strategy_lab.node_runner import read_in_chinese
    from tests.workspace_task_runner.task_control_support import task_contract

    client = LocalResearchClient(live.workspace)
    opened = client.request(
        {
            "operation": "GOAL_OPEN",
            "goal_declaration": {
                "title": "Date records",
                "objective": "Keep the date's records",
                "kind": "DATA",
                "criteria": [{"criterion_id": "done", "text": "Record the outcome"}],
            },
            "change_reason": "Register the question",
        }
    )
    gid = opened["goal_id"]
    registry = live.session.task_control_registry
    envelope, task_goal, plan = task_contract(salt="experience-record")
    task = registry.admit(
        input_envelope=envelope, goal=task_goal, plan=plan, observed_at=NOW
    ).record
    registry.request_cancel(
        task_id=task.task_id, expected_task_hash=task.record_hash, observed_at=NOW
    )
    goal = live.operations.goals.store.head(UUID(gid))
    live.operations.goals.attribute(
        goal,
        Request(operation="EXPERIMENT_RUN", experiment_plan_hash=fixture_digest("p")),
        {"task_id": str(task.task_id)},
        SESSION,
    )
    submission = {
        "outcome": "NOT_ACHIEVED",
        "summary": "The record is kept",
        "criteria": [{"criterion_id": "done", "answer": "MET"}],
    }
    request = {"operation": "GOAL_SUBMIT", "goal_id": gid, "goal_submission": submission}
    incomplete = client.request(request)
    assert incomplete["status"] == "INCOMPLETE" and "next_action" not in incomplete, incomplete
    request["goal_submission"] = {
        **submission,
        "criteria": [{"criterion_id": "done", "answer": "NOT_ASSESSED", "note": "No result"}],
    }
    sealed = client.request(request)
    assert sealed["status"] == "COMPLETE", sealed
    assert "next_action" not in sealed
    template = catalog_words()["goal.experience.optional_recording"]["en"]
    form = {"hypothesis": "", "method": "", "conclusion": "", "lessons": []}
    offer = template.format(subject=gid, note=json.dumps(form))
    assert sealed["detail"] == offer
    assert gid in sealed["detail"] and "alphalattice_maintainer" in sealed["detail"]
    assert json.dumps(form) in sealed["detail"] and "next_templates" in sealed["detail"]
    words = read_in_chinese([sealed["detail"]], missing="UI Node unavailable", required=True)
    assert words["missing"] == [] and words["read"] != [sealed["detail"]]
    reads = sealed["next_requests"]
    compact = compact_display(sealed)["data"]
    assert "next_action" not in compact
    assert compact["detail"] == sealed["detail"]
    assert compact["next_requests"] == reads
    assert reads["show"] == {"operation": "GOAL_SHOW", "goal_id": gid}
    experience = reads["experience"]
    assert experience["operation"] == "EXPERIENCE_RECORD"
    assert experience["review_subject"] == f"goal:{gid}"
    assert set(choices(experience)) == {"review_note", "review_verdict"}
    offered = command(experience)
    assert all(
        word in offered
        for word in ("experience record", f"goal:{gid}", "--reviews", "--verdict", "--file")
    )
    note = {
        "hypothesis": "The date has a record.",
        "method": "Read the completed Goal.",
        "conclusion": "The record was kept.",
        "lessons": ["Read the Goal's Task facts."],
    }
    for key in note:
        incomplete_note = client.request(
            {
                **experience,
                "review_verdict": "inconclusive",
                "review_note": {name: value for name, value in note.items() if name != key},
            }
        )
        assert incomplete_note["failure_code"] == "experience.note_incomplete"
        assert f"review_note.{key}" in incomplete_note["detail"]
        assert incomplete_note["fields"] == [["review_note", key]]
    recorded = client.request({**experience, "review_verdict": "inconclusive", "review_note": note})
    assert recorded["status"] == "RECORDED", recorded
    task_reads = [r for r in reads.values() if r["operation"] == "STATUS"]
    assert task_reads == [{"operation": "STATUS", "task_id": str(task.task_id)}]
    assert client.request(task_reads[0]).get("failure_code") is None
    shown = client.request(reads["show"])
    assert shown["goal"]["state"] == "COMPLETE" and "next_action" not in shown
    repeated = client.request(request)
    assert repeated["status"] == "REFUSED"
    assert repeated.get("detail") != offer


def test_the_case_page_routes_answer_from_goals_and_never_admit_a_task(live):
    """The research case page continues to work over goals."""

    from tests.portfolio_strategy_lab.host_requests import _json, _request

    tasks = tuple(live.operations.workspace_session.task_control_registry.tasks())
    document = {
        "title": "A study",
        "question": "Does the signal survive costs?",
        "purpose": "NEW_RESEARCH",
        "scope": "One admitted historical input; full declared support",
        "comparison_design": "Same target and costs; no retuning",
        "criteria": ["Inspect all folds, including negative results"],
        "required_stages": ["ALPHA", "RISK"],
        "budget": {"maximum_tasks": 2, "maximum_numerical_calls": 10, "maximum_model_calls": 2},
    }
    body = {"case_document": document, "change_reason": "Question"}  # a new case's id is the Host's
    denied, _, _ = _request(
        live, "/api/research/case/save", method="POST", payload=body, token=None
    )
    assert denied == 403
    saved = _json(live, "/api/research/case/save", method="POST", payload=body)
    assert saved["status"] == "CASE_SAVED" and UUID(saved["case_id"]).version == 7
    read = _json(live, "/api/research/case?case_hash=" + saved["case_hash"])
    assert read["status"] == "CASE_READBACK"
    assert read["case"]["document"] == {**document, "constraints": []}
    assert read["case"]["submitted_by"] == "HUMAN" and read["case_hash"] == saved["case_hash"]
    narrative = _json(live, "/api/research/case/narrative?case_hash=" + saved["case_hash"])
    assert narrative["status"] == "CASE_NARRATIVE" and narrative["case"] == read["case"]
    listed = _json(live, "/api/research/cases")["cases"]
    assert [(row["case_hash"], row["question"], row["purpose"]) for row in listed] == [
        (saved["case_hash"], document["question"], "NEW_RESEARCH")
    ]
    goal = live.operations.execute(Request(operation="GOAL_SHOW", goal_hash=saved["case_hash"]))
    assert goal["goal"]["declaration"]["kind"] == "RESEARCH"
    assert tuple(live.operations.workspace_session.task_control_registry.tasks()) == tasks
    assert goal["goal_id"] == goal["goal"]["goal_id"]


def test_an_open_goal_offers_its_completion_to_fill(goal_app, tmp_path):
    """An open goal offers its completion to fill."""

    import yaml

    from alphalattice.interface.local_application import cli, client
    from alphalattice.interface.local_application.goals import GoalSubmission

    app, opened, *_ = goal_app
    attached = _attach(app, opened)
    show = Request(operation="GOAL_SHOW", goal_id=UUID(int=1))
    shown = app.operate(show, "HUMAN")
    text = shown["yaml"]
    assert "#   alpha: Alpha result (ALPHA)" in text
    assert "# Inspect all folds, including negative ones" in text
    template = yaml.safe_load(text)
    assert (template["operation"], template["goal_id"]) == ("GOAL_SUBMIT", str(UUID(int=1)))
    assert template["goal_hash"] == attached["goal_hash"]
    filled = template["goal_submission"]
    assert [row["criterion_id"] for row in filled["criteria"]] == ["folds"]
    assert [row["deliverable_id"] for row in filled["deliverables"]] == ["evidence"]
    with pytest.raises(ValueError, match="outcome"):
        GoalSubmission.model_validate(filled)

    offered = shown["next_requests"]
    form = offered["complete"]["goal_submission"]
    for advice in (
        "goal_submission.outcome with ACHIEVED, PARTLY_ACHIEVED or NOT_ACHIEVED",
        "Write a nonempty summary",
        "each criterion's answer to MET, NOT_MET or NOT_ASSESSED",
    ):
        assert advice in shown["detail"]
    assert form["outcome"] is None and form["summary"] is None
    assert all(criterion["answer"] is None for criterion in form["criteria"])
    assert offered["submit"]["goal_submission"] is None
    assert offered["revise"]["goal_declaration"] is None
    assert offered["revise"]["change_reason"] is None
    offered["complete"] = {**offered["submit"], "goal_submission": _submission()}
    assert {"submit", "complete"} <= client.offered_requests(shown).keys()
    allowed = frozenset({"goal_id", "goal_hash", "goal_submission"})
    saved = tmp_path / "goal.json"
    saved.write_text(json.dumps(shown), encoding="utf-8")
    sent = client.continuation("GOAL_SUBMIT", saved, {"goal_submission": _submission()}, allowed)
    assert sent == {
        "operation": "GOAL_SUBMIT",
        "goal_id": str(UUID(int=1)),
        "goal_hash": attached["goal_hash"],
        "goal_submission": _submission(),
    }

    only = {"next_requests": {"complete": offered["complete"]}}
    assert client.continued("GOAL_SUBMIT", only, {}, allowed) == offered["complete"]
    twice = {"next_requests": {**offered, "another": offered["submit"]}}
    with pytest.raises(
        client.LocalResearchClientError, match=r"local_client\.next_request_required"
    ):
        client.continued("GOAL_SUBMIT", twice, {}, allowed)

    def written(document: dict[str, Any]) -> Request:
        judged = document["goal_submission"]
        judged.update(outcome="PARTLY_ACHIEVED", summary="The signal survives costs.")
        judged["criteria"][0].update(answer="MET", evidence=["alpha"])
        judged["deliverables"][0]["references"] = ["alpha"]
        return PortfolioResearchRequestDocument.model_validate(document).to_operation_request()

    # A later revision refuses the earlier one's completion.
    _attach(app, {"goal_hash": attached["goal_hash"]}, reference_id="beta")
    with pytest.raises(ValueError, match="revision_conflict"):
        app.operate(written(template), "EXTERNAL_AUTOMATION")
    # A session holding another goal, with criteria of the same ids, completes this one.
    another = app.operate(
        Request(
            operation="GOAL_OPEN",
            goal_declaration=DECLARATION,
            change_reason="Another goal, held by the session",
        ),
        "EXTERNAL_AUTOMATION",
        SESSION,
    )
    current = app.operate(show, "HUMAN")["next_requests"]["complete"]
    sealed = app.operate(written(current), "EXTERNAL_AUTOMATION", SESSION)
    assert sealed["goal_id"] == str(UUID(int=1)), sealed
    assert app.store.head(UUID(str(another["goal_id"]))).state == "OPEN"
    # regression (a fresh-folder first use): the saved completion, sent by the offered
    # `goal submit`, reads as the request it is; a line naming another revision is refused.
    (saved := tmp_path / "completion.yaml").write_text(yaml.safe_dump(current), "utf-8")
    line = ["goal", "submit", current["goal_id"], "--revision", current["goal_hash"]]
    assert cli.request_of([*line, "--file", str(saved)]) == current
    with pytest.raises(client.LocalResearchClientError, match="field_given_twice:goal_hash"):
        cli.request_of([*line[:-1], fixture_digest("f"), "--file", str(saved)])


def test_a_closed_goal_refuses_with_its_standing_and_the_follow_up_start() -> None:
    """A closed goal refuses with its standing and the follow up start."""

    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        goal_refusal,
    )

    request = Request(operation="GOAL_SUBMIT", goal_id=UUID(int=1), goal_submission={})
    refused = goal_refusal(ValueError("goal.closed_open_a_follow_up"), request)
    assert (refused["status"], refused["failure_code"]) == (
        "REFUSED",
        "goal.closed_open_a_follow_up",
    )
    assert "parent_goal_id" in str(refused["detail"])
    assert refused["next_requests"] == {
        "show": {"operation": "GOAL_SHOW", "goal_id": str(UUID(int=1))},
        "schema": {"operation": "GOAL_SCHEMA"},
    }
    held = goal_refusal(
        ValueError("goal.closed_open_a_follow_up"),
        Request(operation="GOAL_SUBMIT", goal_submission={}),
    )
    assert held["next_requests"]["show"] == {"operation": "GOAL_SHOW"}  # the session's own


def test_a_goals_head_keeps_a_missing_or_corrupt_revisions_refusal(goal_app):
    """CONTRACT: a lost revision offers recovery, and a damaged head is refused by name."""
    from alphalattice.control.workspace_runtime.content_store import (
        ContentAddressedStoreError,
        full_content_proof,
    )
    from alphalattice.interface.local_application.cli_contract import refusal_words

    app, opened, calls, _body, _tasks = goal_app
    identity = opened["goal_hash"]
    request = Request(operation="GOAL_SHOW", goal_id=UUID(int=1))
    # A sealed revision is proved under full proof (an export, the scrub; EV2).
    with full_content_proof(), pytest.raises(ContentAddressedStoreError) as missing:
        app.operate(
            Request(operation="GOAL_SHOW", goal_hash=(gone := fixture_digest("e"))), "HUMAN"
        )
    assert str(missing.value) == f"content_store.artifact_missing:{gone}"
    assert "restore a backup" in refusal_words(str(missing.value))["detail"]
    original = damaged(UUID(int=1), "{}")
    with (
        full_content_proof(),
        pytest.raises(ContentAddressedStoreError, match=rf"^goal\.text_damaged:{UUID(int=1)}$"),
    ):
        app.operate(request, "HUMAN")
    damaged(UUID(int=1), original)
    assert not calls
    assert app.operate(request, "HUMAN")["goal_hash"] == identity
    calls.clear()  # a whole open research is read with what it tried


def test_home_question_uses_the_dated_binding_and_excludes_session_work(goal_app):
    """A dated delivery owns Home's question; absent a delivery the newest authored Goal wins."""
    app, first, _calls, _body, _tasks = goal_app
    app.clock = lambda: NOW + timedelta(minutes=1)
    authored = app.operate(
        Request(
            operation="GOAL_OPEN",
            goal_declaration={**DECLARATION, "objective": "Another question?"},
        ),
        "HUMAN",
    )
    app.clock = lambda: NOW + timedelta(minutes=2)
    automatic = app.operate(
        Request(
            operation="GOAL_OPEN",
            goal_declaration=session_work_declaration("COMMITTEE_SUBMIT", "codex"),
        ),
        "EXTERNAL_AUTOMATION",
    )
    auto_goal = app.store.load(automatic["goal_hash"])
    # Retained pre-origin-marker attribution, through its existing storage owner.
    app.store.attribute(
        auto_goal.goal_id,
        {
            "operation": "COMMITTEE_SUBMIT",
            "agent_vendor": "codex",
            "agent_session": SESSION.session,
        },
    )
    latest = app.operate(Request(operation="GOAL_LIST", history_limit=1), "HUMAN")
    assert latest["goals"][0]["goal_id"] == automatic["goal_id"]
    assert latest["current_goal"]["goal_id"] == authored["goal_id"]
    assert latest["current_goal"]["question"] == "Another question?"
    # A page says an automatic goal in its operation's words; its record keeps the declaration.
    listed = app.operate(Request(operation="GOAL_LIST", history_limit=10), "HUMAN")["goals"]
    work = {row["goal_id"]: row["session_work"] for row in listed}
    assert (work[automatic["goal_id"]], work[authored["goal_id"]]) == ("COMMITTEE_SUBMIT", None)
    read = app.operate(Request(operation="GOAL_NARRATIVE", goal_id=auto_goal.goal_id), "HUMAN")
    assert read["goal"]["session_work"] == "COMMITTEE_SUBMIT"
    assert read["goal"]["declaration"]["title"] == "Session work: committee submit"
    assert (
        app.operate(Request(operation="GOAL_NARRATIVE", goal_id=auto_goal.goal_id), "HUMAN")[
            "record"
        ]["question"]
        is None
    )
    app.store.attribute(auto_goal.goal_id, {"goal_origin": "SESSION_WORK"})
    task = str(UUID(int=20))
    app.store.place_committee(task, UUID(first["goal_id"]))
    app.store.attribute(
        UUID(first["goal_id"]),
        {"committee_open": {"update_task_id": task, "schedule": {"entry_session": "2026-09-16"}}},
    )
    delivered = app.operate(Request(operation="GOAL_LIST", history_limit=1), "HUMAN")
    assert delivered["current_goal"]["goal_id"] == first["goal_id"]
    assert delivered["current_goal"]["question"] == DECLARATION["objective"]
    assert delivered["current_goal"]["target_date"] is None
    exact = app.operate(Request(operation="GOAL_LIST", task_id=UUID(task)), "HUMAN")
    assert exact["current_goal"]["goal_id"] == first["goal_id"]
    another_task = UUID(int=21)
    entry = {"operation": "RESEARCH_UPDATE_RUN", "task_id": str(another_task)}
    app.store.attribute(UUID(first["goal_id"]), entry)
    assert (
        app.operate(Request(operation="GOAL_LIST", task_id=another_task), "HUMAN")["current_goal"][
            "goal_id"
        ]
        == first["goal_id"]
    )
    app.store.attribute(UUID(authored["goal_id"]), entry)
    assert (
        app.operate(Request(operation="GOAL_LIST", task_id=another_task), "HUMAN")["current_goal"]
        is None
    )
    assert (
        app.operate(
            Request(operation="GOAL_NARRATIVE", goal_id=UUID(authored["goal_id"])), "HUMAN"
        )["record"]["question"]
        == "Another question?"
    )


def test_goal_list_keeps_readable_rows_and_scopes_only_provable_head_refusals(goal_app):
    """A corrupt head cannot hide other goals or disclose an unproved session association."""
    app, _opened, _calls, _body, _tasks = goal_app
    other_session = RequestProvenance(
        vendor="claude-code", session="00000000-0000-4000-8000-000000000004"
    )

    def open_goal(goal_id: UUID, provenance: RequestProvenance) -> dict[str, Any]:
        """Open a goal the Host mints as `goal_id` (the fixture mints in order)."""
        declared = {**DECLARATION, "title": f"A study {goal_id.int}", "target_date": "2026-08-12"}
        result = app.operate(
            Request(
                operation="GOAL_OPEN",
                goal_declaration=declared,
                change_reason="Register before execution",
            ),
            "HUMAN",
            provenance,
        )
        app.attribute(
            app.store.load(result["goal_hash"]),
            Request(operation="GOAL_SHOW", goal_id=goal_id),
            {"status": "AVAILABLE"},
            provenance,
        )
        assert result["goal_id"] == str(goal_id)
        return result

    damaged_id, unreadable_attribution_id, other_id = UUID(int=2), UUID(int=3), UUID(int=4)
    open_goal(damaged_id, SESSION)
    unreadable_attribution = open_goal(unreadable_attribution_id, SESSION)
    other = open_goal(other_id, other_session)

    clean = app.operate(Request(operation="GOAL_LIST"), "HUMAN")
    assert "refused" not in clean
    assert clean["current_goal"]["question"] == DECLARATION["objective"]
    assert {row["target_date"] for row in clean["goals"]} == {None, "2026-08-12"}
    assert {row["goal_id"] for row in clean["goals"]} == {
        str(UUID(int=1)),
        str(damaged_id),
        str(unreadable_attribution_id),
        str(other_id),
    }

    damaged(damaged_id, "[]")  # valid JSON, no revision
    damaged(unreadable_attribution_id, "[]", entry=0)  # valid JSON, wrong attribution entry shape

    all_goals = app.operate(Request(operation="GOAL_LIST"), "HUMAN")
    assert {row["goal_id"] for row in all_goals["goals"]} == {
        str(UUID(int=1)),
        str(other_id),
    }
    refusals = {item["goal_id"]: item for item in all_goals["refused"]}
    assert set(refusals) == {str(damaged_id), str(unreadable_attribution_id)}
    assert refusals[str(damaged_id)]["item"] == "HEAD"
    assert refusals[str(unreadable_attribution_id)]["item"] == "SESSION_ATTRIBUTION"
    assert refusals[str(unreadable_attribution_id)]["failure_code"] == ("goal.attribution_invalid")
    assert "session association is inferred" in refusals[str(unreadable_attribution_id)]["detail"]

    refused_page = app.operate(
        Request(
            operation="GOAL_LIST",
            history_limit=1,
            history_cursor=other["goal_hash"],
        ),
        "HUMAN",
    )
    assert refused_page["goals"] == []
    assert refused_page["next_cursor"] == unreadable_attribution["goal_hash"]
    following_page = app.operate(
        Request(
            operation="GOAL_LIST",
            history_limit=1,
            history_cursor=refused_page["next_cursor"],
        ),
        "HUMAN",
    )
    assert [row["goal_id"] for row in following_page["goals"]] == [str(UUID(int=1))]
    assert following_page["next_cursor"] is None

    initial = Request(operation="GOAL_LIST", page_size=1)
    first_token_page = app.operate(initial, "HUMAN")
    token = first_token_page["next_page_token"]
    continuation = Request(operation="GOAL_LIST", page_token=token)
    second_token_page = app.operate(continuation, "HUMAN")
    assert app.operate(initial, "HUMAN") == first_token_page
    assert app.operate(continuation, "HUMAN") == second_token_page
    assert len(first_token_page["goals"]) == 1
    assert first_token_page["goals"] + second_token_page["goals"] == all_goals["goals"]
    assert "next_page_token" not in second_token_page
    for page in (first_token_page, second_token_page):
        assert {item["goal_id"]: item for item in page["refused"]} == refusals
        assert page["current_goal"] == all_goals["current_goal"]
        assert page["next_cursor"] is None
    assert all(
        "next_page_token" not in legacy for legacy in (all_goals, refused_page, following_page)
    )

    representation, binding, revision, anchor = token.split(".")
    unknown_anchor = fixture_digest("f").replace(":", "_")
    for supplied, reason in (
        ("broken", "goal.page_token_invalid"),
        (f"other-list-v1.{binding}.{revision}.{anchor}", "goal.page_token_scope_mismatch"),
        (f"{representation}.{binding}.{revision}.{unknown_anchor}", "goal.page_token_invalid"),
    ):
        with pytest.raises(ValueError, match=re.escape(reason)):
            app.operate(Request(operation="GOAL_LIST", page_token=supplied), "HUMAN")
    task = UUID(int=31)
    for scope in ({"agent_session": other_session.session}, {"task_id": task}):
        with pytest.raises(ValueError, match=r"^goal\.page_token_scope_mismatch$"):
            app.operate(Request(operation="GOAL_LIST", page_token=token, **scope), "HUMAN")
    foreign = GoalStore(app.workspace / "workspace-copy" / "artifacts", app.store.workspace_id)
    copied_page = foreign.listing(limit=25, cursor=None, page_size=1)
    assert {k: v for k, v in copied_page.items() if k != "next_page_token"} == {
        k: v for k, v in first_token_page.items() if k != "next_page_token"
    }
    with pytest.raises(ValueError, match=r"^goal\.page_token_scope_mismatch$"):
        foreign.listing(limit=25, cursor=None, page_token=token)

    mine = app.operate(Request(operation="GOAL_LIST", agent_session=SESSION.session), "HUMAN")
    assert mine["goals"] == []
    assert len(mine["refused"]) == 1
    refusal = mine["refused"][0]
    assert (refusal["status"], refusal["goal_id"], refusal["item"], refusal["failure_code"]) == (
        "REFUSED",
        str(damaged_id),
        "HEAD",
        f"goal.text_damaged:{damaged_id}",
    )
    assert "No prior revision is inferred" in refusal["detail"]
    assert refusal["next_requests"]["backups"]["operation"] == "WORKSPACE_BACKUPS"
    assert refusal["next_requests"]["schema"]["operation"] == "GOAL_SCHEMA"

    theirs = app.operate(
        Request(operation="GOAL_LIST", agent_session=other_session.session), "HUMAN"
    )
    assert [row["goal_id"] for row in theirs["goals"]] == [str(other_id)]
    assert "refused" not in theirs
    assert theirs["goals"][0]["goal_hash"] == other["goal_hash"]

    app.attribute(
        app.store.load(other["goal_hash"]),
        Request(operation="GOAL_SHOW", goal_id=other_id),
        {"status": "AVAILABLE"},
        SESSION,
    )
    with pytest.raises(ValueError, match=r"^goal\.page_token_stale$"):
        app.operate(continuation, "HUMAN")
    updated = app.operate(initial, "HUMAN")
    open_goal(UUID(int=5), other_session)
    with pytest.raises(ValueError, match=r"^goal\.page_token_stale$"):
        app.operate(Request(operation="GOAL_LIST", page_token=updated["next_page_token"]), "HUMAN")


def test_dated_goal_lookup_shares_records_and_bounds_rule_disclosure(goal_app):
    """A date reads its own recorded rule cases, with legacy first-use scope retained."""
    app, opened, _calls, _body, _tasks = goal_app
    goal = UUID(opened["goal_id"])
    task = str(UUID(int=31))
    app.store.attribute(goal, {"operation": "RESEARCH_UPDATE_RUN", "task_id": task})
    for target, token, delegation in (
        (task, fixture_digest("a"), "workspace-rule-goal:" + str(goal)),
        (str(UUID(int=32)), fixture_digest("b"), "workspace-rule-goal:" + str(goal)),
        (str(UUID(int=33)), fixture_digest("c"), "first-use-goal:" + str(goal)),
    ):
        app.store.attribute(
            goal,
            {
                "operation": "DATA_ISSUE_CONFIRM",
                "decided_by": "RULE",
                "task_id": target,
                "case_token": token,
                "delegation": delegation,
            },
        )
    # An audit the rule approved carries no case: case readers skip it, audit readers take it.
    audit = {"operation": "FULL_HISTORY_AUDIT", "decided_by": "RULE", "status": "DECIDED_BY_RULE"}
    app.store.attribute(
        goal, {**audit, "task_id": task, "listing_ids": ["L1"], "rule_hash": "r", "audit_id": "x"}
    )
    records = {}
    answer = app.store.listing(limit=1, cursor=None, task_id=task, records=records)
    assert answer["current_goal"]["goal_id"] == str(goal)
    assert app.store.rule_cases(task, records[str(goal)]) == frozenset(
        (fixture_digest("a"), fixture_digest("c"))
    )
    assert app.store.rule_audits(task, records[str(goal)]) == (("L1", "r"),)
    absent = app.store.listing(limit=1, cursor=None, task_id=UUID(int=34), records={})
    assert absent["current_goal"] is None


@pytest.mark.parametrize(
    ("repair", "sent"),
    [(False, "session"), (True, "session"), (False, "goal"), (False, "unreadable")],
)
def test_one_bound_offer_selects_the_inline_refs_and_reuses_recovery_reads(goal_app, repair, sent):
    """A ready offer seals its references, and the completion carries every delivery it names."""
    from alphalattice.control.product_host.composition.committee import delivery_completed

    app, _, calls, body, tasks = goal_app
    declaration = {
        **DECLARATION,
        "kind": "FIRST_USE",
        "research": None,
        "deliverables": [],
    }
    opened = app.operate(Request(operation="GOAL_OPEN", goal_declaration=declaration), "HUMAN")
    goal_id = UUID(opened["goal_id"])
    caller = "EXTERNAL_AUTOMATION"
    task = UUID(int=17)
    tasks[task] = ("portfolio_public_watermark_advancement", "SUCCEEDED", None)
    body.update(
        task_id=str(task),
        review_selector={
            "update_task_id": str(task),
            "update_publication_hash": fixture_digest("e"),
            "position_basis": "CONDITIONAL_ESTIMATE",
        },
        review_standing={"status": "REVIEWED", "review_publication_hash": fixture_digest("c")},
    )
    delivery = {
        "operation": "EXPERIMENT_DELIVERY_EXPORT",
        **body["review_selector"],
        "review_publication_hash": fixture_digest("c"),
    }
    app.store.place_committee(str(task), goal_id)
    app.store.attribute(
        goal_id,
        {
            "committee_open": {
                "update_task_id": str(task),
                "selector": body["review_selector"],
                "review": {"review_publication_hash": delivery["review_publication_hash"]},
                "closes_at": NOW.isoformat(),
            }
        },
    )
    exported = {"selection": delivery, "export_hash": fixture_digest("f")}
    refused = {"status": "REFUSED", "failure_code": "fixture.unreadable", "next_action": "RETRY"}
    owner_read = app.read

    def read(request, caller):
        answer = owner_read(request, caller)
        if request.operation == "RESEARCH_UPDATE_READBACK":
            answer["status"] = "PROPOSAL_PUBLISHED"
            answer["next_requests"] = {} if caller == "HUMAN" else {"committee_report": delivery}
            if caller != "HUMAN":
                return delivery_completed(app, str(task), answer, caller)
        if request.operation == "EXPERIMENT_DELIVERY_EXPORT":
            try:  # attributed as the dispatcher attributes a research read
                app.attributed_goal(REQUEST_PROVENANCE.get())
            except ValueError as error:
                return {"status": "REFUSED", "failure_code": str(error)}
            if sent == "unreadable":
                return refused
            assert request.update_task_id == task
            assert request.update_publication_hash == delivery["update_publication_hash"]
            assert request.position_basis == delivery["position_basis"]
            assert request.review_publication_hash == delivery["review_publication_hash"]
            return exported
        return answer

    app.attribute(
        app.store.head(goal_id),
        Request(operation="RESEARCH_UPDATE_RUN", update_plan_hash=fixture_digest("d")),
        {"status": "ADMITTED", "task_id": str(task)},
        SESSION,
    )

    def send(document):
        return app.operate(
            PortfolioResearchRequestDocument.model_validate(document).to_operation_request(),
            caller,
        )

    road_id = str(UUID(int=19))
    app.store.attribute(goal_id, {"review_road": road_id})
    open_road = UpdateRoad(road_id, None)
    active = open_road
    app.roads = lambda: SimpleNamespace(update_road=lambda *_, **_kw: active)
    show = Request(operation="GOAL_SHOW", goal_id=goal_id)
    before = app.operate(show, caller)
    assert before.get("next_action") == "CONTINUE_FIRST_USE"
    assert declaration_problem("GOAL_SHOW", before) is None
    assert not {"submit", "complete"} & before["next_requests"].keys()
    assert before["next_requests"]["review"] == {"operation": "ROAD_RUN", "road_id": road_id}
    published_road = UpdateRoad(road_id, "ENDED", "REVIEW_PUBLISHED")
    active = published_road
    app.read = read
    calls.clear()
    offered = app.operate(show, caller)["next_requests"]
    assert calls == [("RESEARCH_UPDATE_READBACK", caller)]
    assert "complete" in offered
    request = offered["complete"]
    assert {v["stage"] for v in request["goal_submission"]["references"]} == {
        "PORTFOLIO",
        "EVIDENCE_CRO",
    }
    assert request["goal_submission"]["criteria"][0]["answer"] is None
    with pytest.raises(ValueError, match="outcome"):
        send(request)
    if repair:
        send(
            {
                "operation": "GOAL_ATTACH",
                "goal_id": str(goal_id),
                "goal_reference": request["goal_submission"]["references"][0],
                "change_reason": "Fixture",
            }
        )
        request = app.operate(show, caller)["next_requests"]["complete"]
    assert request["goal_hash"] == app.store.head(goal_id).goal_hash
    submission = request["goal_submission"]
    submission.update(outcome="NOT_ACHIEVED", summary="Fixture")
    submission["criteria"][0].update(answer="NOT_ASSESSED", note="Fixture")

    active = open_road
    denied = send(request)
    assert denied["status"] == "REFUSED", denied
    assert denied["failure_code"] == "goal.first_use_review_pending"
    assert denied["next_requests"]["review"]["road_id"] == road_id
    assert app.store.head(goal_id).state == "OPEN"
    active = published_road

    if repair:
        submission["references"] = []
        calls.clear()
        missing = send(request)
        assert missing["status"] == "INCOMPLETE" and len(calls) == 1
        request = missing["next_requests"]["complete"]
        assert request["goal_hash"] == missing["goal_hash"]
    else:
        refs = submission["references"]
        refs.append({**refs[0], "reference_id": "also-positions"})
    calls.clear()
    # The submission names its goal (`--goal`) or only its Session.
    named = replace(SESSION, goal_id=str(goal_id)) if sent == "goal" else SESSION
    token = REQUEST_PROVENANCE.set(named)
    answer = send(request)
    assert answer["status"] == "COMPLETE" and answer["outcome"] == "NOT_ACHIEVED"
    unavailable = {**refused, "status": "DELIVERY_UNAVAILABLE", "delivery": delivery}
    if sent == "unreadable":
        assert answer["report"]["portfolio_deliveries"] == []
        assert answer["deliveries_unavailable"] == [unavailable]
        REQUEST_PROVENANCE.reset(token)
        return
    assert "deliveries_unavailable" not in answer
    assert answer["report"]["portfolio_deliveries"] == [exported]
    if not repair:
        assert "also-positions" in {
            row["reference"]["reference_id"] for row in answer["report"]["references"]
        }
    assert len(calls) == 3 and app.store.head(goal_id).state == "COMPLETE"
    calls.clear()
    report = app.operate(Request(**answer["next_requests"]["export"]), "HUMAN")
    assert report["portfolio_deliveries"] == [exported]
    assert calls.count(("EXPERIMENT_DELIVERY_EXPORT", "HUMAN")) == 1
    # The open revision it submitted, exported once the goal has closed, still carries it.
    saved = app.store.load(request["goal_hash"])
    assert saved.state == "OPEN" and app.store.head(goal_id).state == "COMPLETE"
    assert app.export(saved, answer["report"], caller)["portfolio_deliveries"] == [exported]
    # The export names the head its readback holds: none read again, however many references.
    sealed = app.store.head(goal_id)
    body, heads, head, inside = app.readback(sealed, caller), [], app.store.head, []

    def owner(request, actor):  # an owner's reads of goals are its own, not the export's
        inside.append(request.operation)
        try:
            return read(request, actor)
        finally:
            inside.pop()

    def counted(goal):
        if not inside:
            heads.append(goal)
        return head(goal)

    app.store.head, app.read = counted, owner
    try:
        assert app.export(sealed, body, caller)["portfolio_deliveries"] == [exported]
    finally:
        del app.store.head
        app.read = read
    assert goal_id not in heads, (heads, len(body["references"]))
    if sent == "goal":  # any other write or research read named to the closed goal refuses
        with pytest.raises(ValueError, match="closed_open_a_follow_up"):
            app.attributed_goal(REQUEST_PROVENANCE.get())
    REQUEST_PROVENANCE.reset(token)


# A new goal's id is a Host UUIDv7; a goal opened before the declaration index is found again.


def _goals(root: Path) -> GoalApplication:
    store = goal_store(root, "workspace")
    return GoalApplication(
        store, lambda: NOW, lambda *_: {}, lambda _: NOW, lambda _: None, workspace=root
    )


@pytest.mark.proves("product_host.a_reopened_goal_is_found_by_its_declaration")
@pytest.mark.parametrize("case", ["new", "supplied-unknown-id", "two-at-once"])
def test_a_goal_id_is_the_hosts_and_a_reopened_goal_is_found_by_it(tmp_path, monkeypatch, case):
    """A new goal takes a Host UUIDv7 and its reopening answers it, even when two threads open it
    at once; an open naming an id no goal holds is refused by name, as is one whose goal the record
    names and no read finds."""
    request = Request(operation="GOAL_OPEN", goal_declaration=DECLARATION)
    if case == "supplied-unknown-id":
        named = Request(operation="GOAL_OPEN", goal_id=uuid4(), goal_declaration=DECLARATION)
        with pytest.raises(ValueError, match=r"^goal\.id_is_the_hosts$"):
            _goals(tmp_path).operate(named, "HUMAN")
        return
    if case == "two-at-once":  # each finds no goal of this declaration before either opens one
        goals, both, asked = _goals(tmp_path), Barrier(2), local()
        declared = goals.store.declared

        def meeting(key: str) -> UUID | None:
            found: UUID | None = declared(key)
            if not hasattr(asked, "before"):
                asked.before = True
                both.wait()
            return found

        monkeypatch.setattr(goals.store, "declared", meeting)
        with ThreadPoolExecutor(2) as pool:
            sent = [pool.submit(goals.operate, request, "HUMAN") for _ in range(2)]
            opened = [one.result() for one in sent]
        assert sorted(o["status"] for o in opened) == ["GOAL_SAVED", "REUSED_EXACT"]
        assert len({o["goal_id"] for o in opened}) == len(goals.store.goal_ids()) == 1
        return
    first = UUID(str(_goals(tmp_path).operate(request, "HUMAN")["goal_id"]))
    again = _goals(tmp_path).operate(request, "HUMAN")
    assert first.version == 7
    assert (again["status"], again["goal_id"]) == ("REUSED_EXACT", str(first))
    unread = _goals(tmp_path)
    monkeypatch.setattr(unread.store, "head", lambda _: None)
    with pytest.raises(ValueError, match=r"^goal\.opened_not_read_back$"):
        unread.operate(request, "HUMAN")
