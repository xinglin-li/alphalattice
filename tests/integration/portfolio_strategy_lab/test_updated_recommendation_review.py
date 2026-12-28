"""CU review seam over real numerical publications and the booted operations.

Only upstream Task completion is seeded (through Task Control's public stage
API). No CU readback, selector, scope, Evidence/CRO Task or publication is stubbed.
The numerical fixture uses frozen Return/Balanced recipes with synthetic inputs;
it is not another model fit or a claim about the admitted research corpus.
"""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlencode
from uuid import UUID, uuid4

import numpy as np
import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash, schema_structure
from alphalattice.control.product_host.composition import committee
from alphalattice.control.product_host.composition.portfolio_updates import (
    PortfolioUpdatePlan,
    _implementation_hash,
    _task_contract,
)
from alphalattice.control.task_control.contracts import (
    TaskExecutionCompatibility,
    TaskLifecycle,
    TaskStageReceipt,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument as Request,
)
from alphalattice.interface.local_application.web import AdmittedRequest, LocalWebService
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioObservedSettlement,
    PortfolioUpdatePublication,
    advance_decision_state,
    portfolio_update_positions,
)
from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
    REBOUND_RETURN_BOOK_RECIPE,
    TREND_REBOUND_BOOK_RECIPE,
    _post_observed_package,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.static import render_decision_update
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector
from alphalattice.oversight.chief_risk_officer.decision.portfolio_review import (
    PortfolioReviewPublication,
)
from alphalattice.oversight.chief_risk_officer.runtime.portfolio_review_task import (
    PortfolioReviewTaskAdapter,
)
from tests._support.alternative_evidence_desk_fixtures import (
    review_on_the_store as review_on_the_store,
)
from tests._support.identity_fixtures import fixture_digest
from tests.alternative_evidence_desk.planted_corpus import _NOW
from tests.alternative_evidence_desk.review_dossiers import controlled_answer
from tests.alternative_evidence_desk.review_http_support import (
    _raise_interruption,
    _Service,
    build_authority,
    build_workspace,
    start_service,
)
from tests.portfolio_strategy_lab.synthetic_numerical import (
    HASH,
    build_numerical,
    prepared_for,
    snapshot_for,
)

pytestmark = pytest.mark.usefixtures("review_on_the_store")  # its review runs on the Host's store


@pytest.fixture(
    scope="module",
    params=(REBOUND_RETURN_BOOK_RECIPE, TREND_REBOUND_BOOK_RECIPE),
    ids=("Return", "Balanced"),
)
def numerical(request):
    return numerical_of(request.param)


def numerical_of(recipe):
    """The synthetic history a frozen recipe's update advances from."""
    package = _post_observed_package(authority=SimpleNamespace(authority_hash=HASH), recipe=recipe)
    return build_numerical(
        installed_package=package,
        book_recipe=recipe,
        listing_ids=tuple(f"review-{i:03d}" for i in range(130)),
    )


def seed_update(
    service,
    n,
    *,
    previous=None,
    day=0,
    observed=False,
    legacy_settlement=False,
    stored_before=False,
    finished=True,
):
    """Publish through existing owners, capture exact Task input and stage evidence.

    An update not `finished` is admitted alone, its stages still to run: its Task is the answer.
    """
    owner, registry = service.session.operations.updates, service.registry
    store = owner.store
    index = n.first + day + int(observed)
    market = snapshot_for(n, index)
    prepared = None if observed else prepared_for(n, index)
    plan = PortfolioUpdatePlan.create(
        strategy_package_id=n.checkpoint.package.strategy_id,
        workspace_manifest_hash=service.session.workspace_manifest.manifest_hash,
        catalog_hash=HASH,
        checkpoint_hash=n.checkpoint.content_hash,
        parent_hash=None if previous is None else previous.content_hash,
        prepared_input_hash=None if prepared is None else prepared.content_hash,
        requested_input_hash=None if prepared is None else prepared.content_hash,
        observed_through=market.through,
        source_hash=HASH,
        market_hash=market.content_hash,
        implementation_hash=_implementation_hash(),
    )
    store.publish_decision_checkpoint(n.checkpoint)
    store.content.publish_model(category="decision-plans", value=plan, identity_field="plan_hash")
    store.publish_decision_observations(market)
    value = advance_decision_state(
        checkpoint=n.checkpoint,
        previous=previous,
        prepared=prepared,
        observed=market,
        plan_hash=plan.plan_hash,
        published_at=_NOW,
    )
    if legacy_settlement:

        def legacy(entry):
            if entry is None:
                return None
            payload = entry.model_dump(mode="json", exclude={"content_hash", "pretrade_weights"})
            return PortfolioObservedSettlement.model_validate(
                {**payload, "content_hash": canonical_hash(payload)}
            )

        value = PortfolioUpdatePublication.create(
            **{
                **{k: getattr(value, k) for k in type(value).model_fields if k != "content_hash"},
                "events": tuple(legacy(e) for e in value.events),
                "active_entry": legacy(value.active_entry),
            }
        )
    html_hash, _ = store.publish_html(
        render_decision_update(
            n.checkpoint, (*store.decision_history(n.checkpoint.history_hash), value)
        )
    )
    value = PortfolioUpdatePublication.create(
        **{
            **{k: getattr(value, k) for k in type(value).model_fields if k != "content_hash"},
            "html_hash": html_hash,
        }
    )
    if stored_before:  # published before its rendering-free digest was minted, sealed as then
        payload = value.model_dump(mode="json", exclude={"content_hash", "publication_hash"})
        value = PortfolioUpdatePublication.model_validate(
            {**payload, "content_hash": canonical_hash(payload)}
        )
    store.publish_decision_update(value)
    envelope, goal, workflow = _task_contract(plan)
    task = registry.admit(
        input_envelope=envelope, goal=goal, plan=workflow, observed_at=_NOW
    ).record
    if not finished:
        return task.task_id
    compatibility = TaskExecutionCompatibility.create(
        task_contract_hash=canonical_hash(schema_structure(PortfolioUpdatePlan)),
        workflow_definition_hash=workflow.workflow_definition_hash,
        input_schema_id=envelope.input_schema_id,
        domain_policy_hash=plan.checkpoint_hash,
        framework_identity_hash=plan.implementation_hash,
    )
    _, execution = registry.start_next(
        compatibility=compatibility,
        worker_instance_id=uuid4(),
        observed_at=_NOW,
        expected_task_id=task.task_id,
    )
    for definition, identity in zip(
        workflow.work_items, (plan.plan_hash, market.content_hash, value.content_hash), strict=True
    ):
        item = registry.begin_work_item(
            task_id=task.task_id,
            execution_id=execution.execution_id,
            stage_id=definition.stage_id,
            observed_at=_NOW,
        )
        evidence = owner._evidence(definition.stage_id, identity)
        registry.mark_ready(
            task_id=task.task_id,
            execution_id=execution.execution_id,
            stage_id=definition.stage_id,
            evidence=evidence,
            observed_at=_NOW,
        )
        registry.verify_work_item(
            TaskStageReceipt.from_identity(
                receipt_id=uuid4(),
                task_id=task.task_id,
                execution_id=execution.execution_id,
                stage_id=definition.stage_id,
                work_item_definition_hash=item.definition_hash,
                verifier_id=definition.verifier_id,
                evidence=evidence,
                status="VERIFIED",
                failure_code=None,
                observed_at=_NOW,
            )
        )
    assert registry.task(task.task_id).lifecycle is TaskLifecycle.SUCCEEDED
    body = service.get(f"/api/portfolio-update?task_id={task.task_id}")
    assert "publication" in body, body
    assert body["publication"]["content_hash"] == value.content_hash
    return value, body["review_selector"]


@contextmanager
def update_host(path, numerical, *, stored_before=False):
    """A live Host holding one published update, and what it was built from."""
    workspace, _ = build_workspace(path)
    positions = tuple(
        SimpleNamespace(listing_id=v) for v in numerical.checkpoint.ordered_listing_ids
    )
    authority = build_authority(
        tmp_path=path,
        report=SimpleNamespace(window_end_book=SimpleNamespace(positions=positions)),
    )
    service = start_service(workspace, authority, path)
    context = SimpleNamespace(
        service=service,
        authority=authority,
        workspace=workspace,
        n=numerical,
        path=path,
    )
    try:
        context.value, context.selector = seed_update(
            service, numerical, stored_before=stored_before
        )
        yield context
    finally:
        context.service.session.stop()


@pytest.fixture
def updated(tmp_path, numerical, request):
    stored_before = getattr(request, "param", False)
    with update_host(tmp_path, numerical, stored_before=stored_before) as context:
        yield context


def _held_by_a_road(service: Any, task: str, package: str, folder: object) -> None:
    """Record an open review road on this update, as its start records it, so the road holds it."""
    from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW

    service.session.operations.roads.ledger.approve(
        EVIDENCE_REVIEW,
        {"strategy_package_id": package, "bundle_directory": str(folder), "update_task_id": task},
        caller="HUMAN",
        wake=None,
        requester={},
    )


def ready_for_review(c):
    """Read the update's evidence, and hold its date by a review road as the road's start does:
    the CRO's review of a date is admitted, and recovered, only there."""
    c.service.post("/api/evidence-refresh", c.selector)
    c.service.drain()
    package = c.n.checkpoint.package.strategy_id
    _held_by_a_road(c.service, c.selector["update_task_id"], package, c.path / "road")


def test_updated_book_uses_exact_source_not_the_default_result(updated, monkeypatch):
    c = updated
    service = c.service
    task = c.selector["update_task_id"]
    update_url = f"/api/portfolio-update?task_id={task}"
    evidence_url = "/api/evidence-cro?" + urlencode(c.selector)
    from alphalattice.interface.local_application.client import continued

    readback = service.get(update_url)
    # Home shows the book before its review, and claims nothing of the review.
    waiting = service.get("/api/workbench/today?language=zh")
    assert (waiting["review"], waiting["verdict"], waiting["watch"]) == (
        "REVIEW_UNFINISHED",
        None,
        [],
    )
    assert waiting["selector"] == c.selector and waiting["late"] == [
        {"what": "open_passed", "words": "已过建仓时间"}
    ]
    shown = [row["now"] for row in waiting["holdings"] if row["move"] != "exited"]
    assert sorted(shown) == sorted(row["weight"] for row in readback["position_rows"])
    assert waiting["counts"]["exited"] == len(readback["exit_rows"])
    positions = portfolio_update_positions(c.value)
    expected_held = {
        k
        for k, w in zip(c.n.checkpoint.ordered_listing_ids, positions.weights, strict=True)
        if w > 0
    }
    expected_exits = {
        k
        for k, w, before in zip(
            c.n.checkpoint.ordered_listing_ids, positions.weights, positions.preceding, strict=True
        )
        if w == 0 and before > 0
    }
    assert expected_exits
    assert {r["listing_id"] for r in readback["position_rows"]} == expected_held
    assert {r["listing_id"] for r in readback["exit_rows"]} == expected_exits
    for row in readback["position_rows"] + readback["exit_rows"]:
        assert row["change_reference"] == {
            "unit": "bps",
            "prior_session": c.value.pending_proposal.schedule.formation_session.isoformat(),
        }
    held_page, exit_page = readback["html"].split("<h2>Exits", 1)
    assert all(
        f"<td>{name}</td>" not in held_page and f"<td>{name}</td>" in exit_page
        for name in expected_exits
    )
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        reused_read,
    )

    reused = reused_read(service.registry, c.value.plan_hash, "PORTFOLIO_UPDATE_READBACK")
    assert reused["publication_task_id"] == task
    expected = {"operation": "PORTFOLIO_UPDATE_READBACK", "task_id": task}
    assert continued("PORTFOLIO_UPDATE_READBACK", reused, {}, frozenset({"task_id"})) == expected
    assert reused_read(service.registry, fixture_digest("unrun update plan"), "READ") == {}
    refused = service.agent(Request(operation="EXPERIMENT_READBACK", task_id=UUID(task)))
    assert refused["failure_code"] == "research_experiment.task_kind_mismatch", refused
    assert refused["detail"] and refused["task_kind"], refused
    assert refused["next_requests"] == {"task": {"operation": "STATUS", "task_id": task}}
    allowed = frozenset(c.selector)
    for operation in ("EVIDENCE_PREVIEW", "EVIDENCE_CRO", "CRO_REVIEW_DOSSIER"):
        assert continued(operation, readback, {}, allowed) == {"operation": operation, **c.selector}
    section = service.get(evidence_url)
    assert section["book"]["authority"] == "CONDITIONAL_RESEARCH_PROPOSAL"
    subject = section["book"]["update_subject"]
    assert subject["strategy_package_id"] == c.n.checkpoint.package.strategy_id
    assert subject["position_hash"] == c.value.pending_proposal.content_hash
    assert section["book"]["result_hash"] is None
    declaration = {
        "title": "Positions",
        "objective": "Review positions",
        "kind": "RESEARCH",
        "criteria": [{"criterion_id": "positions", "text": "Positions stand."}],
    }
    opened = service.agent(
        Request(
            operation="GOAL_OPEN",
            change_reason="Review positions",
            goal_declaration=declaration,
        )
    )
    goal_id = UUID(str(opened["goal_id"]))
    floor = committee.open_floor(
        service.session.operations.goals.store,
        goal_id,
        readback,
        section,
        session=("claude-code", "committee-reader"),
        now=_NOW,
    )
    context = committee.context(floor, _NOW)
    assert service.get(update_url)["committee_context"] == context
    assert service.get(evidence_url)["book"]["committee_context"] == context
    with monkeypatch.context() as missing:
        missing.setattr(service.review, "registry", None)
        cold = service.get(evidence_url)
        assert cold["state"] == "EVIDENCE_AUTHORITY_NOT_ADMITTED"
        assert cold["book"]["committee_context"] == context
    initial = len(service.registry.tasks())
    wrong_publication = fixture_digest("unbound update publication")
    for replacement, refused in (
        (
            {"update_publication_hash": wrong_publication},
            "portfolio_update.publication_not_bound_to_task",
        ),
        (
            {"position_basis": "OBSERVED_RESEARCH_ENTRY"},
            "product_host.evidence_review_update_basis_mismatch",
        ),
    ):
        code, body = service.request(
            "/api/evidence-cro?" + urlencode({**c.selector, **replacement})
        )
        assert (code, body["failure_code"]) == (400, refused), body
        assert body["detail"] and body["next_action"], body
    code, body = service.request(
        "/api/evidence-cro?" + urlencode({**c.selector, "result_hash": service.result_hash()})
    )
    assert (code, body["status"], body["failure_code"]) == (
        200,
        "REFUSED",
        "product_host.evidence_review_selector_ambiguous",
    ), body
    assert body["next_action"] == "NAME_ONE_BOOK" and body["detail"]
    assert len(service.registry.tasks()) == initial
    refreshed = service.post("/api/evidence-refresh", c.selector)
    assert refreshed["disposition"] == "ADMITTED"
    service.drain()
    with monkeypatch.context() as progress:
        progress.setattr(service.review, "read_update", lambda *_: pytest.fail("book reread"))
        recovery = service.get("/api/tasks/recovery?task_id=" + refreshed["task_id"])
    assert recovery["next_requests"]["subject"] == {"operation": "EVIDENCE_CRO", **c.selector}
    from alphalattice.interface.local_application.labels import title

    assert recovery["subject_context"]["name"] == title(c.n.checkpoint.package.strategy_id)
    assert recovery["subject_context"]["name_zh"] == title(
        c.n.checkpoint.package.strategy_id, chinese=True
    )
    entry = c.value.pending_proposal.schedule.entry_session.isoformat()
    assert recovery["subject_context"]["date"] == entry
    reading = service.agent(Request(operation="CRO_REVIEW_DOSSIER", **c.selector))
    # A review road on the date holds it from here; the review goes on against its exact source.
    _held_by_a_road(service, task, subject["strategy_package_id"], c.path / "road")
    bundle = service.agent(
        Request(
            operation="AGENT_BUNDLE_PREPARE",
            agent_role="CRO",
            **c.selector,
            bundle_directory=str(c.path / "cro-bundle"),
        )
    )
    index = next(row["text"] for row in bundle["files"] if row["name"] == "README.md")
    assert subject["strategy_package_id"] in index
    assert title(subject["strategy_package_id"]) in index
    cro = service.post("/api/cro-review", c.selector)
    assert cro["disposition"] == "ADMITTED"
    service.drain()
    cro_context = service.get("/api/tasks/recovery?task_id=" + cro["task_id"])["subject_context"]
    assert cro_context["date"] == entry
    resolve_book = service.review.resolve_book
    book_reads = []

    def counted(selector, **opened):
        book_reads.append((str(selector.update_task_id), selector.update_publication_hash))
        return resolve_book(selector, **opened)

    with monkeypatch.context() as observed:
        observed.setattr(service.review, "resolve_book", counted)
        published = service.get(evidence_url)
    assert book_reads == [(task, c.value.review_name)]
    assert published["state"] == "REVIEW_PUBLISHED", published
    assert published["review_publication_hash"]
    # regression (FAR-PAST-FIRST-USE B): Evidence read after the positions' formation is named
    # where the review is read; on the formation's own session nothing is said.
    from alphalattice.oversight.chief_risk_officer.decision.views import cutoff_words

    standing = service.get(update_url)["review_standing"]
    formation = c.value.pending_proposal.schedule.formation_session.isoformat()
    said = cutoff_words(datetime.fromisoformat(standing["evidence_as_of"]), formation)
    assert said and standing["cutoff_words"] == list(said), standing
    close = c.value.pending_proposal.schedule.formation_close_at
    assert cutoff_words(close + timedelta(hours=2), formation) == ()
    # No committee opens on this kind of update, so neither the page's read nor an agent's
    # offers one: COMMITTEE_OPEN would refuse it.
    read = Request.model_validate({"operation": "EVIDENCE_CRO", **c.selector})
    agent = service.session.operations.execute(
        read.to_operation_request(), caller="EXTERNAL_AUTOMATION"
    )
    assert agent["state"] == "REVIEW_PUBLISHED", agent
    assert not {"committee", "committee_report"} & {
        *published["next_requests"],
        *agent["next_requests"],
    }
    export_selector = {
        **c.selector,
        "review_publication_hash": published["review_publication_hash"],
    }
    read_update = service.review.read_update
    export_reads = []

    def exact_update(*args):
        export_reads.append(args)
        return read_update(*args)

    with monkeypatch.context() as observed:
        observed.setattr(service.review, "read_update", exact_update)
        exported = service.get("/api/evidence-cro/export?" + urlencode(export_selector))
    assert export_reads == [(UUID(task), c.value.review_name)]
    pinned = service.get("/api/evidence-cro?" + urlencode(export_selector))
    assert pinned["book"]["committee_context"] == context
    assert "committee_context" not in exported and "committee_context" not in exported["portfolio"]
    assert exported["portfolio"]["publication"] == c.value.model_dump(mode="json")
    assert exported["review"]["dossier"]["report_hash"] is None
    assert exported["review"]["dossier"]["update_subject"] == subject
    assert exported["evidence"]["verified_spans"]
    assert "Evidence &amp; CRO" in exported["html"]
    assert all(line in exported["html"] for line in reading["coverage_words"])
    assert said and all(line in exported["html"] for line in said)
    issuers = exported["review"]["dossier"]["issuers"]
    held = sum(value["ending_weight"] > 0 for value in issuers)
    assert f"<dt>Held issuers in scope</dt><dd>{held}</dd>" in exported["html"]
    assert exported["export_hash"] == canonical_hash(
        {k: v for k, v in exported.items() if k != "export_hash"}
    )
    assert service.agent(Request(operation="EVIDENCE_CRO_EXPORT", **export_selector)) == exported
    delivery_request = {"operation": "EXPERIMENT_DELIVERY_EXPORT", **export_selector}
    delivery = service.post("/api/research/delivery", delivery_request)
    assert delivery["selection"] == delivery_request
    positions = delivery["sections"]["positions"]
    assert positions["status"] == "PRESENT" and readback["position_rows"]
    assert positions["value"]["position_rows"] == readback["position_rows"]
    assert positions["value"]["exit_rows"] == readback["exit_rows"]
    review = delivery["sections"]["evidence_cro"]["value"]
    assert review["portfolio"]["publication"] == exported["portfolio"]["publication"]
    # The person's page is the delivery's own: what it is composed from keeps its sealed bytes.
    assert review["html"] == exported["html"] and positions["value"]["html"] == readback["html"]
    assert delivery["html"].index("All holdings") < delivery["html"].index("Full record")
    shares = [row["weight"] for row in readback["position_rows"]]
    assert all(f"<b>{share}</b>" in delivery["html"] for share in shares)
    # The Workbench shows the page this export gives, byte for byte, and files nothing to show it.
    application, asked = service.session.web.application, parse_qs(urlencode(export_selector))
    route = application.routes[("GET", "/report/day")]
    with monkeypatch.context() as reading:
        for writes in ("unfiled", "delivery_completed"):
            reading.setattr(committee, writes, _raise_interruption)
        shown, chinese = (
            application.dispatch(
                AdmittedRequest(
                    route=route,
                    asset=None,
                    query=asked | named,
                    content_length=0,
                    issues_session=False,
                ),
                b"",
            )
            for named in ({}, {"language": ["zh"]})
        )
    assert (shown.status, shown.framed) == (200, True)
    assert shown.body.decode("utf-8") == delivery["html"]
    assert '<html lang="zh' in chinese.body.decode("utf-8")  # as its reader chose in the page
    # Its review published, the date still waits for the committee opened on it.
    today = service.get("/api/workbench/today?language=zh")  # in the words of the first read
    assert (today["review"], today["verdict"]) == ("COMMITTEE_OPEN", None)
    assert today["reviewed"]["publication"] == published["review_publication_hash"]
    assert today["holdings"] == [{**row, "why": "", "line": ""} for row in waiting["holdings"]]
    assert f"<b>{today['top']['now']}</b>" in delivery["html"]
    code, body = service.request(
        "/api/research/delivery",
        method="POST",
        payload={**delivery_request, "update_publication_hash": wrong_publication},
    )
    assert code == 200
    assert body["status"] == "REFUSED"
    assert body["failure_code"] == "portfolio_update.publication_not_bound_to_task"
    calls, tasks = (
        len(service.review.review_actor.observed_deadlines),
        len(service.registry.tasks()),
    )
    assert service.post("/api/cro-review", c.selector)["disposition"] == "REUSED_EXACT"
    assert (len(service.review.review_actor.observed_deadlines), len(service.registry.tasks())) == (
        calls,
        tasks,
    )
    observed, observed_selector = seed_update(service, c.n, previous=c.value, observed=True)
    parent_alias = {**c.selector, "update_task_id": observed_selector["update_task_id"]}
    assert (
        service.get("/api/evidence-cro?" + urlencode(parent_alias))["review_publication_hash"]
        == published["review_publication_hash"]
    )
    assert service.post("/api/cro-review", parent_alias)["disposition"] == "REUSED_EXACT"
    facts = portfolio_update_positions(observed)
    assert facts.preceding is not None
    np.testing.assert_array_equal(observed.book.weights, c.n.reference.executed_weights[c.n.first])
    after = service.get("/api/evidence-cro?" + urlencode(observed_selector))
    assert after["state"] != "REVIEW_PUBLISHED", "a different basis cannot inherit the verdict"
    assert after["book"]["authority"] == "OBSERVED_RESEARCH_ENTRY"
    if after["state"] == "AWAITING_ALTERNATIVE_EVIDENCE":
        service.post("/api/evidence-refresh", observed_selector)
        service.drain()
    observed_task = observed_selector["update_task_id"]
    _held_by_a_road(service, observed_task, subject["strategy_package_id"], c.path / "observed")
    service.post("/api/cro-review", observed_selector)
    service.drain()
    assert (
        service.get("/api/evidence-cro?" + urlencode(observed_selector))["state"]
        == "REVIEW_PUBLISHED"
    )
    code, refused = service.request(
        "/api/evidence-cro/export?"
        + urlencode(
            {**observed_selector, "review_publication_hash": published["review_publication_hash"]}
        )
    )
    assert code == 400 and "subject_mismatch" in refused["refused"]
    service.session.stop()
    c.service = start_service(
        c.workspace, replace(c.authority, model_authority_admitted=False, review_actor=None), c.path
    )
    tasks = len(c.service.registry.tasks())
    assert c.service.get("/api/evidence-cro/export?" + urlencode(export_selector)) == exported
    assert (
        c.service.post("/api/cro-review", c.selector)["disposition"]
        == "REFUSED_MODEL_AUTHORITY_NOT_ADMITTED"
    )
    assert len(c.service.registry.tasks()) == tasks
    other_recipe = (
        TREND_REBOUND_BOOK_RECIPE
        if c.n.checkpoint.package.strategy_id == "RETURN_G6_MU_ONLY"
        else REBOUND_RETURN_BOOK_RECIPE
    )
    other_package = _post_observed_package(
        authority=SimpleNamespace(authority_hash=HASH), recipe=other_recipe
    )
    other = build_numerical(
        installed_package=other_package,
        book_recipe=other_recipe,
        listing_ids=tuple(f"review-{i:03d}" for i in range(130)),
    )
    other_value, _ = seed_update(c.service, other)
    tasks = len(c.service.registry.tasks())
    all_history = c.service.get("/api/research-history?history_limit=50")
    assert any(
        r["book"] and r["book"].get("update_publication_hash") == other_value.review_name
        for r in all_history["entries"]
    )
    history = c.service.get(
        "/api/research-history?"
        + urlencode(
            {
                "strategy_package_id": c.n.checkpoint.package.strategy_id,
                "history_limit": 50,
            }
        )
    )
    assert history["status"] == "AVAILABLE", history
    updates = [r for r in history["entries"] if r["kind"] == "CONTINUOUS_UPDATE"]
    assert all(r["final_delivery"] is True for r in updates)
    assert {r["book"]["update_publication_hash"] for r in updates} == {
        c.value.review_name,
        observed.review_name,
    }
    # Each publication is dated by its own publication time, not its Task's
    # admission, so a newer result never sorts after an older one.
    dated = {value.review_name: value.published_at.isoformat() for value in (c.value, observed)}
    assert {r["book"]["update_publication_hash"]: r["recorded_at"] for r in updates} == dated
    assert {r["book"]["update_publication_hash"]: r["positions_session"] for r in updates} == {
        value.review_name: (value.pending_proposal or value.book).schedule.entry_session.isoformat()
        for value in (c.value, observed)
    }
    assert all(
        r["strategy_package_id"] == c.n.checkpoint.package.strategy_id for r in history["entries"]
    )
    reviews = [r for r in history["entries"] if r["kind"] == "CRO_REVIEW"]
    historical = next(
        r for r in reviews if r["review_publication_hash"] == published["review_publication_hash"]
    )
    assert historical["book"] == {k: str(v) for k, v in c.selector.items()}

    c.service.review.clock = lambda: _NOW + timedelta(days=180)
    assert c.service.get("/api/evidence-cro/export?" + urlencode(export_selector)) == exported
    assert len(c.service.registry.tasks()) == tasks


def test_legacy_settlement_omits_new_field_and_never_invents_changes(numerical):
    n = numerical
    first = advance_decision_state(
        checkpoint=n.checkpoint,
        previous=None,
        prepared=prepared_for(n, n.first),
        observed=snapshot_for(n, n.first),
        plan_hash=HASH,
        published_at=_NOW,
    )
    second = advance_decision_state(
        checkpoint=n.checkpoint,
        previous=first,
        prepared=None,
        observed=snapshot_for(n, n.first + 1),
        plan_hash=HASH,
        published_at=_NOW,
    )
    original = second.events[-1]
    payload = original.model_dump(mode="json", exclude={"pretrade_weights", "content_hash"})
    payload["content_hash"] = canonical_hash(payload)
    legacy = PortfolioObservedSettlement.model_validate(payload)
    assert legacy.model_dump(mode="json") == payload
    assert legacy.pretrade_weights is None
    assert original.entry == legacy.entry and original.turnover == legacy.turnover
    payload["pretrade_weights"] = list(original.pretrade_weights)
    with pytest.raises(ValueError, match="identity_invalid"):
        PortfolioObservedSettlement.model_validate(payload)


def test_legacy_entry_stays_readable_but_cannot_invent_a_review(updated):
    c = updated
    value, selector = seed_update(
        c.service, c.n, previous=c.value, observed=True, legacy_settlement=True
    )
    tasks = len(c.service.registry.tasks())
    body = c.service.get("/api/evidence-cro?" + urlencode(selector))
    assert body["state"] == "REVIEW_INPUT_INCOMPLETE"
    assert not body["available_actions"]
    exported = c.service.get("/api/evidence-cro/export?" + urlencode(selector))
    assert exported["review"] is None and exported["portfolio"]["publication"] == value.model_dump(
        mode="json"
    )
    status, refused = c.service.request("/api/cro-review", method="POST", payload=selector)
    assert status == 400 and "input_incomplete" in refused["refused"]
    assert len(c.service.registry.tasks()) == tasks
    assert not c.service.review.review_actor.observed_deadlines


def _read_a_review_sealed_before_the_digest(c):
    """A review completed on a publication stored before the digest, read by a later Host as
    it was sealed: by its stored selector, with no submission and no recovery."""
    assert c.value.publication_hash is None
    assert c.selector["update_publication_hash"] == c.value.content_hash
    c.service.post("/api/cro-review", c.selector)
    c.service.drain()
    (sealed,) = c.service.review.artifacts.values(
        "cro-review-publications", PortfolioReviewPublication
    )
    assert sealed.update_subject.update_publication_hash == c.value.content_hash
    c.service.session.stop()
    c.service = start_service(c.workspace, c.authority, c.path)
    assert c.service.session.resumed_task_ids == ()
    tasks = len(c.service.registry.tasks())
    read = c.service.get("/api/evidence-cro?" + urlencode(c.selector))
    assert read["state"] == "REVIEW_PUBLISHED", read
    assert read["review_publication_hash"] == sealed.publication_hash
    pinned = {**c.selector, "review_publication_hash": sealed.publication_hash}
    exported = c.service.get("/api/evidence-cro/export?" + urlencode(pinned))
    assert exported["review"]["publication"]["publication_hash"] == sealed.publication_hash
    assert exported["review"]["dossier"]["update_subject"] == sealed.update_subject.model_dump(
        mode="json"
    )
    assert exported["portfolio"]["publication"] == c.value.model_dump(mode="json")
    assert len(c.service.registry.tasks()) == tasks  # read, never submitted or recovered


@pytest.mark.parametrize(
    "tamper,prepared,updated",
    [(False, False, False), (True, False, False), (False, True, False), (False, False, True)],
    ids=["resume", "refuse-tampered-source", "prepared", "stored-before"],
    indirect=["updated"],
)
def test_update_review_recovery_revalidates_its_exact_source(
    updated, monkeypatch, tamper, prepared
):
    c = updated
    service = c.service
    ready_for_review(c)
    if c.value.publication_hash is None:  # stored before the digest: its sealed review is read
        _read_a_review_sealed_before_the_digest(c)
        return
    with monkeypatch.context() as patch:
        patch.setattr(PortfolioReviewTaskAdapter, "verify_stage", _raise_interruption)
        if prepared:
            dossier = service.agent(Request(operation="CRO_REVIEW_DOSSIER", **c.selector))
            answer = controlled_answer(
                dossier["dossier"], *service.review.review_actor.risks
            ).model_dump(mode="json")
            execute = PortfolioReviewTaskAdapter.execute_stage
            read_update = service.review.read_update
            stage_reads = []

            def count_acquisition(adapter, **args):
                reads = []

                def read(*key):
                    reads.append(key)
                    return read_update(*key)

                with monkeypatch.context() as observed:
                    observed.setattr(service.review, "read_update", read)
                    outcome = execute(adapter, **args)
                stage_reads.append((args["work_item"].stage_id, reads))
                return outcome

            patch.setattr(PortfolioReviewTaskAdapter, "execute_stage", count_acquisition)
            submitted = service.review.submit_assessment(
                dispatcher=service.session.dispatcher,
                selector=BookSelector(
                    update_task_id=UUID(c.selector["update_task_id"]),
                    update_publication_hash=c.selector["update_publication_hash"],
                    position_basis=c.selector["position_basis"],
                ),
                dossier_hash=dossier["dossier"]["dossier_hash"],
                policy_hash=dossier["decision_policy_hash"],
                schema_hash=dossier["assessment_schema_hash"],
                answer=answer,
                caller="EXTERNAL_AUTOMATION",
            )
            assert submitted.disposition == "ADMITTED", submitted
            admitted = {"task_id": str(submitted.task_id)}
        else:
            admitted = service.post("/api/cro-review", c.selector)
        service.drain()
        if prepared:
            exact = (UUID(c.selector["update_task_id"]), c.value.review_name)
            assert stage_reads == [("admit_portfolio_review", [exact])]
    task_id = UUID(admitted["task_id"])
    task = service.registry.task(task_id)
    assert task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
    path = service.session.operations.updates.store.content.artifact_path(
        category="decision-updates", content_hash=c.value.content_hash
    )
    original = path.read_bytes()
    calls = len(service.review.review_actor.observed_deadlines)
    service.session.stop()
    if tamper:
        path.write_bytes(b"tampered")
    try:
        c.service = start_service(c.workspace, c.authority, c.path)
        assert c.service.session.resumed_task_ids == (task_id,)
        c.service.drain()
        recovered = c.service.registry.task(task_id)
        assert recovered.input == task.input
        values = c.service.review.artifacts.values(
            "cro-review-publications", PortfolioReviewPublication
        )
        if tamper:
            assert recovered.lifecycle is TaskLifecycle.BLOCKED
            assert not values
            assert len(c.service.review.review_actor.observed_deadlines) == calls
        else:
            assert recovered.lifecycle is TaskLifecycle.SUCCEEDED
            assert len(values) == 1
            assert values[0].update_subject.update_publication_hash == c.value.review_name
            assert len(c.service.review.review_actor.observed_deadlines) == calls + int(
                not prepared
            )
    finally:
        path.write_bytes(original)


def _in_process(service, path, *, method="GET", payload=None, token="valid"):
    """The Host's own route, dispatched in this process: the same answer without a socket."""
    del token
    route, _, query = path.partition("?")
    application = service.session.web.application
    body = b"" if payload is None else json.dumps(payload).encode("utf-8")
    admitted = AdmittedRequest(
        route=application.routes[(method, route)],
        asset=None,
        query=parse_qs(query),
        content_length=len(body),
        issues_session=False,
    )
    response = application.dispatch(admitted, body)
    return response.status, json.loads(response.body or b"{}")


@pytest.mark.proves("composition.sealed_review_update_verified_once")
@pytest.mark.parametrize("numerical", [REBOUND_RETURN_BOOK_RECIPE], ids=["Return"], indirect=True)
def test_a_sealed_review_update_is_verified_once_for_its_concurrent_readers(
    tmp_path, numerical, monkeypatch
):
    """Readers of one sealed update share one verification of the publication they name, each
    with its own copy, until the Task's record or evidence hashes change or a full proof reads."""
    monkeypatch.setattr(LocalWebService, "start", lambda _self: "http://127.0.0.1:12345/")
    monkeypatch.setattr(_Service, "request", _in_process)
    workspace, _ = build_workspace(tmp_path)
    service = start_service(workspace, None, tmp_path)
    try:
        value, selector = seed_update(service, numerical)
        operations = service.session.operations
        task, publication = UUID(selector["update_task_id"]), value.content_hash
        reader, real, verified = operations.updates, operations.updates.readback, []
        entered, release, failing = threading.Event(), threading.Event(), [True]
        from alphalattice.control.workspace_runtime import verified_readbacks

        waiting, waiters, wait_lock = threading.Event(), [0], threading.Lock()

        class ObservedFuture(verified_readbacks.Future):
            def result(self, timeout=None):
                with wait_lock:
                    waiters[0] += 1
                    if waiters[0] == 14:
                        waiting.set()
                return super().result(timeout)

        monkeypatch.setattr(verified_readbacks, "Future", ObservedFuture)

        def counted(*args, **kwargs):
            verified.append(args)
            entered.set()
            assert release.wait(10)
            if failing[0]:
                raise ValueError("portfolio_update.verification_failed")
            return real(*args, **kwargs)

        def fifteen_readers():
            entered.clear(), release.clear(), waiting.clear()
            waiters[0] = 0
            with ThreadPoolExecutor(max_workers=15) as pool:
                reads = [
                    pool.submit(operations._read_review_update, task, publication)
                    for _ in range(15)
                ]
                assert entered.wait(10) and waiting.wait(10)
                release.set()
                return [r.exception(timeout=20) or r.result() for r in reads]

        monkeypatch.setattr(reader, "readback", counted)
        assert all(isinstance(r, ValueError) for r in fifteen_readers())  # shared while in flight
        failing[0], before = False, len(verified)
        bodies = fifteen_readers()  # the failure was not kept: verified afresh, once for all 15
        assert len(verified) == before + 1 and all(b == bodies[0] for b in bodies)
        bodies[0]["publication"] = None  # each reader holds its own copy
        held = operations._read_review_update(task, publication)  # a later, serial reader
        assert held == bodies[1] and len(verified) == before + 1  # answered by the held one
        held["publication"] = None
        assert operations._read_review_update(task, publication) == bodies[1]
        from alphalattice.control.product_host.composition import review_updates

        sealed = review_updates.sealed_update_key
        with monkeypatch.context() as moved:  # another record or evidence hash verifies afresh
            moved.setattr(review_updates, "sealed_update_key", lambda *a: (sealed(*a)[0], "x", ()))
            assert operations._read_review_update(task, publication) == bodies[1]
        assert len(verified) == before + 2
        assert operations._read_review_update(task, publication) == bodies[1]  # held again
        from alphalattice.control.workspace_runtime.verified_facts import full_content_proof

        path = operations.updates.store.content.artifact_path(
            category="decision-updates", content_hash=publication
        )
        original_bytes = path.read_bytes()
        try:
            path.write_bytes(b"tampered")
            with pytest.raises(ValueError):
                real(task, publication_hash=publication)
            with full_content_proof(), pytest.raises(ValueError, match="content_store"):  # EV2
                operations._read_review_update(task, publication)
            # The next Host holds nothing: its first read of the update is cold and refuses.
            monkeypatch.setattr(operations, "readbacks", verified_readbacks.VerifiedReadbacks())
            with pytest.raises(ValueError):
                operations._read_review_update(task, publication)
        finally:
            path.write_bytes(original_bytes)
        assert operations._read_review_update(task, publication) == bodies[1]
        readbacks, named = verified_readbacks.VerifiedReadbacks(), []
        final, parent = ({"publication": {"content_hash": n}} for n in ("f", "p"))

        def owner(name):
            named.append(name)
            return parent if name == "p" else final

        book = partial(readbacks.book, verify=owner, final=lambda: ("f",))
        assert book(task, "p") == parent and named == ["p"]  # an earlier one by its name alone
        assert book(task, None) == final and book(task, "p") and book(task, None) == final
        assert named == ["p", None, "p"]  # an earlier one never displaces the held final
        assert book(publication, "f") == final and book(publication, None) == final
        assert named[3:] == ["f"]  # the final named by its hash, then read as the final: once
    finally:
        service.session.stop()
