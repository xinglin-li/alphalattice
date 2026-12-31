"""The real Factor owner behind Local Web, independent of Portfolio numerics."""

from __future__ import annotations

import gc
import json
import multiprocessing
import os
import shutil
import subprocess
import sys
import threading
import time
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
import yaml
from scripts.release import wheel_smoke
from threadpoolctl import threadpool_limits

from alphalattice.capabilities.domain_contracts import spawn
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    publish_research_workspace_manifest,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.task_kinds import VERIFICATION_LEDGER_DIRECTORY
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    bind_factor_inputs,
    factor_input_paths,
    read_factor_bundle,
)
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer import inputs as kept_inputs
from alphalattice.foundation.data_layer.panel_storage import (
    PanelArtifactResolver,
    open_panel_manifest_part,
)
from alphalattice.interface.local_application.cli_contract import error_projection
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchRequestDocument as PortfolioResearchAgentRequest,
)
from alphalattice.kernel.identity import blake3_filename
from alphalattice.protocols.actor_execution.contracts import AgentExecutionBinding
from alphalattice.protocols.research_authoring.contracts import AuthoringError
from tests._support.alternative_evidence_desk_fixtures import (
    review_on_the_store as review_on_the_store,
)
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.local_web_support import (
    InstalledAgent,
    _resolved,
    _Resolver,
)
from tests.portfolio_strategy_lab.process_death import crash
from tests.pytest_environment import served_root
from tests.researcher_methodology_surface.factor_web_support import (
    _alpha_payload,
    _drain_trial,
    _facts,
    _session,
    assert_trial_reads_during_saves,
    refused_at_the_edges,
)
from tests.researcher_methodology_surface.session_workspace import (
    copy_workspace,
    keep_seed_links,
    restore_seed,
    session_workspace,
)
from tests.workspace_task_runner.task_control_support import task_log


def _wait_for_boundary(process: subprocess.Popen[bytes], marker: Path, timeout: float) -> bool:
    """The child signals only after its committed marker was written; EOF wakes a failure."""
    ready = threading.Event()

    def read_signal() -> None:
        for line in process.stdout:
            if line.strip() == b"TEST_BOUNDARY":
                break
        ready.set()

    reader = threading.Thread(target=read_signal, daemon=True)
    reader.start()
    ready.wait(timeout)
    return marker.exists()


@pytest.fixture(scope="module")
def completed_alpha_seed(alpha_seed, tmp_path_factory):
    """Readback, handoff and Feature trials need this model as input, not another fit."""

    def build(root: Path) -> dict:
        restore_seed(alpha_seed[0])  # the outcome bodies its copy names live in that machine
        copy_workspace(alpha_seed[0], root)
        case = (root, *alpha_seed[1:])
        with _session(root) as live:
            plan = _json(live, "/api/experiments/plan", method="POST", payload=_alpha_payload(case))
            sent = _json(
                live,
                "/api/experiments/run",
                method="POST",
                payload={"experiment_plan_hash": plan["plan_hash"]},
            )
            live.dispatcher.drain_for_tests()
            report = _json(live, f"/api/experiments/readback?task_id={sent['task_id']}")
            assert report["status"] == "EXPERIMENT_PUBLISHED", report
        return {}

    source, _metadata = session_workspace(
        tmp_path_factory, "completed_alpha", build, inputs=alpha_seed[0].parent.name
    )
    return source, *alpha_seed[1:]


@pytest.fixture
def completed_alpha_case(completed_alpha_seed, tmp_path):
    root = copy_workspace(completed_alpha_seed[0], tmp_path / "completed-alpha" / "workspace")
    return root, *completed_alpha_seed[1:4], deepcopy(completed_alpha_seed[4])


def _lightgbm_parameters(seed=1729):
    """The installed G6 estimator point, as an author would write it in YAML."""

    from alphalattice.capabilities.alpha_modeling.adapters.lightgbm_dynamic_panel import (
        build_dynamic_panel_lightgbm_recipe,
    )
    from alphalattice.investment.alpha_research.scores.product_recipe import PRODUCT_ESTIMATOR_POINT

    return dict(
        build_dynamic_panel_lightgbm_recipe(PRODUCT_ESTIMATOR_POINT.resolve(seed=seed)).parameters
    )


RANKS = {"top_k": 17, "exit_rank": 18}
"""The least a book holds, on the studies' twenty names: a draft's own ranks are 20 and 40."""


@pytest.mark.usefixtures("review_on_the_store")
def test_completed_alpha_hands_off_to_portfolio_without_refitting(
    completed_alpha_case, monkeypatch, tmp_path
):
    from alphalattice.capabilities.portfolio_inputs.tradability.surface import (
        HistoricalTradabilityBuilder,
        TradabilityBuildCancelled,
    )
    from alphalattice.investment.alpha_research.experiments.development_execution import (
        AlphaExperimentExecutor,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.research_experiment import (
        SEGMENTS,
        PortfolioExperimentCancelled,
        PortfolioReplaySegment,
    )
    from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
        PortfolioResearchArtifactStore,
    )

    root = completed_alpha_case[0]
    with _session(root) as live:
        manifest = (root / "research-workspace.json").read_bytes()
        parents = [
            r
            for r in _json(live, "/api/experiments")["experiments"]
            if r["kind"] == "alpha.model-development" and r["lifecycle"] == "SUCCEEDED"
        ]
        assert parents
        parent_id = parents[0]["task_id"]
        alpha = _json(live, f"/api/experiments/readback?task_id={parent_id}")
        assert alpha["status"] == "EXPERIMENT_PUBLISHED", alpha
        monkeypatch.setattr(
            AlphaExperimentExecutor,
            "execute",
            lambda *a, **k: pytest.fail("Portfolio refitted Alpha"),
        )
        candidate = alpha["result"]["candidates"][0]["candidate_id"]
        before = len(live.session.task_control_registry.tasks())
        draft = _json(
            live,
            "/api/experiments/portfolio-draft",
            method="POST",
            payload={"task_id": parent_id, "candidate_id": candidate},
        )
        assert draft["status"] == "PORTFOLIO_DRAFT_READY", draft
        assert draft["numerical_call_count"] == 0
        assert yaml.safe_load(draft["yaml"]) == draft["document"]
        draft["document"]["portfolio"].update(RANKS)
        request = {"experiment_document": draft["document"]}
        plan = _json(live, "/api/experiments/plan", method="POST", payload=request)
        assert plan["status"] == "PLANNED", plan
        yaml_plan = _json(
            live,
            "/api/experiments/plan",
            method="POST",
            payload={"experiment_yaml": yaml.safe_dump(draft["document"])},
        )
        assert yaml_plan == plan
        bridge = InstalledAgent(live.operations)
        assert (
            json.loads(
                bridge.invoke(PortfolioResearchAgentRequest(operation="EXPERIMENT_PLAN", **request))
            )
            == plan
        )
        assert len(live.session.task_control_registry.tasks()) == before
        sent = _json(
            live,
            "/api/experiments/run",
            method="POST",
            payload={"experiment_plan_hash": plan["plan_hash"]},
            # Admission validates this large retained input before queuing.
            # This is an HTTP functional wait, not a latency or science budget.
            timeout=180,
        )
        live.dispatcher.drain_for_tests()
        task_id = sent.get("task_id") or sent["publication_task_id"]
        body = _json(live, f"/api/experiments/readback?task_id={task_id}")
        assert body["status"] == "EXPERIMENT_PUBLISHED", (
            live.dispatcher.failure(UUID(task_id)) or body
        )
        # A Host that starts has this study's check on disk alone, and answers the same from it.
        live.operations.experiments._ledger.clear()
        restarted = _json(live, f"/api/experiments/readback?task_id={task_id}")
        assert restarted["verification_basis"].startswith("SEALED ")
        assert json.dumps(_facts(restarted)) == json.dumps(_facts(body))
        assert body["portfolio_source"]["alpha_task_id"] == parent_id
        assert "risk_surface_hash" not in body["portfolio_source"]  # no Risk study is linked
        [card] = _json(live, "/api/workbench/strategies")["strategies"]
        assert (card["key"], card["state"]) == (
            task_id,
            "saved",
        )  # a policy of one's own stands too
        fallen = next(one["value"] for one in card["opened"] if one["name"] == "Max drawdown")
        assert fallen.lstrip("\u2212") == f"{abs(100 * body['result']['maximum_drawdown']):.0f}%"
        holds = [r for r in body["series"] if r["decision_mode"] == "HOLD"]
        assert len(holds) == body["execution_preview"]["hold_session_count"] > 0
        assert all(r["one_way_turnover"] == 0 for r in holds)
        selected = _json(
            live,
            f"/api/experiments/readback?task_id={task_id}&portfolio_session={holds[0]['session']}",
        )
        assert selected["position"]["session"] == holds[0]["session"]
        assert selected["metric_units"]["position.one_way_turnover"] == "portfolio fraction"
        exported = _json(
            live,
            f"/api/experiments/export?task_id={task_id}&portfolio_session={holds[0]['session']}",
        )
        assert _facts(json.loads(exported["json"])) == _facts(selected)
        assert "Portfolio development replay" in exported["html"]
        agent_read = json.loads(
            bridge.invoke(
                PortfolioResearchAgentRequest(
                    operation="EXPERIMENT_READBACK",
                    task_id=task_id,
                    portfolio_session=holds[0]["session"],
                )
            )
        )
        assert _facts(agent_read) == _facts(selected)
        assert (
            _json(
                live,
                "/api/experiments/run",
                method="POST",
                payload={"experiment_plan_hash": plan["plan_hash"]},
            )["status"]
            == "REUSED_EXACT"
        )
        assert len(live.session.task_control_registry.tasks()) == before + (
            1 if sent.get("task_id") else 0
        )
        bad = json.loads(json.dumps(draft["document"]))
        bad["portfolio"]["weight_rule"] = "mu.iv1"
        assert (
            _json(
                live, "/api/experiments/plan", method="POST", payload={"experiment_document": bad}
            )["status"]
            == "REFUSED"
        )
        prepared, _ = live.operations.experiments._prepare_portfolio(UUID(parent_id), candidate)

        def cancel_input_build(*args, **kwargs):
            raise TradabilityBuildCancelled()

        with monkeypatch.context() as patch:
            patch.setattr(HistoricalTradabilityBuilder, "build", cancel_input_build)
            with pytest.raises(PortfolioExperimentCancelled, match="market_preparation_cancelled"):
                prepared.executor.inputs(tmp_path / "unused-output")
        output = root / body["document"]["experiment"]["output_workspace"]
        store = PortfolioResearchArtifactStore(output)
        segment = store.load(
            category=SEGMENTS,
            content_hash=body["receipt"]["segments"][0],
            model=PortfolioReplaySegment,
            identity_field="segment_hash",
        )
        path = history.array_body_path(segment.lanes["executed"])
        content = path.read_bytes()
        try:
            path.write_bytes(content[:-1])
            refused_at_the_edges(live, task_id, body)
        finally:
            path.write_bytes(content)
        assert (root / "research-workspace.json").read_bytes() == manifest
    with _session(root) as live:
        again = _json(live, f"/api/experiments/readback?task_id={task_id}")
        assert _facts(again) == _facts(body)
        assert (
            _json(
                live,
                f"/api/experiments/export?task_id={task_id}&portfolio_session={holds[0]['session']}",
            )
            == exported
        )

    _exercise_authored_review(root, selected, tmp_path)


def _exercise_authored_review(root, selected, tmp_path):
    """Copy the completed book for isolated review QA; no additional numerical build."""
    from dataclasses import replace
    from types import SimpleNamespace
    from urllib.parse import urlencode
    from uuid import UUID

    from alphalattice.control.product_host.composition.saved_object_readback import carry_copy
    from alphalattice.investment.portfolio_strategy_lab.application.research_experiment import (
        SEGMENTS,
        PortfolioReplaySegment,
    )
    from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
        PortfolioResearchArtifactStore,
    )
    from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector
    from tests.alternative_evidence_desk.planted_corpus import _NOW
    from tests.alternative_evidence_desk.review_http_support import _Service, build_authority

    workspace = tmp_path / "authored-review"
    shutil.copytree(root, workspace, copy_function=keep_seed_links)
    carry_copy(root, workspace)
    original = read_research_workspace_manifest(workspace)
    manifest = ResearchWorkspaceManifest.research_only(original.workspace_id).with_bindings(
        experiment_inputs=original.experiment_inputs,
        data_update=original.data_update,
    )
    publish_research_workspace_manifest(workspace, manifest)
    authority = build_authority(
        tmp_path=tmp_path,
        report=SimpleNamespace(
            window_end_book=SimpleNamespace(
                positions=tuple(
                    SimpleNamespace(listing_id=v)
                    for v in selected["receipt"]["source"]["ordered_listing_ids"]
                )
            )
        ),
    )
    selector = selected["review_selector"]
    query = urlencode(selector)

    def boot(admitted):
        return LocalPortfolioWebSession.from_workspace(
            workspace,
            review_authority=admitted,
            clock=lambda: _NOW,
        )

    try:
        with boot(authority) as live:
            service = _Service(live, tmp_path)
            assert not live.operations.installed()
            section = service.get("/api/evidence-cro?" + query)
            subject = section["book"]["experiment_subject"]
            assert subject["experiment_receipt_hash"] == selected["receipt"]["receipt_hash"]
            assert subject["portfolio_session"] == selected["position"]["session"]
            assert subject["preceding_session"] == selected["preceding_position"]["session"]
            assert section["book"]["result_hash"] is None
            scope = service.review.resolve_book(
                BookSelector(
                    **{**selector, "experiment_task_id": UUID(selector["experiment_task_id"])}
                )
            )
            positions = {p.listing_id: p for p in scope.projection.positions}
            for i, listing in enumerate(selected["receipt"]["source"]["ordered_listing_ids"]):
                if listing in positions:
                    assert positions[listing].ending_weight == selected["position"]["weights"][i]
                    assert (
                        positions[listing].preceding_weight
                        == selected["preceding_position"]["weights"][i]
                    )
            before = len(service.registry.tasks())
            for wrong, refused in (
                (
                    {"experiment_receipt_hash": fixture_digest("wrong experiment receipt")},
                    "product_host.evidence_review_experiment_receipt_mismatch",
                ),
                ({"portfolio_session": "1900-01-01"}, "portfolio_research.session_outside_report"),
            ):
                status, body = service.request(
                    "/api/evidence-cro?" + urlencode({**selector, **wrong})
                )
                # Refused by name and worded with the way on.
                assert (status, body["failure_code"]) == (400, refused), body
                assert body["detail"] and body["next_action"], body
            # A result beside the study's book is refused in words, with the history to choose
            # one from.
            status, body = service.request(
                "/api/evidence-cro?"
                + urlencode({**selector, "result_hash": fixture_digest("wrong result")})
            )
            assert (status, body["status"], body["failure_code"]) == (
                200,
                "REFUSED",
                "product_host.evidence_review_selector_ambiguous",
            ), body
            assert len(service.registry.tasks()) == before
            assert service.post("/api/evidence-refresh", selector)["disposition"] == "ADMITTED"
            service.drain()
            assert service.post("/api/cro-review", selector)["disposition"] == "ADMITTED"
            service.drain()
            published = service.get("/api/evidence-cro?" + query)
            assert published["state"] == "REVIEW_PUBLISHED", published
            export_selector = {
                **selector,
                "review_publication_hash": published["review_publication_hash"],
            }
            exported = service.get("/api/evidence-cro/export?" + urlencode(export_selector))
            assert exported["review"]["dossier"]["experiment_subject"] == subject
            assert exported["portfolio"]["position"] == selected["position"]
            assert exported["evidence"]["verified_spans"]
            assert "Evidence &amp; CRO" in exported["html"]
            assert (
                service.agent(
                    PortfolioResearchAgentRequest(
                        operation="EVIDENCE_CRO_EXPORT", **export_selector
                    )
                )
                == exported
            )
            tasks = len(service.registry.tasks())
            calls = len(authority.review_actor.observed_deadlines)
            assert service.post("/api/cro-review", selector)["disposition"] == "REUSED_EXACT"
            assert (
                len(service.registry.tasks()),
                len(authority.review_actor.observed_deadlines),
            ) == (tasks, calls)
            output = workspace / selected["document"]["experiment"]["output_workspace"]
            store = PortfolioResearchArtifactStore(output)
            segment = store.load(
                category=SEGMENTS,
                content_hash=selected["receipt"]["segments"][0],
                model=PortfolioReplaySegment,
                identity_field="segment_hash",
            )
            path = history.array_body_path(segment.lanes["executed"])
            saved = path.read_bytes()
            try:
                path.write_bytes(saved[:-1])
                code, _ = service.request("/api/evidence-cro/export?" + urlencode(export_selector))
                assert code == 400
                assert len(service.registry.tasks()) == tasks
            finally:
                path.write_bytes(saved)
        from tests.researcher_methodology_surface.risk_web_support import (
            exercise_risk_report,
            exercise_risk_retry,
        )

        exercise_risk_report(workspace, selected["task_id"])
        exercise_risk_retry(workspace, selected["task_id"])
        from tests.researcher_methodology_surface.history_web_support import exercise_history

        exercise_history(workspace, selected["task_id"])
        with boot(replace(authority, model_authority_admitted=False, review_actor=None)) as live:
            service = _Service(live, tmp_path)
            tasks = len(service.registry.tasks())
            assert service.get("/api/evidence-cro?" + query)["state"] == "REVIEW_PUBLISHED"
            assert service.get("/api/evidence-cro/export?" + urlencode(export_selector)) == exported
            assert (
                service.post("/api/cro-review", selector)["disposition"]
                == "REFUSED_MODEL_AUTHORITY_NOT_ADMITTED"
            )
            assert len(service.registry.tasks()) == tasks
    finally:
        authority.evidence_runtime.close()


def _seal_foundation(case, live):
    _root, binding, task, decision, _document = case
    preview = _json(
        live,
        "/api/experiments/foundations/preview",
        method="POST",
        payload={
            "task_id": task,
            "curation_receipt_hash": decision,
            "research_input_id": binding.input_id,
            "input_binding_hash": binding.binding_hash,
        },
    )
    assert preview["status"] == "FOUNDATION_PREVIEWED", preview
    sealed = _json(
        live,
        "/api/experiments/foundations/seal",
        method="POST",
        payload={k: v for k, v in preview["next_requests"]["seal"].items() if k != "operation"},
    )
    assert sealed["status"] in {"FOUNDATION_SEALED", "REUSED_EXACT"}, sealed
    assert sealed["admission"] == preview["admission"]
    return sealed


def test_a_foundation_preview_is_sealed_after_a_restart_within_its_hour(alpha_case):
    """A foundation preview is sealed after a restart within its hour."""

    root, binding, task, decision, _document = alpha_case
    clock = [datetime.now(UTC)]

    def host() -> LocalPortfolioWebSession:
        return LocalPortfolioWebSession(
            workspace=root,
            workspace_manifest=read_research_workspace_manifest(root),
            resolver=_Resolver(_resolved()),
            clock=lambda: clock[0],
        )

    chosen = {
        "task_id": task,
        "curation_receipt_hash": decision,
        "research_input_id": binding.input_id,
        "input_binding_hash": binding.binding_hash,
    }
    with host() as live:
        preview = _json(live, "/api/experiments/foundations/preview", method="POST", payload=chosen)
    assert preview["status"] == "FOUNDATION_PREVIEWED", preview
    seal = {k: v for k, v in preview["next_requests"]["seal"].items() if k != "operation"}
    clock[0] += timedelta(minutes=61)
    with host() as live:
        refused = _json(live, "/api/experiments/foundations/seal", method="POST", payload=seal)
        assert refused["failure_code"] == "research_foundation.preview_required", refused
        assert refused["detail"].startswith("A Foundation is sealed from the exact preview")
        assert refused["next_requests"] == {
            "replan": {"operation": "EXPERIMENT_FOUNDATION_PREVIEW", **chosen}
        }
    clock[0] -= timedelta(minutes=2)
    with host() as live:
        sealed = _json(live, "/api/experiments/foundations/seal", method="POST", payload=seal)
        assert sealed["status"] in {"FOUNDATION_SEALED", "REUSED_EXACT"}, sealed
        assert sealed["admission"] == preview["admission"]


def _workspace_binding_holds(live: LocalPortfolioWebSession) -> set[str]:
    rows = history.held().read(
        "SELECT a.content_digest FROM live_ref r"
        " JOIN artifact a ON a.artifact_id = r.artifact_id"
        " JOIN definition_name d ON d.definition_id = a.type_id"
        " WHERE r.root_kind = 'workspace' AND r.root_id = ?"
        " AND d.family = 'artifact_type' AND d.name = ?",
        (live.session.task_control_registry.workspace_id, kept_inputs.BINDING),
    )
    return {row[0] for row in rows}


def test_foundation_seal_consumption_readback_and_refusals(alpha_case, monkeypatch):

    from alphalattice.investment.alpha_research.experiments.development_artifacts import (
        AlphaDevelopmentArtifactStore,
    )
    from alphalattice.investment.alpha_research.experiments.development_contracts import (
        AlphaNumericalDevelopmentScoreChunkRef,
    )
    from alphalattice.investment.alpha_research.experiments.development_execution import (
        AlphaExperimentExecutor,
    )

    root, binding, _task, _decision, _draft = alpha_case
    manifest = (root / "research-workspace.json").read_bytes()
    pointer_paths = tuple(
        p
        for p in root.rglob("*.json")
        if p.name in {"current.json", "pre-research-projection.json"}
    )
    pointers = {p: p.read_bytes() for p in pointer_paths}
    with _session(root) as live:
        count = len(live.session.task_control_registry.tasks())
        with monkeypatch.context() as m:
            m.setattr(
                AlphaExperimentExecutor,
                "execute",
                lambda *a, **kw: pytest.fail("seal must not train"),
            )
            sealed = _seal_foundation(alpha_case, live)
            again = _seal_foundation(alpha_case, live)
            assert again["status"] == "REUSED_EXACT"
        admission = sealed["admission"]
        identity = admission["admission_hash"]
        assert len(live.session.task_control_registry.tasks()) == count
        actor = AgentExecutionBinding(
            profile_id="scripted-curator",
            mode="fixture",
            profile_hash=fixture_digest("profile"),
            document_hash=fixture_digest("document"),
            response_protocol="research-experiment",
            response_protocol_hash=fixture_digest("response protocol"),
            concrete_schema_hash=fixture_digest("concrete schema"),
        )
        bridge = InstalledAgent(live.operations, agent_execution=actor)
        agent = json.loads(
            bridge.invoke(
                PortfolioResearchAgentRequest(
                    operation="EXPERIMENT_FOUNDATION_SEAL", foundation_admission_hash=identity
                )
            )
        )
        assert agent["admission"] == admission and agent["actor"]["actor_kind"] == "INSTALLED_AGENT"
        assert (
            len(
                tuple(
                    (
                        root
                        / "artifacts/factor-research/research-desk/foundation-confirmations"
                        / blake3_filename(identity)
                    ).glob("*.json")
                )
            )
            == 2
        )
        exported = _json(
            live, f"/api/experiments/foundations/export?foundation_admission_hash={identity}"
        )
        readback = _json(
            live, f"/api/experiments/foundations/readback?foundation_admission_hash={identity}"
        )
        assert _facts(json.loads(exported["json"])) == _facts(readback)
        assert (
            json.loads(
                bridge.invoke(
                    PortfolioResearchAgentRequest(
                        operation="EXPERIMENT_FOUNDATION_READBACK",
                        foundation_admission_hash=identity,
                    )
                )
            )
            == readback
        )
        draft = _json(
            live,
            "/api/experiments/foundations/draft",
            method="POST",
            payload={"foundation_admission_hash": identity},
        )
        assert draft["document"]["alpha"]["foundation_admission_hash"] == identity, draft
        assert draft["plan_request"] == {
            "operation": "EXPERIMENT_PLAN",
            "research_input_id": admission["input_id"],
            "input_binding_hash": admission["input_binding_hash"],
            "factor_task_id": admission["factor_task_id"],
            "curation_receipt_hash": admission["curation_receipt_hash"],
        }
        storage = _json(live, "/api/workspace/storage")
        # The workspace's data-layer holds protect both inputs named in the Foundation.
        retained_bindings = _workspace_binding_holds(live)
        assert binding.binding_hash in retained_bindings
        assert admission["factor_input_binding_hash"] in retained_bindings
        assert storage["status"] != "REFUSED", storage
        payload = _alpha_payload(alpha_case)
        reports = []
        programs = []
        for admitted in (False, True):
            request = deepcopy(payload)
            if admitted:
                request["experiment_document"]["alpha"]["foundation_admission_hash"] = identity
                # Foundation selection supplies provenance, not a copied parent Task id.
                request.pop("factor_task_id")
                request.pop("curation_receipt_hash")
            plan = _json(live, "/api/experiments/plan", method="POST", payload=request)
            assert plan["status"] == "PLANNED", plan
            programs.append(plan["program"]["program_hash"])
            sent = _json(
                live,
                "/api/experiments/run",
                method="POST",
                payload={"experiment_plan_hash": plan["plan_hash"]},
            )
            live.dispatcher.drain_for_tests()
            task_id = sent.get("task_id") or sent["publication_task_id"]
            report = _json(live, f"/api/experiments/readback?task_id={task_id}")
            assert report["status"] == "EXPERIMENT_PUBLISHED", report
            store = AlphaDevelopmentArtifactStore(
                root / report["document"]["experiment"]["output_workspace"] / "alpha-development"
            )
            reports.append(
                [
                    store.resolve_numerical_score_chunk(
                        AlphaNumericalDevelopmentScoreChunkRef.model_validate(v["score_chunk"])
                    ).to_pylist()
                    for v in report["fold_results"]
                ]
            )
        assert programs[0] != programs[1]
        assert reports[0] == reports[1]
        assert report["alpha_source"]["foundation_admission_hash"] == identity
        assert (
            _json(
                live,
                "/api/experiments/run",
                method="POST",
                payload={"experiment_plan_hash": plan["plan_hash"]},
            )["status"]
            == "REUSED_EXACT"
        )
        path = (
            root
            / "artifacts/factor-research/research-desk/foundation-admissions"
            / f"{blake3_filename(identity)}.json"
        )
        original = path.read_bytes()
        try:
            path.write_bytes(original.replace(b'"input_id":', b'"corrupted_input_id":', 1))
            assert (
                _json(
                    live,
                    f"/api/experiments/foundations/readback?foundation_admission_hash={identity}",
                )["status"]
                == "REFUSED"
            )
            assert (
                _json(live, "/api/experiments/plan", method="POST", payload=request)["status"]
                == "REFUSED"
            )
        finally:
            path.write_bytes(original)
        # the listing names each admission's standing. Under the installed curation
        # policy it is CURRENT and offers a draft; a policy no longer installed makes it
        # HISTORICAL by name, offering only its export, and a plan on it is refused.
        from alphalattice.foundation.factor_research.research_loop import decisions

        list_url = "/api/experiments/foundations"

        def listed() -> dict:
            return next(
                v
                for v in _json(live, list_url)["foundations"]
                if "admission" in v and v["admission"]["admission_hash"] == identity
            )

        current = listed()
        assert current["standing"] == "CURRENT" and "verification" not in current, current
        assert set(current["next_requests"]) == {"alpha-draft", "export"}
        # one bad source stays local to its item; no sealed graph is inferred from a gap.

        from alphalattice.control.task_control.registry import TaskNotFoundError

        bad_id = fixture_digest("unreadable saved study")
        bad_path = path.with_stem(blake3_filename(bad_id))
        bad_path.write_text("{", encoding="utf-8")
        try:
            collection = _json(live, list_url)
            assert collection["status"] == "AVAILABLE"
            assert len(collection["foundations"]) == 2
            assert listed() == current
            damaged = next(
                item
                for item in collection["foundations"]
                if item.get("foundation_admission_hash") == bad_id
            )
            assert damaged["status"] == "REFUSED"
            assert "admission" not in damaged and "verification" not in damaged
            assert damaged["next_requests"] == {"inputs": {"operation": "RESEARCH_INPUTS"}}
            original_read = Path.read_text

            def read_with_gap(path, *args, **kwargs):
                if path == bad_path:
                    raise FileNotFoundError(path)
                return original_read(path, *args, **kwargs)

            with monkeypatch.context() as m:
                m.setattr(Path, "read_text", read_with_gap)
                unavailable = _json(live, list_url)
                assert unavailable["status"] == "AVAILABLE" and listed() == current
                stopped = next(
                    row
                    for row in unavailable["foundations"]
                    if row.get("foundation_admission_hash") == bad_id
                )
                assert (
                    stopped["failure_code"] == "research_foundation.admission_artifact_unavailable"
                )
                assert stopped["next_requests"] == damaged["next_requests"]
            registry = live.session.task_control_registry
            original_task = registry.task
            missing_id = UUID(admission["factor_task_id"])

            def task_with_gap(task_id):
                if task_id == missing_id:
                    raise TaskNotFoundError(task_id)
                return original_task(task_id)

            with monkeypatch.context() as m:
                m.setattr(registry, "task", task_with_gap)
                collection = _json(live, list_url)
                assert collection["status"] == "AVAILABLE"
                missing = next(
                    item
                    for item in collection["foundations"]
                    if item.get("foundation_admission_hash") == identity
                )
                assert missing["status"] == "REFUSED"
                assert missing["failure_code"] == "task_control.task_not_found"
                assert missing["missing_factor_task_id"] == str(missing_id)
                assert str(missing_id) in missing["detail"]
                assert "verification" not in missing and "standing" not in missing
                assert missing["next_requests"]["factor"] == {
                    "operation": "EXPERIMENT_CONTROLS",
                    "experiment_kind": "factor.screening-development",
                    "research_input_id": admission["input_id"],
                    "input_binding_hash": admission["input_binding_hash"],
                }
                missing |= error_projection(missing)
                for door in ("readback", "export"):
                    assert (
                        _json(
                            live,
                            f"/api/experiments/foundations/{door}?foundation_admission_hash={identity}",
                        )
                        == missing
                    )
                before_controls = len(registry.tasks())
                controls = live.operations.execute(Request(**missing["next_requests"]["factor"]))
                assert controls["status"] != "REFUSED"
                assert len(registry.tasks()) == before_controls
        finally:
            bad_path.unlink()
        # The Factor study answers from its kept full check (EV2); the Foundation's own
        # policy check names the uninstalled policy.
        not_installed = "factor_research.review_decision_policy_not_installed"
        with monkeypatch.context() as m:
            m.setattr(
                decisions,
                "factor_research_decision_policy_hash",
                lambda *_a, **_k: fixture_digest("new Factor decision policy"),
            )
            historical = listed()
            assert historical["standing"] == "HISTORICAL", historical
            assert historical["standing_code"] == not_installed
            assert historical["verification"] == "RECORDED_GRAPH_NOT_CURRENT_POLICY_ADMISSION"
            assert set(historical["next_requests"]) == {"export"}
            refused = _json(live, "/api/experiments/plan", method="POST", payload=request)
            assert refused["status"] == "REFUSED", refused
            assert refused["failure_code"] == not_installed
        wrong = deepcopy(request)
        wrong["experiment_document"]["alpha"]["ordered_feature_ids"] = ["unknown-factor"]
        assert (
            _json(live, "/api/experiments/plan", method="POST", payload=wrong)["status"]
            == "REFUSED"
        )
    with _session(root) as restarted:
        assert (
            _json(
                restarted,
                f"/api/experiments/foundations/export?foundation_admission_hash={identity}",
            )
            == exported
        )
        again = _json(restarted, f"/api/experiments/readback?task_id={task_id}")
        assert _facts(again) == _facts(report)
        assert any(
            v["admission"]["admission_hash"] == identity
            for v in _json(restarted, "/api/experiments/foundations")["foundations"]
        )
    assert (root / "research-workspace.json").read_bytes() == manifest
    assert all(p.read_bytes() == content for p, content in pointers.items())


def test_experiment_collection_keeps_readable_tasks_beside_an_invalid_saved_plan(alpha_case):

    from alphalattice.control.task_control.contracts import (
        ResearchGoal,
        ResearchPlan,
        TaskInputEnvelope,
    )

    root, _binding, factor_task, _decision, _draft = alpha_case
    with _session(root) as live:
        registry = live.session.task_control_registry
        original = registry.task(UUID(factor_task))
        envelope = TaskInputEnvelope.create(
            task_kind=original.task_kind,
            input_schema_id=original.input.input_schema_id,
            payload={"actor": original.input.payload["actor"]},
        )
        goal = ResearchGoal.create(
            goal_kind=original.goal.goal_kind,
            input_hash=envelope.input_hash,
            deliverable_kind=original.goal.deliverable_kind,
            summary=original.goal.summary,
            attributes=original.goal.attributes,
        )
        plan = ResearchPlan.create(
            goal_hash=goal.goal_hash,
            workflow_definition_hash=original.plan.workflow_definition_hash,
            verifier_catalog_hash=original.plan.verifier_catalog_hash,
            work_items=original.plan.work_items,
        )
        admitted = registry.admit(
            input_envelope=envelope, goal=goal, plan=plan, observed_at=datetime.now(UTC)
        )
        answer = live.operations.execute(Request(operation="EXPERIMENTS"))
        assert answer["status"] == "AVAILABLE"
        assert any(row["task_id"] == factor_task for row in answer["experiments"])
        assert len(answer["refusals"]) == 1
        refused = answer["refusals"][0]
        assert refused["task_id"] == str(admitted.record.task_id)
        assert refused["failure_code"].startswith("research_experiment.refused:")
        assert refused["next_requests"]["task"] == {
            "operation": "TASK_RECOVERY",
            "task_id": str(admitted.record.task_id),
        }


def test_pending_task_damage_keeps_curation_for_a_readable_factor_study(inputs, published):
    """unreadable peers do not hide curation owned by a readable Factor study."""

    factor_task, _report, _export = published
    with _session(inputs) as live:
        before = _json(live, "/api/decisions")
        (curation,) = [
            row
            for row in before["decisions"]
            if row["kind"] == "CURATION" and row["task_id"] == factor_task
        ]
        registry = live.session.task_control_registry
        factor = registry.task(UUID(factor_task))
        peer = registry.admit(
            input_envelope=factor.input,
            goal=factor.goal,
            plan=factor.plan,
            observed_at=datetime.now(UTC),
        ).record
        peer, _command = registry.request_cancel(
            task_id=peer.task_id,
            expected_task_hash=peer.record_hash,
            observed_at=datetime.now(UTC),
        )
        with task_log() as connection:
            connection.execute(
                "UPDATE task SET record_json = '\"damaged\"' WHERE task_id = ?",
                [str(peer.task_id)],
            )
        answer = _json(live, "/api/decisions")
        assert [row for row in answer["decisions"] if row["kind"] == "CURATION"] == [curation]
        (refusal,) = answer["refusals"]
        assert refusal["task_id"] == str(peer.task_id)
        assert refusal["failure_code"] == "task_control.database_authority_unreadable"
        offered = curation["next_requests"]["curation"]
        assert offered == {"operation": "EXPERIMENT_CURATION", "task_id": factor_task}
        choices = _json(live, f"/api/experiments/curation?task_id={offered['task_id']}")
        assert choices["status"] == "AVAILABLE"
        assert choices["receipt_hash"] == _report["receipt"]["receipt_hash"]
        assert choices["choices"]
        assert choices["next_requests"]["curate"] == {
            "operation": "EXPERIMENT_CURATE",
            "task_id": factor_task,
            "experiment_curation": {"expected_receipt_hash": choices["receipt_hash"]},
        }


# An exploration samples at least the hundred names an Alpha study ranks in a session.
@pytest.mark.parametrize("input_seed", ["sufficient"], indirect=True)
def test_pending_task_damage_withholds_absence_based_preview_and_promotion_offers(
    sampled_alpha_case,
):
    """a real completed exploration and runnable preview need complete Task authority."""

    alpha_case, sampled = sampled_alpha_case
    root, _binding, factor_task, _decision, _draft = alpha_case
    sent = {"task_id": sampled["task_id"]}
    with _session(root) as live:
        preview = _json(
            live,
            "/api/experiments/plan",
            method="POST",
            payload=_alpha_payload(alpha_case, parameters={"family": "ridge", "alpha": 2.0}),
        )
        assert preview["status"] == "PLANNED", preview
        before = _json(live, "/api/decisions")
        assert any(
            row["kind"] == "PROMOTION" and row["task_id"] == sent["task_id"]
            for row in before["decisions"]
        ), before
        assert any(
            row["kind"] == "PLAN_PREVIEW" and row["plan_hash"] == preview["plan_hash"]
            for row in before["decisions"]
        ), before

        # Task Control admits and cancels a real contract; only its saved canonical bytes
        # are damaged. No queued-head corruption or substituted owner answer is involved.
        registry = live.session.task_control_registry
        factor = registry.task(UUID(factor_task))
        peer = registry.admit(
            input_envelope=factor.input,
            goal=factor.goal,
            plan=factor.plan,
            observed_at=datetime.now(UTC),
        ).record
        peer, _command = registry.request_cancel(
            task_id=peer.task_id,
            expected_task_hash=peer.record_hash,
            observed_at=datetime.now(UTC),
        )
        with task_log() as connection:
            connection.execute(
                "UPDATE task SET record_json = '\"damaged\"' WHERE task_id = ?",
                [str(peer.task_id)],
            )
            stored_before = connection.execute(
                "SELECT task_id, record_json FROM workspace_task ORDER BY admission_sequence"
            ).fetchall()

        answer = _json(live, "/api/decisions")
        assert not {"PROMOTION", "PLAN_PREVIEW"}.intersection(
            row["kind"] for row in answer["decisions"]
        ), answer
        (refusal,) = answer["refusals"]
        assert refusal["task_id"] == str(peer.task_id)
        assert refusal["failure_code"] == "task_control.database_authority_unreadable"
        assert refusal["next_requests"] == {
            "workspace": {"operation": "WORKSPACE_SHOW"},
            "backups": {"operation": "WORKSPACE_BACKUPS"},
        }
        assert any(
            row["kind"] == "TASK_RECORD_UNREADABLE" and row["task_id"] == str(peer.task_id)
            for row in answer["decisions"]
        )
        studies = _json(live, "/api/experiments")
        assert {factor_task, sent["task_id"]}.issubset(
            row["task_id"] for row in studies["experiments"]
        )
        with task_log() as connection:
            assert (
                connection.execute(
                    "SELECT task_id, record_json FROM workspace_task ORDER BY admission_sequence"
                ).fetchall()
                == stored_before
            )


DECLARED_MODELS = [
    ("capability-1", {"family": "ridge", "alpha": 1.0}),
    ("capability-1", {"family": "lasso", "alpha_max_multiplier": 0.1}),
    ("capability-1", {"family": "elastic_net", "alpha_max_multiplier": 0.1, "l1_ratio": 0.5}),
    ("capability-2", _lightgbm_parameters()),  # the main product's model, at its G6 point
]


def _plan_declared_model(live, alpha_case, handle, parameters):
    """One declared model's handoff controls and PLAN preview, with no fit: the page names both
    installed models and shows this capability's parameters, the PLAN resolves its adapter and
    admits no Task, and the installed Agent plans the same."""
    _root, binding, factor_task, decision, _original = alpha_case
    payload = _alpha_payload(alpha_case, parameters, handle)
    expected_adapter = {
        "capability-1": "regularized_linear",
        "capability-2": "dynamic_panel_lightgbm",
    }[handle]
    count = len(live.session.task_control_registry.tasks())
    # The controls a page reads (the handoff preview's authoring options)
    # name both installed models and show this capability's parameters;
    # the PLAN preview names the one this declaration resolved to.
    handoff = _json(
        live,
        "/api/experiments/handoff",
        method="POST",
        payload={
            "task_id": factor_task,
            "curation_receipt_hash": decision,
            "research_input_id": binding.input_id,
            "input_binding_hash": binding.binding_hash,
            "experiment_document": payload["experiment_document"],
        },
    )
    assert handoff["status"] == "INPUT_COMPILER_PREFLIGHT_PASSED", handoff
    controls = handoff["authoring_options"]["controls"]
    capability_control = next(
        c for c in controls if c["path"] == ["alpha", "model_capability_handle"]
    )
    assert [o["label"] for o in capability_control["options"]] == [
        "regularized_linear",
        "dynamic_panel_lightgbm",
    ]
    document = payload["experiment_document"]

    def _stated(path):
        value = document
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        return value

    shown = {
        c["path"][-1]
        for c in controls
        if c["path"][:2] == ["alpha", "model_parameters"]
        and all(_stated(cond["path"]) in cond["values"] for cond in c.get("when", []))
    }
    assert shown == set(parameters), (shown, set(parameters))
    plan = _json(live, "/api/experiments/plan", method="POST", payload=payload)
    assert plan["status"] == "PLANNED", plan
    assert plan["numerical_call_count"] == 0
    assert plan["execution_preview"]["model_adapter_id"] == expected_adapter
    assert plan["execution_preview"]["fit_protocol"] == "DIRECT_FIT"
    assert plan["execution_preview"]["model_parameters"] == parameters
    assert len(live.session.task_control_registry.tasks()) == count
    bridge = InstalledAgent(live.operations)
    assert (
        json.loads(
            bridge.invoke(
                PortfolioResearchAgentRequest(
                    operation="EXPERIMENT_PLAN",
                    **payload,
                )
            )
        )
        == plan
    )
    return payload, plan, count


@pytest.mark.skipif(
    sys.platform != "darwin", reason="only a Mac starts the Host again for its OpenMP folder"
)
@pytest.mark.proves("product_host.a_foreground_launch_trains_lightgbm")
def test_a_foreground_launch_trains_and_publishes_a_lightgbm_study(
    alpha_seed, alpha_case, tmp_path
):
    """The Host a person's own command starts in the foreground fits every fold with LightGBM.

    The installed-wheel check gives the documented command as `ALPHALATTICE_TEST_LAUNCH`."""
    root, binding, factor_task, decision, _original = alpha_case
    entry = "alphalattice.control.product_host.composition.entry"
    launch = json.loads(os.environ.get("ALPHALATTICE_TEST_LAUNCH") or "null")
    launch = launch or [sys.executable, "-m", entry]
    restore_seed(alpha_seed[0], served_root(root))
    data = {"ALPHALATTICE_DATA_ROOT": str(served_root(root))}
    # A new workspace installs no strategy; the seed's manifest names one whose files it lacks.
    manifest = read_research_workspace_manifest(root)
    alone = ResearchWorkspaceManifest.create(
        workspace_id=manifest.workspace_id,
        default_strategy_package_id=None,
        default_score_source_mode=None,
        strategy_artifacts=(),
        strategy_installation="NOT_INSTALLED",
        experiment_inputs=manifest.experiment_inputs,
        data_root=data["ALPHALATTICE_DATA_ROOT"],
    )
    (root / "research-workspace.json").write_text(alone.model_dump_json(), encoding="utf-8")
    history.close_history()  # the seed's, which this process may hold
    with history.own_root(served_root(root)):  # its log last saw the seed's own folder
        history.open_history(manifest.workspace_id, "study", root)
        history.release_history()
    light = _lightgbm_parameters() | {"num_leaves": 7, "max_depth": 3, "fixed_iterations": 5}
    declaration = tmp_path / "study.json"
    declaration.write_text(
        json.dumps(_alpha_payload(alpha_case, light, "capability-2")["experiment_document"]),
        encoding="utf-8",
    )

    def study(*words: str) -> dict:
        done = spawn.run(
            [*launch, "--workspace", str(root), "--view", "full", "study", *words],
            cwd=root.parent,
            env=os.environ | data | {"PYTHONPATH": ""},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=600,
        )
        answer = json.loads(done.stdout)
        assert done.returncode == 0, answer
        return answer["data"]

    def train() -> None:
        source = ("--factor-study", factor_task, "--receipt", decision, "--file", str(declaration))
        bound = ("--binding", binding.binding_hash, "--input", binding.input_id)
        plan = study("plan", *source, *bound)
        assert plan["execution_preview"]["model_adapter_id"] == "dynamic_panel_lightgbm", plan
        ran = study("run", "--plan", plan["plan_hash"], "--wait")
        body = study("show", ran["task_id"])
        assert body["status"] == "EXPERIMENT_PUBLISHED", body
        assert body["result"]["fit_call_count"] == plan["execution_preview"]["fold_count"] > 0

    served = wheel_smoke.smoke(
        launch,
        cwd=root.parent,
        install_environment=data,
        launch_workspace=str(root),
        while_serving=train,
    )
    assert served["host_stop_exit"] == 0


@pytest.mark.parametrize(
    ("handle", "parameters"), DECLARED_MODELS, ids=["ridge", "lasso", "elastic-net", "lightgbm"]
)
def test_alpha_declared_model_runs_reopens_and_reuses_existing_owners(
    alpha_case, handle, parameters
):
    root, binding, factor_task, decision, _original = alpha_case
    manifest = (root / "research-workspace.json").read_bytes()
    with _session(root) as live:
        payload, plan, count = _plan_declared_model(live, alpha_case, handle, parameters)
        if (handle, parameters) != DECLARED_MODELS[-1]:
            # Every family is planned above with no fit. The run, reopen and reuse below is one
            # path for every family, so it runs once, with the product's model. The other fits
            # are proved at their adapter owner, test_model_adapter_boundary.py (alpha_research):
            # test_regularized_linear_adapter_preserves_numerical_owner.
            return
        sent = _json(
            live,
            "/api/experiments/run",
            method="POST",
            payload={"experiment_plan_hash": plan["plan_hash"]},
        )
        task_id = sent["task_id"] or sent.get("publication_task_id")
        assert task_id, sent
        if sent["task_id"] is None:
            # Another consumer of the shared fixture may already have executed
            # this exact model. Reuse must not invent a duplicate Task or a fit.
            assert sent["status"] == "REUSED_EXACT" and sent["numerical_call_count"] == 0
        live.dispatcher.drain_for_tests()
        body = _json(live, f"/api/experiments/readback?task_id={task_id}")
        assert body["status"] == "EXPERIMENT_PUBLISHED", body
        assert body["document"]["alpha"]["model_parameters"] == parameters
        assert body["alpha_source"]["factor_task_id"] == factor_task
        assert body["alpha_source"]["curation_receipt_hash"] == decision
        assert body["result"]["fit_call_count"] == plan["execution_preview"]["fold_count"]
        assert len(body["fold_results"]) == plan["execution_preview"]["fold_count"]
        assert body["evidence"]["numerical_call_count"] == 0  # This is verified readback.
        # The study's own row holds its reading, from the rank ICs its folds sealed.
        trials = _json(live, "/api/experience")["trials"]
        (measures,) = [
            {
                json.loads(m["dims"]).get("sessions", m["metric"]): (m["value"], m["dims"])
                for m in row["measures"]
            }
            for row in trials
            if row["prediction"] != "NOT_MEASURED"
        ]
        assert measures["ic_mean"][0] == body["result"]["candidates"][0]["mean_rank_ic"]
        assert measures["scored"][0] == len(body["evidence"]["formation_sessions"])
        assert json.loads(measures["ic_mean"][1])["horizon_sessions"] == 1
        assert (
            sum(
                body["result"][key]
                for key in (
                    "fit_call_count",
                    "predict_call_count",
                    "metric_call_count",
                )
            )
            == plan["execution_preview"]["expected_numerical_calls"]
        )
        exported = _json(live, f"/api/experiments/export?task_id={task_id}")
        assert "Alpha development evidence" in exported["html"]
        assert _facts(json.loads(exported["json"])) == _facts(body)
        child = body["receipt"]["child_lineage"][0]["numerical_result_hash"]
        folder = root / body["document"]["experiment"]["output_workspace"]
        paths = list(folder.rglob(f"{blake3_filename(child)}.json"))
        assert len(paths) == 1
        original = paths[0].read_bytes()
        try:
            paths[0].write_bytes(b"{}")
            count += bool(refused_at_the_edges(live, task_id, body))  # the scrub's Task
        finally:
            paths[0].write_bytes(original)
        again = _json(live, f"/api/experiments/readback?task_id={task_id}")
        assert _facts(again) == _facts(body)
        reused = _json(
            live,
            "/api/experiments/run",
            method="POST",
            payload={"experiment_plan_hash": plan["plan_hash"]},
        )
        assert reused["status"] == "REUSED_EXACT" and reused["task_id"] is None
        assert len(live.session.task_control_registry.tasks()) == count + bool(sent["task_id"])
        assert (root / "research-workspace.json").read_bytes() == manifest
        draft = _json(
            live,
            "/api/experiments/draft",
            method="POST",
            payload={
                "task_id": task_id,
                "input_binding_hash": binding.binding_hash,
            },
        )
        assert draft["status"] == "DRAFT_READY", draft
        assert draft["document"] == body["document"]
        copied = _json(
            live,
            "/api/experiments/plan",
            method="POST",
            payload={
                **payload,
                "experiment_document": draft["document"],
                "origin_task_id": task_id,
            },
        )
        assert copied["status"] == "PLANNED", copied
        assert copied["program"] == plan["program"]
        assert (
            _json(
                live,
                "/api/experiments/run",
                method="POST",
                payload={
                    "experiment_plan_hash": copied["plan_hash"],
                },
            )["status"]
            == "REUSED_EXACT"
        )
    with _session(root) as restarted:
        again = _json(restarted, f"/api/experiments/readback?task_id={task_id}")
        assert _facts(again) == _facts(body)
        assert _json(restarted, f"/api/experiments/export?task_id={task_id}") == exported
        assert (
            _json(
                restarted, "/api/experiments/replay", method="POST", payload={"task_id": task_id}
            )["numerical_call_count"]
            == 0
        )


def test_alpha_refuses_invalid_authority_and_work_before_admitting_a_task(alpha_case, monkeypatch):

    from alphalattice.investment.alpha_research.experiments.development_execution import (
        AlphaExperimentExecutor,
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("preview/refusal must not enter execution")

    monkeypatch.setattr(AlphaExperimentExecutor, "execute", forbidden)
    original = _alpha_payload(alpha_case)
    invalid = []
    for field in ("factor_task_id", "curation_receipt_hash"):
        payload = deepcopy(original)
        del payload[field]
        invalid.append(payload)
    payload = deepcopy(original)
    payload["curation_receipt_hash"] = fixture_digest("unknown curation receipt")
    invalid.append(payload)
    for field, value in (
        ("ordered_feature_ids", ["NOT_IN_THE_FACTOR_DECISION"]),
        ("model_parameters", {"family": "ridge", "alpha": -1}),
        ("model_parameters", {"family": "not_installed"}),
    ):
        payload = deepcopy(original)
        payload["experiment_document"]["alpha"][field] = value
        invalid.append(payload)
    # The LightGBM capability refuses at PLAN too: linear parameters routed to
    # it, a quoted count, a value outside the installed bounds, a policy
    # whose tuning partition this development split does not state, and a
    # policy written as a YAML list or mapping (a typed refusal, not a 500).
    lightgbm = _lightgbm_parameters()
    for value in (
        {"family": "ridge", "alpha": 1.0},
        {**lightgbm, "num_leaves": "31"},
        {**lightgbm, "learning_rate": 0.9},
        {**lightgbm, "training_policy": "L2_EARLY_STOPPING", "fixed_iterations": None},
        {**lightgbm, "training_policy": ["FIXED_ITERATION"]},
        {**lightgbm, "training_policy": {"policy": "FIXED_ITERATION"}},
    ):
        payload = deepcopy(original)
        payload["experiment_document"]["alpha"]["model_capability_handle"] = "capability-2"
        payload["experiment_document"]["alpha"]["model_parameters"] = value
        invalid.append(payload)
    payload = deepcopy(original)
    payload["experiment_document"]["experiment"]["budget"]["maximum_numerical_calls"] = 1
    invalid.append(payload)
    with _session(alpha_case[0]) as live:
        count = len(live.session.task_control_registry.tasks())
        results = []
        for payload in invalid:
            result = _json(live, "/api/experiments/plan", method="POST", payload=payload)
            assert result["status"] == "REFUSED", result
            assert len(live.session.task_control_registry.tasks()) == count
            results.append(result)
        assert "work_budget_exceeded" in result["failure_code"]
        # The two policy-kind declarations are refused by the model admission,
        # as a named code the page can show, not as a server error.
        for result in results[-3:-1]:
            assert "authoring_model_recipe_not_admissible" in result["failure_code"], result


def _inline(target, arguments, *, cancelled=None):  # type: ignore[no-untyped-def]
    """The worker's call run in this process, so a fold-boundary hook patched here runs (W10).

    The Host's behaviour these tests check (reuse in flight, cancellation, recovery) does not
    depend on where the fit runs; the worker's own call, cancellation relay and death are
    tested in `tests/integration/task_control/test_task_child.py`.
    """
    import importlib

    module_name, _, name = target.partition(":")
    function = getattr(importlib.import_module(module_name), name)
    return function(**arguments, cancelled=cancelled or (lambda: False))


def test_alpha_cancel_keeps_complete_children_and_explicit_retry_reuses_them(
    alpha_case, monkeypatch
):
    from alphalattice.control.product_host.research_authoring import factor_handoff
    from alphalattice.investment.alpha_research.experiments.development_execution import (
        _FoldCancellation,
    )

    monkeypatch.setattr(factor_handoff, "run_in_child", _inline)
    observed = []
    original = _FoldCancellation.record_candidate_fold
    with _session(alpha_case[0]) as live:

        def cancel(self, **facts):
            observed.append(facts)
            if len(observed) == 1:
                current = next(
                    t
                    for t in live.session.task_control_registry.tasks()
                    if t.lifecycle.value == "RUNNING"
                )
                reused = _json(
                    live,
                    "/api/experiments/run",
                    method="POST",
                    payload={
                        "experiment_plan_hash": plan["plan_hash"],
                    },
                )
                assert reused["status"] == "REUSED_IN_FLIGHT", reused
                assert reused["task_id"] == str(current.task_id)
                refs = current.input.payload["plan"]
                bound_inputs = {
                    refs["binding"]["binding_hash"],
                    refs["alpha_source"]["factor_binding"]["binding_hash"],
                }
                assert len(bound_inputs) == 2
                assert bound_inputs <= _workspace_binding_holds(live)
                assert _json(
                    live,
                    "/api/cancel",
                    method="POST",
                    payload={
                        "task_id": str(current.task_id),
                    },
                )
            original(self, **facts)

        monkeypatch.setattr(_FoldCancellation, "record_candidate_fold", cancel)
        plan = _json(
            live,
            "/api/experiments/plan",
            method="POST",
            payload=_alpha_payload(alpha_case, {"family": "ridge", "alpha": 2.0}),
        )
        assert plan["status"] == "PLANNED", plan
        sent = _json(
            live,
            "/api/experiments/run",
            method="POST",
            payload={
                "experiment_plan_hash": plan["plan_hash"],
            },
        )
        live.dispatcher.drain_for_tests()
        stopped = _json(live, f"/api/experiments/readback?task_id={sent['task_id']}")
        assert stopped["status"] == "CANCELLED", stopped
        assert len(observed) == 1 and observed[0]["fit_calls"] == 1
        monkeypatch.setattr(_FoldCancellation, "record_candidate_fold", original)
        retry = _json(
            live,
            "/api/experiments/run",
            method="POST",
            payload={
                "experiment_plan_hash": plan["plan_hash"],
            },
        )
        assert retry["task_id"] and retry["task_id"] != sent["task_id"], retry
        live.dispatcher.drain_for_tests()
        body = _json(live, f"/api/experiments/readback?task_id={retry['task_id']}")
        assert body["status"] == "EXPERIMENT_PUBLISHED", body
        assert body["result"]["fit_call_count"] == plan["execution_preview"]["fold_count"] - 1


_STOPPED_ALPHA = r"""
import json, sys, threading
from pathlib import Path
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_workspace import (
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.research_experiments import (
    ResearchExperimentApplication, STAGES,
)
from alphalattice.investment.alpha_research.experiments.development_execution import (
    _FoldCancellation,
)
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.local_web_support import _Resolver, _resolved
import alphalattice.control.product_host.research_authoring.factor_handoff as handoff
from tests.integration.product_host.test_local_web_factor_experiments import _inline
# The fit runs in this process, so the fold boundary below pauses it where the test kills it.
handoff.run_in_child = _inline
root, payload, marker = map(Path, sys.argv[1:4])
boundary = sys.argv[4]
if sys.argv[5] == 'prose':
    # The rule before SH: the Task's contract hash bound its schema's prose too.
    import alphalattice.control.product_host.composition.research_experiments as composed
    composed.schema_structure = lambda model: model.model_json_schema()
def pause(task_id):
    marker.write_text(json.dumps({'task_id': str(task_id)}), encoding='utf-8')
    print('TEST_BOUNDARY', flush=True)
    threading.Event().wait()
original = ResearchExperimentApplication.execute_stage
def stage(self, **kwargs):
    result = original(self, **kwargs)
    if (boundary == 'complete_evidence' and kwargs['work_item'].stage_id == STAGES[0]
            and result.failure_code is None):
        pause(kwargs['task'].task_id)
    return result
ResearchExperimentApplication.execute_stage = stage
original_fold = _FoldCancellation.record_candidate_fold
def fold(self, **facts):
    original_fold(self, **facts)
    if boundary == 'completed_fold' and facts['fold_index'] == 1:
        task = next(t for t in live.session.task_control_registry.tasks()
                    if t.lifecycle.value == 'RUNNING')
        pause(task.task_id)
_FoldCancellation.record_candidate_fold = fold
with LocalPortfolioWebSession(workspace=root,
        workspace_manifest=read_research_workspace_manifest(root),
        resolver=_Resolver(_resolved())) as live:
    plan = _json(live, '/api/experiments/plan', method='POST',
                 payload=json.loads(payload.read_text(encoding='utf-8')))
    assert plan['status'] == 'PLANNED', plan
    sent = _json(live, '/api/experiments/run', method='POST',
                 payload={'experiment_plan_hash': plan['plan_hash']})
    assert sent['task_id'], sent
    threading.Event().wait()
"""


def _stop_alpha(root: Path, tmp_path: Path, request: dict, boundary: str, rule: str) -> str:
    """Run one Alpha study in a process killed at ``boundary``; the stopped Task's id.

    ``rule`` is the schema hash rule its Task's compatibility is computed under: the
    installed one (``structure``) or the one before SH (``prose``).
    """
    marker = tmp_path / "boundary.json"
    payload = tmp_path / "request.json"
    payload.write_text(json.dumps(request), encoding="utf-8")
    # The child is the root's one Host while it runs: this process lets go of the root it
    # holds (a seed test's history), and its next session takes it back.
    history.close_history()
    with spawn.InteractiveSession(timeout=240, stop_scope="tree") as session:
        process = session.start(
            [
                sys.executable,
                "-c",
                _STOPPED_ALPHA,
                str(root),
                str(payload),
                str(marker),
                boundary,
                rule,
            ],
            cwd=Path(__file__).resolve().parents[3],
            # The interrupted run computes on one BLAS thread and the recovery on two: a sealed
            # fold must be reused as sealed, whatever thread count or host resumes it (OpenBLAS
            # splits a long dot product by thread count, so a recomputed metric differs).
            env={
                **os.environ,
                "PYTHONPATH": "src",
                "ALPHALATTICE_NETWORK_DISABLED": "1",
                "OPENBLAS_NUM_THREADS": "1",
            },
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        try:
            if not _wait_for_boundary(process, marker, 180):
                process.terminate()
                pytest.fail(f"Alpha did not reach {boundary}: {process.communicate(timeout=15)!r}")
            task_id = json.loads(marker.read_text(encoding="utf-8"))["task_id"]
            crash(process)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=15)
    return str(task_id)


@pytest.mark.parametrize("boundary", ["completed_fold", "complete_evidence"])
def test_alpha_process_recovery_keeps_task_and_reuses_sealed_work(
    alpha_case, tmp_path, monkeypatch, boundary
):
    root = alpha_case[0]
    admission_hash = None
    if boundary == "complete_evidence":
        with _session(root) as live:
            admission_hash = _seal_foundation(alpha_case, live)["admission"]["admission_hash"]
    request = _alpha_payload(
        alpha_case, {"family": "ridge", "alpha": 3.0 if boundary == "completed_fold" else 4.0}
    )
    if admission_hash is not None:
        request["experiment_document"]["alpha"]["foundation_admission_hash"] = admission_hash
    task_id = _stop_alpha(root, tmp_path, request, boundary, "structure")
    from alphalattice.investment.alpha_research.experiments.development_execution import (
        AlphaExperimentExecutor,
    )

    if boundary == "complete_evidence":

        def forbidden(*args, **kwargs):
            raise AssertionError("complete evidence must not train again")

        monkeypatch.setattr(AlphaExperimentExecutor, "execute", forbidden)
    with threadpool_limits(limits=2, user_api="blas"), _session(root) as live:
        assert task_id in {str(t) for t in live.resumed_task_ids}
        live.dispatcher.drain_for_tests()
        body = _json(live, f"/api/experiments/readback?task_id={task_id}")
        assert body["status"] == "EXPERIMENT_PUBLISHED", body
        folds = body["execution_preview"]["fold_count"]
        assert body["result"]["fit_call_count"] == folds - (
            2 if boundary == "completed_fold" else 0
        )
        assert (
            sum(r["task_id"] == task_id for r in _json(live, "/api/experiments")["experiments"])
            == 1
        )


def test_a_study_stopped_under_the_old_schema_rule_is_refused_by_name_and_planned_again(
    alpha_case, tmp_path
):
    """A study stopped under the old schema rule is refused by name and planned again."""

    root = alpha_case[0]
    request = _alpha_payload(alpha_case, {"family": "ridge", "alpha": 6.0})
    task_id = _stop_alpha(root, tmp_path, request, "completed_fold", "prose")
    with _session(root) as live:
        assert task_id not in {str(t) for t in live.resumed_task_ids}
        refused = _json(live, "/api/recover", method="POST", payload={"task_id": task_id})
        assert refused["status"] == "REFUSED", refused
        assert refused["disposition"] == "REFUSED_CHANGED_SINCE_ADMISSION"
        assert refused["failure_code"] == "task_control.execution_compatibility_changed"
        assert refused["lifecycle"] == "RECOVERY_REQUIRED"
        cancel = refused["next_requests"]["cancel"]
        assert cancel["operation"] == "CANCEL" and cancel["task_id"] == task_id
        _json(
            live,
            "/api/cancel",
            method="POST",
            payload={key: value for key, value in cancel.items() if key != "operation"},
        )
        live.dispatcher.drain_for_tests()
        plan = _json(live, "/api/experiments/plan", method="POST", payload=request)
        assert plan["status"] == "PLANNED", plan
        again = _json(
            live,
            "/api/experiments/run",
            method="POST",
            payload={"experiment_plan_hash": plan["plan_hash"]},
        )
        assert again["task_id"] and again["task_id"] != task_id, again
        live.dispatcher.drain_for_tests()
        body = _json(live, f"/api/experiments/readback?task_id={again['task_id']}")
        assert body["status"] == "EXPERIMENT_PUBLISHED", body
        folds = body["execution_preview"]["fold_count"]
        assert body["result"]["fit_call_count"] == folds - 2


def test_bound_input_runs_reopens_and_replays_the_real_factor_owner(
    inputs: Path, published
) -> None:
    task_id, report, exported = published
    # The declaration's selection leads; the context it was screened in is its denominator
    # .
    assert report["declared_selection"] == {
        "selected_factor_ids": report["receipt"]["input_binding"]["selected_factor_ids"],
        "screened_factor_count": len(report["result"]["program"]["factor_ids"]),
    }
    assert list(report).index("declared_selection") < list(report).index("result")
    with _session(inputs) as reopened:
        again = _json(reopened, f"/api/experiments/readback?task_id={task_id}")
        assert _facts(again) == _facts(report)
        assert _json(reopened, f"/api/experiments/export?task_id={task_id}") == exported
        replay = _json(
            reopened, "/api/experiments/replay", method="POST", payload={"task_id": task_id}
        )
        assert replay["status"] == "REUSED_EXACT" and replay["numerical_call_count"] == 0
        assert (
            sum(
                row["task_id"] == task_id
                for row in _json(reopened, "/api/experiments")["experiments"]
            )
            == 1
        )
        page = _json(reopened, "/api/workbench/factors")["test"]
        asked = report["document"]["factor"]["factor_ids"]
        marked = {one["factor"] for one in page["factors"] if one["asked"]}
        assert (page["study"], marked) == (task_id, set(asked))
        assert len(page["factors"]) == report["declared_selection"]["screened_factor_count"]


def test_controls_and_a_missing_prerequisite_name_the_flows_way_on(
    inputs: Path, published, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement: each kind's controls, and a refusal that means a prerequisite result
    is missing, name the flow's prerequisites on the input: the completed studies it holds,
    what is missing and the requests allowed next."""

    task_id, _report, _exported = published
    root = inputs
    with _session(root) as live:
        controls = _json(live, "/api/experiments/controls")
        factor, factor_binding = controls["prerequisites"], controls["input_binding_hash"]
        document = controls["template"]
        # An agent chooses by what a factor is, never by its id alone.
        named = controls["factor_names"]
        assert list(named) == controls["factor_options"]
        assert named["rev_21"] == "Reversal (1 month): One-month loss; higher for larger losses."
        assert f"- rev_21  # {named['rev_21']}\n" in controls["yaml"]
        assert yaml.safe_load(controls["yaml"]) == document
        document["factor"]["prediction_horizon_sessions"] = "1"
        refused = live.operations.execute(
            Request(operation="EXPERIMENT_PLAN", experiment_document=document)
        )
        assert (
            refused["failure_code"] == "factor_research.authoring_prediction_horizon_not_installed"
        )
        assert refused["fields"] == [["factor", "prediction_horizon_sessions"]]
        assert refused["next_requests"]["controls"]["operation"] == "EXPERIMENT_CONTROLS"
        document["factor"]["prediction_horizon_sessions"] = 1
        explicit = _json(
            live, "/api/experiments/plan", method="POST", payload={"experiment_document": document}
        )
        del document["factor"]["prediction_horizon_sessions"]
        implicit = _json(
            live, "/api/experiments/plan", method="POST", payload={"experiment_document": document}
        )
        assert explicit["status"] == implicit["status"] == "PLANNED"
        assert explicit["plan_hash"] == implicit["plan_hash"]
        assert explicit["program"] == implicit["program"]

        from alphalattice.foundation.causal_outcomes.execution.publication import (
            CausalExecutionOutcomePublisher,
        )

        def no_publication(*_args, **_kwargs):
            pytest.fail("Factor PLAN called the outcome publisher")

        long_plans = {}
        with monkeypatch.context() as guard:
            guard.setattr(CausalExecutionOutcomePublisher, "publish_daily", no_publication)
            for horizon in (5, 21):
                declared = deepcopy(document)
                declared["factor"]["prediction_horizon_sessions"] = horizon
                plan = live.operations.execute(
                    Request(operation="EXPERIMENT_PLAN", experiment_document=declared)
                )
                assert plan["status"] == "PLANNED", plan
                assert plan["numerical_call_count"] == 0
                long_plans[horizon] = plan
                declared["factor"]["factor_ids"] = ["unregistered-factor"]
                invalid = live.operations.execute(
                    Request(operation="EXPERIMENT_PLAN", experiment_document=declared)
                )
                assert invalid["status"] == "REFUSED", invalid
                assert (
                    invalid["failure_code"]
                    == "factor_research.authoring_factor_id_not_in_inventory"
                )
                assert invalid["fields"] == [["factor", "factor_ids"]]
                assert invalid["next_requests"]["controls"]["operation"] == "EXPERIMENT_CONTROLS"

        assert (factor["flow"], factor["missing"]) == ("FACTOR_STUDY", [])
        assert task_id in [row["task_id"] for row in factor["present"]["FACTOR_STUDY"]]
        assert factor["next_requests"]["plan"]["operation"] == "EXPERIMENT_PLAN"
        kind = "experiment_kind=alpha.model-development"
        alpha = _json(live, f"/api/experiments/controls?{kind}")["prerequisites"]
        assert alpha["flow"] == "ALPHA_STUDY"
        assert task_id in [row["task_id"] for row in alpha["present"]["FACTOR_STUDY"]]
        curated = [v for v in alpha["present"]["FACTOR_STUDY"] if v["curation_receipt_hashes"]]
        assert alpha["missing"] == ([] if curated else ["CURATED_FACTOR_STUDY"])
        assert set(alpha["next_requests"]) == ({"handoff"} if curated else {"curation"})
        drafted = live.operations.execute(
            Request(
                operation="EXPERIMENT_PORTFOLIO_DRAFT",
                task_id=UUID(task_id),
                candidate_id="any",
            )
        )
        assert drafted["failure_code"] == "portfolio_research.alpha_parent_required", drafted
        book = drafted["prerequisites"]
        assert book["flow"] == "BOOK"
        assert book["missing"] == ([] if book["present"]["ALPHA_STUDY"] else ["ALPHA_STUDY"])
        assert book["next_requests"], book
        # the first read is the path, every standard flow on each input, as the controls
        # and the refusal above state them.
        shown = live.operations.execute(Request(operation="WORKSPACE_SHOW"))
        (intent,) = [v for v in shown["intents"] if v.get("input_binding_hash") == factor_binding]
        assert list(intent["flows"]) == [
            "FACTOR_STUDY",
            "ALPHA_STUDY",
            "RISK_STUDY",
            "BOOK",
            "BOOK_REVIEW",
            "FEATURE_TRIAL",
        ]
        assert intent["flows"]["ALPHA_STUDY"] == alpha
        assert intent["flows"]["FACTOR_STUDY"] == factor
        # a binding the workspace does not hold is refused by its field, with the held
        # bindings and each one's feature controls (AX13: a typed binding met a bare code).
        unknown = live.operations.execute(
            Request(
                operation="FEATURE_CATALOG_CONTROLS",
                input_binding_hash=fixture_digest("unknown input binding"),
            )
        )
        assert unknown["failure_code"] == "feature_research.input_binding_unresolved", unknown
        assert factor_binding in unknown["expected"]["input_binding_hash"]
        assert unknown["next_requests"][f"controls:{factor_binding[:12]}"] == {
            "operation": "FEATURE_CATALOG_CONTROLS",
            "input_binding_hash": factor_binding,
        }
        assert unknown["fields"] == [["input_binding_hash"]] and unknown["detail"]

        plan = long_plans[5]
        request = {"experiment_plan_hash": plan["plan_hash"]}
        started = _json(live, "/api/experiments/run", method="POST", payload=request)
        live.dispatcher.drain_for_tests()
        long_task = started["task_id"]
        saved = _json(live, f"/api/experiments/readback?task_id={long_task}")
        assert saved["status"] == "EXPERIMENT_PUBLISHED", (
            live.dispatcher.failure(UUID(long_task)) or saved
        )
        assert saved["program"] == plan["program"]
        assert saved["result"]["evidence_report"]["prediction_horizon_sessions"] == 5
        with monkeypatch.context() as guard:
            guard.setattr(CausalExecutionOutcomePublisher, "publish_daily", no_publication)
            repeated = _json(live, "/api/experiments/run", method="POST", payload=request)
        assert repeated["status"] == "REUSED_EXACT", repeated
        _assert_factor_replay_refuses_another_source(live, long_task, saved, monkeypatch)


def _assert_factor_replay_refuses_another_source(live, task_id, report, monkeypatch):
    """Even a fully resealed Factor result must use the Plan's outcome source."""
    from alphalattice.control.research_program.authoring.workflow import ResearchEvidenceStore
    from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
    from alphalattice.foundation.causal_outcomes.execution.publication import (
        CausalExecutionOutcomePublisher,
    )
    from alphalattice.foundation.causal_outcomes.execution.readers import (
        DevelopmentOnlyExecutionOutcomeReader,
    )
    from alphalattice.foundation.factor_research.experiments.development_evidence import (
        FactorDevelopmentReceipt,
        publish_factor_development_evidence,
        publish_factor_development_receipt,
    )
    from alphalattice.foundation.factor_research.experiments.verification import (
        FactorEvidenceVerifier,
    )
    from alphalattice.foundation.factor_research.programs.program import (
        FactorResearchDeterministicEvidence,
    )
    from alphalattice.foundation.factor_research.programs.sealed import seal_contract
    from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository

    experiments = live.operations.experiments
    task = experiments.session.task_control_registry.task(UUID(task_id))
    plan, _ = experiments._of(task)
    output = live.workspace / plan.document["experiment"]["output_workspace"]
    artifacts = live.workspace / "artifacts"
    receipt = FactorDevelopmentReceipt.model_validate_json(json.dumps(report["receipt"]))
    child = FactorResearchDeterministicEvidence.model_validate_json(json.dumps(report["result"]))
    preparation = receipt.input_binding.outcome_preparation
    assert preparation is not None
    reader = DevelopmentOnlyExecutionOutcomeReader(artifacts)
    method = reader.resolve_method_seal(child.program.causal_outcome_snapshot_hash).binding
    assert method is not None
    source, source_artifacts = factor_input_paths(live.workspace, plan.binding.binding_hash)
    other = CausalExecutionOutcomePublisher(
        store=MarketDataRepository(source),
        resolver=ArtifactResolver(source_artifacts),
        artifact_root=artifacts,
        mutation_gate=experiments.session.mutation_gate,
    ).publish_daily(
        panel_manifest_ref=preparation.source_panel_ref,
        completed_at=datetime.now(UTC),
        recipe_id=method.recipe_id,
        source_input_binding_hash=fixture_digest("another archived Factor input"),
    )
    assert other.manifest.snapshot_hash != child.program.causal_outcome_snapshot_hash
    moved = {
        "causal_outcome_snapshot_hash": other.manifest.snapshot_hash,
        "causal_outcome_manifest_ref": other.manifest_artifact.uri,
    }
    spec = seal_contract(
        type(child.program),
        "program_hash",
        **(child.program.model_dump(exclude={"program_hash"}) | moved),
    )
    substituted_child = seal_contract(
        type(child),
        "checkpoint_hash",
        **(child.model_dump(exclude={"checkpoint_hash"}) | {"program": spec}),
    )
    binding = seal_contract(
        type(receipt.input_binding),
        "binding_hash",
        **(receipt.input_binding.model_dump(exclude={"binding_hash"}) | moved),
    )
    substituted = FactorDevelopmentReceipt.create(
        program=receipt.program,
        input_binding=binding,
        checkpoint_hash=substituted_child.checkpoint_hash,
    )
    publish_factor_development_evidence(
        output, substituted_child.model_dump(mode="json"), substituted_child.checkpoint_hash
    )
    uri = publish_factor_development_receipt(output, substituted)
    original = ResearchEvidenceStore(output).load_for_program(receipt.program_hash)
    assert original is not None
    evidence = type(original).create(
        **(
            original.model_dump(exclude={"evidence_hash"})
            | {"artifact_uris": (uri,), "desk_input_binding_hash": binding.binding_hash}
        )
    )
    verifier = FactorEvidenceVerifier(outcome_artifact_root=artifacts)
    inputs = {
        "program": plan.program,
        "evidence": evidence,
        "authority": plan.authority,
        "output_workspace": output,
    }
    with monkeypatch.context() as mutation:
        mutation.setattr(type(preparation), "matches_seal", lambda *_args: True)
        verifier.verify(**inputs)
        assert verifier.verified_readback == (substituted, substituted_child)
    with pytest.raises(AuthoringError, match="factor_evidence_outcome_mismatch"):
        verifier.verify(**inputs)


@pytest.mark.proves("factor_research.curation_and_handoff_are_durable_without_execution")
def test_factor_curation_and_alpha_handoff_are_durable_actor_neutral_and_never_train(
    inputs: Path,
    published,
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    from alphalattice.foundation.factor_research.experiments.execution import (
        FactorExperimentExecutor,
    )
    from alphalattice.investment.alpha_research.experiments.development_execution import (
        AlphaExperimentExecutor,
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("curation or preview attempted numerical execution")

    monkeypatch.setattr(AlphaExperimentExecutor, "execute", forbidden)
    monkeypatch.setattr(FactorExperimentExecutor, "execute", forbidden)
    task_id, report, _export = published
    original = read_research_workspace_manifest(inputs).experiment_inputs[0]
    source = factor_input_paths(inputs, original.binding_hash)[0]
    bundle = read_factor_bundle(inputs, original.binding_hash)
    enhanced = bind_factor_inputs(
        workspace=inputs,
        source=source,
        include_alpha_handoff=True,
        panel_snapshot_hash=bundle.panel_snapshot_hash,
        outcome_snapshot_hash=bundle.outcome_snapshot_hash,
    )
    assert enhanced != original
    with _session(inputs) as session:
        controls = _json(session, f"/api/experiments/curation?task_id={task_id}")
        assert controls["status"] == "AVAILABLE", controls
        offered = _json(session, "/api/experiments/controls")["factor_names"]
        assert all(v["name"] == offered[v["factor_id"]] for v in controls["choices"])
        allowed = [v for v in controls["choices"] if v["roles"]]
        assert allowed, controls
        chosen = allowed[0]
        request = {
            "task_id": task_id,
            "experiment_curation": {
                "expected_receipt_hash": controls["receipt_hash"],
                "choices": [
                    {
                        "factor_id": chosen["factor_id"],
                        "role": chosen["roles"][0],
                        "rationale": "Explicit synthetic research decision.",
                    }
                ],
                "limitations_acknowledged": controls["limitations"],
            },
        }
        assert session.session is not None and session.operations is not None
        count = len(session.session.task_control_registry.tasks())
        agent = InstalledAgent(session.operations)
        assert (
            json.loads(
                agent.invoke(
                    PortfolioResearchAgentRequest(
                        operation="EXPERIMENT_CURATION", task_id=UUID(task_id)
                    )
                )
            )
            == controls
        )
        denied = json.loads(
            agent.invoke(PortfolioResearchAgentRequest(operation="EXPERIMENT_CURATE", **request))
        )
        assert denied["status"] == "REFUSED", denied
        for replacement in (
            {"expected_receipt_hash": fixture_digest("wrong curation receipt")},
            {"limitations_acknowledged": []},
            {
                "choices": [
                    {"factor_id": "not-reported", "role": "CORE", "rationale": "No authority."}
                ]
            },
        ):
            invalid = {
                "task_id": task_id,
                "experiment_curation": {**request["experiment_curation"], **replacement},
            }
            assert (
                _json(session, "/api/experiments/curation", method="POST", payload=invalid)[
                    "status"
                ]
                == "REFUSED"
            )
        human = _json(session, "/api/experiments/curation", method="POST", payload=request)
        assert human["status"] == "CURATION_PUBLISHED", human
        assert human["task"] is None
        # The decision offers its Alpha handoff filled, the receipt never copied.
        assert human["next_requests"]["handoff"] == {
            "operation": "EXPERIMENT_HANDOFF_PREVIEW",
            "task_id": task_id,
            "curation_receipt_hash": human["decision"]["receipt_hash"],
            **{
                key: human["next_requests"]["foundation-preview"][key]
                for key in ("research_input_id", "input_binding_hash")
            },
        }
        actor = AgentExecutionBinding(
            profile_id="scripted-curator",
            mode="fixture",
            profile_hash=fixture_digest("profile"),
            document_hash=fixture_digest("document"),
            response_protocol="research-experiment",
            response_protocol_hash=fixture_digest("response protocol"),
            concrete_schema_hash=fixture_digest("concrete schema"),
        )
        admitted_agent = InstalledAgent(session.operations, agent_execution=actor)
        agent_result = json.loads(
            admitted_agent.invoke(
                PortfolioResearchAgentRequest(operation="EXPERIMENT_CURATE", **request)
            )
        )
        assert agent_result["decision"]["submission"] == human["decision"]["submission"]
        assert agent_result["decision"]["actor_submission"]["actor_kind"] == "INSTALLED_AGENT"
        assert (
            _json(session, "/api/experiments/curation", method="POST", payload=request)["status"]
            == "REUSED_EXACT"
        )
        selector = {"task_id": task_id, "curation_receipt_hash": human["decision"]["receipt_hash"]}
        incomplete = _json(session, "/api/experiments/handoff", method="POST", payload=selector)
        assert incomplete["status"] == "DRAFT_INCOMPLETE", incomplete
        # Who fills the open target and model, in the answer itself: the agent, disclosed,
        # never a stop for the person.
        assert incomplete["choice_owner"] == "AGENT_DISCLOSES"
        assert "does not stop to ask" in incomplete["detail"]
        assert (
            incomplete["foundation"]["selected_factor_ids"]
            == report["document"]["factor"]["factor_ids"]
        )
        assert incomplete["ordered_feature_ids"] == [chosen["factor_id"]]
        document = incomplete["document"]
        document["alpha"].update(
            {
                "target_recipe_id": "SECTOR_RESIDUAL_ROBUST_Z",
                "model_capability_handle": "capability-1",
                "model_parameters": {"family": "ridge", "alpha": 1.0},
            }
        )
        payload = {**selector, "experiment_document": document}
        preview = _json(session, "/api/experiments/handoff", method="POST", payload=payload)
        assert preview["status"] == "INPUT_COMPILER_PREFLIGHT_PASSED", preview
        assert preview["task"] is None and preview["numerical_call_count"] == 0
        # the handoff offers the plan it starts, its Factor source kept, so
        # `experiment plan --from` plans it as it plans a draft.
        # and the input it chose beside its binding, so the plan never falls back to
        # the Factor study's own input under another input's binding.
        assert preview["plan_request"] == {
            "operation": "EXPERIMENT_PLAN",
            "research_input_id": human["next_requests"]["foundation-preview"]["research_input_id"],
            "input_binding_hash": preview["input_binding_hash"],
            "factor_task_id": task_id,
            "curation_receipt_hash": human["decision"]["receipt_hash"],
        }
        assert (
            json.loads(
                agent.invoke(
                    PortfolioResearchAgentRequest(operation="EXPERIMENT_HANDOFF_PREVIEW", **payload)
                )
            )
            == preview
        )
        refused = _json(
            session,
            "/api/experiments/plan",
            method="POST",
            payload={"experiment_document": document},
        )
        assert refused["status"] == "REFUSED", refused
        assert len(session.session.task_control_registry.tasks()) == count

        for section, key, bad_value in (
            ("alpha", "ordered_feature_ids", ["unknown"]),
            ("experiment", "output_workspace", "../escape"),
        ):
            invalid_document = deepcopy(document)
            invalid_document[section][key] = bad_value
            refused = _json(
                session,
                "/api/experiments/handoff",
                method="POST",
                payload={**selector, "experiment_document": invalid_document},
            )
            assert refused["status"] == "REFUSED", refused
            if (section, key) == ("experiment", "output_workspace"):
                assert refused["failure_code"] == (
                    "factor_research.handoff_authority_field_mismatch:experiment.output_workspace"
                )
                assert refused["expected"] == {
                    "experiment.output_workspace": document["experiment"]["output_workspace"]
                }
                assert refused["next_action"] == "EDIT_DECLARATION_AND_PLAN"
                assert refused["detail"] == (
                    "A Factor handoff fixes `experiment.output_workspace` of the Alpha study it "
                    "opens: its kind, data, workspaces and publication intent come from the Factor "
                    "study, and its universe is that study's or a declared sample of it. Leave "
                    "the field out, or write the value `expected` gives, and plan again."
                )
    with _session(inputs) as restarted:
        choices = _json(restarted, f"/api/experiments/curation?task_id={task_id}")
        assert human["decision"] in choices["decisions"]
        replay = _json(
            restarted,
            "/api/experiments/handoff",
            method="POST",
            payload={**selector, "experiment_yaml": preview["yaml"]},
        )
        assert replay == preview
    # The decision stays as evidence if an enhanced input breaks; fresh downstream preparation must
    # not reuse the earlier success. A Host holds the input's sealed index open while it serves.
    held = factor_input_paths(inputs, enhanced.binding_hash)[0] / "market-data.duckdb"
    saved, mode = held.read_bytes(), held.stat().st_mode
    held.chmod(0o644)
    try:
        held.write_bytes(saved + b" ")
        with _session(inputs) as broken:
            refused = _json(
                broken,
                "/api/experiments/handoff",
                method="POST",
                payload={**selector, "experiment_yaml": preview["yaml"]},
            )
            assert refused["status"] == "REFUSED" and "tampered" in refused["failure_code"]
            assert (
                human["decision"]
                in _json(broken, f"/api/experiments/curation?task_id={task_id}")["decisions"]
            )
    finally:
        held.write_bytes(saved)
        held.chmod(mode)


def test_agent_and_yaml_use_the_same_program_but_cannot_claim_provenance(inputs: Path) -> None:
    with _session(inputs) as session:
        controls = _json(session, "/api/experiments/controls")
        plan = _json(
            session,
            "/api/experiments/plan",
            method="POST",
            payload={"experiment_yaml": controls["yaml"]},
        )
        assert plan["status"] == "PLANNED", plan
        assert session.operations is not None and session.session is not None
        agent = InstalledAgent(session.operations)
        other = json.loads(
            agent.invoke(
                PortfolioResearchAgentRequest(
                    operation="EXPERIMENT_PLAN", experiment_document=controls["template"]
                )
            )
        )
        assert other["program"] == plan["program"]
        before = len(session.session.task_control_registry.tasks())
        refused = json.loads(
            agent.invoke(
                PortfolioResearchAgentRequest(
                    operation="EXPERIMENT_RUN", experiment_plan_hash=plan["plan_hash"]
                )
            )
        )
        assert refused["status"] == "REFUSED"
        assert len(session.session.task_control_registry.tasks()) == before
        with pytest.raises(ValueError):
            PortfolioResearchAgentRequest(operation="EXPERIMENTS", actor_kind="HUMAN")
        actor = AgentExecutionBinding(
            profile_id="scripted-research-author",
            mode="fixture",
            profile_hash=fixture_digest("profile"),
            document_hash=fixture_digest("document"),
            response_protocol="research-experiment",
            response_protocol_hash=fixture_digest("response protocol"),
            concrete_schema_hash=fixture_digest("concrete schema"),
        )
        agent = InstalledAgent(session.operations, agent_execution=actor)
        run = json.loads(
            agent.invoke(
                PortfolioResearchAgentRequest(
                    operation="EXPERIMENT_RUN", experiment_plan_hash=plan["plan_hash"]
                )
            )
        )
        assert run["task_id"], run
        assert session.dispatcher is not None
        session.dispatcher.drain_for_tests()
        body = _json(session, f"/api/experiments/readback?task_id={run['task_id']}")
        assert body["status"] == "EXPERIMENT_PUBLISHED", body
        assert body["actor"]["actor_kind"] == "INSTALLED_AGENT"
        assert body["actor"]["agent_execution"] == actor.model_dump(mode="json")


def _study_on_the_bound_input(session: LocalPortfolioWebSession) -> str:
    """The published fixture's study over the input the workspace binds now, run or reused.

    A replay reads the bound input, and the module's tests share the workspace: the curation
    test rebinds it, so the last study listed is over the bound input only when a later test ran
    one first, which a worker running a subset of the module need not do.
    """

    controls = _json(session, "/api/experiments/controls")
    document = controls["template"]
    document["factor"]["factor_ids"] = controls["factor_options"][:4]
    plan = _json(
        session, "/api/experiments/plan", method="POST", payload={"experiment_document": document}
    )
    assert plan["status"] == "PLANNED", plan
    run = _json(
        session,
        "/api/experiments/run",
        method="POST",
        payload={"experiment_plan_hash": plan["plan_hash"]},
    )
    if run["status"] == "REUSED_EXACT":
        return str(run["publication_task_id"])
    assert run["task_id"], run
    assert session.dispatcher is not None
    session.dispatcher.drain_for_tests()
    return str(run["task_id"])


@pytest.mark.proves("composition.replay_refuses_a_tampered_input")
def test_input_tamper_refuses_a_replay_without_losing_historical_readback(
    inputs: Path, published
) -> None:
    """tamper: a replay from a tampered input copy is refused by name, and the study's historical
    readback is unchanged."""
    with _session(inputs) as session:
        task_id = _study_on_the_bound_input(session)
        old = _json(session, f"/api/experiments/readback?task_id={task_id}")
        assert old["status"] == "EXPERIMENT_PUBLISHED", old
        binding = session.workspace_manifest.experiment_inputs[0]
        bundle = read_factor_bundle(inputs, binding.binding_hash)
        # The binding names its Panel parts by proof; the first part's body is the one Data
        # resolves for the input's manifest, so the tamper reaches what the replay reads.
        view = factor_input_paths(inputs, binding.binding_hash)[0] / "artifacts"
        panels = PanelArtifactResolver(view)
        first = json.loads(panels.panel_manifest_bytes(bundle.panel_snapshot_hash))["chunks"][0]
        assert bundle.panel_parts and bundle.panel_parts[0][0] == first["chunk_hash"]
        chunk = open_panel_manifest_part(panels, first).path
        original = chunk.read_bytes()
        try:
            chunk.write_bytes(original + b"tampered")
            refused = _json(
                session, "/api/experiments/replay", method="POST", payload={"task_id": task_id}
            )
            assert refused["status"] == "REFUSED", refused
            assert refused["failure_code"] == "research_authoring.panel_clock_authority_unverified"
            again = _json(session, f"/api/experiments/readback?task_id={task_id}")
            assert _facts(again) == _facts(old)
        finally:
            chunk.write_bytes(original)


@pytest.mark.proves("composition.scrub_finds_a_changed_study_and_export_refuses_it")
def test_a_read_answers_from_the_full_check_and_the_scrub_finds_a_planted_change(
    inputs: Path, published
) -> None:
    """tamper: a study read answers from its full check, a planted change is refused at export and
    found by the scrub, and the study refuses until it checks again."""

    task_id = published[0]
    shutil.rmtree(inputs / "runtime" / VERIFICATION_LEDGER_DIRECTORY, ignore_errors=True)
    with _session(inputs) as live:
        readback = f"/api/experiments/readback?task_id={task_id}"
        export = f"/api/experiments/export?task_id={task_id}"
        first, second = _json(live, readback), _json(live, readback)
        assert first["verification_basis"] == "FULL"
        assert second["verification_basis"].startswith("SEALED ")
        output = inputs / first["document"]["experiment"]["output_workspace"] / "research-evidence"
        sealed = next(output.glob("*.json"))
        original, stat = sealed.read_bytes(), sealed.stat()
        sealed.write_bytes(original.replace(b'"', b"'", 1))
        os.utime(sealed, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        held = _json(live, readback)
        assert held["verification_basis"].startswith("SEALED ") and _facts(held) == _facts(first)
        assert _json(live, export)["status"] == "REFUSED"
        sent = live.operations.verify_all()
        assert sent["status"] == "ADMITTED" and sent["saved_studies"] >= 1, sent
        live.dispatcher.drain_for_tests()
        failed = live.operations.sweep.failed_studies()
        assert str(task_id) in failed
        mark = next((live.workspace / "runtime").rglob(f"{task_id}-refused.json"))
        assert _json(live, readback)["status"] == "REFUSED"
        (row,) = [s for s in _json(live, "/api/upgrade")["studies"] if s["task_id"] == str(task_id)]
        assert row["state"] == "INTEGRITY_FAILED" and row["failure_code"] == failed[str(task_id)]
        sealed.write_bytes(original)
        assert _json(live, readback)["verification_basis"] == "FULL"
        mark.write_text("{}")  # a refusal stopped before the kept check left
        assert _json(live, readback)["verification_basis"] == "FULL"
        assert _json(live, export)["status"] != "REFUSED"


@pytest.mark.proves("product_host.a_restarted_host_reads_a_factor_study_from_its_kept_check")
def test_a_factor_studys_full_verification_is_kept_across_a_restart_and_builds_no_estimator(
    inputs: Path, published, monkeypatch
) -> None:
    """regression: every Host that started verified a factor study in full at its first read, and
    built the Risk estimators to do it; a restarted one answers the same bytes."""

    from dataclasses import replace

    from alphalattice.control.product_host.composition import research_experiments as owner
    from alphalattice.investment.risk_research.experiments.compiler import RiskExperimentCompiler

    def built(*_args: object, **_options: object) -> None:
        raise AssertionError("a read of a sealed study compiles nothing")

    monkeypatch.setattr(RiskExperimentCompiler, "__init__", built)
    monkeypatch.setattr(
        owner.ResearchExperimentApplication,
        "installed_implementation",
        lambda _self, _kind, **_options: fixture_digest("another installed implementation"),
    )
    readback = f"/api/experiments/readback?task_id={published[0]}"
    with _session(inputs) as live:
        first = _json(live, readback)
        assert first["verification_basis"] == "FULL", first
        kept = _json(live, readback)["verification_basis"]
    with _session(inputs) as restarted:
        again = _json(restarted, readback)
        # A model's study has no view of its own, and its check is kept all the same.
        studies, key = restarted.operations.experiments, (UUID(published[0]), True)
        model = replace(studies._kept_on_disk(key), view=None)
        studies._keep_on_disk(key, model)
        assert studies._kept_on_disk(key) == model
    assert kept.startswith("SEALED ") and again["verification_basis"] == kept
    assert json.dumps(_facts(again)) == json.dumps(_facts(first))


def test_an_alpha_studys_full_verification_is_kept_on_disk_across_a_restart(
    alpha_case, monkeypatch
) -> None:
    """An alpha study's full verification is kept on disk across a restart."""

    from alphalattice.control.product_host.composition import research_experiments as owner

    root = alpha_case[0]
    with _session(root) as live:
        # A penalty no other case in this module runs: the shared workspace may already hold
        # another case's study, which a run would answer as its exact reuse, with no Task.
        plan = _json(
            live,
            "/api/experiments/plan",
            method="POST",
            payload=_alpha_payload(alpha_case, {"family": "ridge", "alpha": 7.0}),
        )
        sent = _json(
            live,
            "/api/experiments/run",
            method="POST",
            payload={"experiment_plan_hash": plan["plan_hash"]},
        )
        live.dispatcher.drain_for_tests()
        readback = f"/api/experiments/readback?task_id={sent['task_id']}"
        first = _json(live, readback)
        assert first["verification_basis"] == "FULL", first
        first_check = _json(live, readback)["verification_basis"].removeprefix("SEALED ")
    with _session(root) as restarted:
        again = _json(restarted, readback)
        assert again["verification_basis"] == f"SEALED {first_check}", again
        assert _facts(again) == _facts(first)
    monkeypatch.setattr(
        owner.ResearchExperimentApplication,
        "installed_implementation",
        lambda _self, _kind, **_options: fixture_digest("new installed implementation"),
    )
    with _session(root) as upgraded:
        assert _json(upgraded, readback)["verification_basis"] == "FULL"


def test_the_sweep_is_due_after_a_week_or_an_upgrade_and_takes_up_what_it_left(
    inputs: Path, published, monkeypatch
) -> None:
    """requirement (V89, decision 5): an idle Host admits the sweep when none ran since an
    upgrade or a week; it stops as soon as another Task waits, and the next sweep takes up the
    rest; each sweep seals a report under its content hash."""

    root = inputs
    with _session(root) as live:
        sweep = live.operations.sweep
        assert sweep.saved_studies() and not sweep.due()  # before the first, a week of work
        week_on = sweep.clock() + timedelta(days=8)
        ticks = iter(range(10_000))  # a clock a week on that moves, a second each read
        monkeypatch.setattr(sweep, "clock", lambda: week_on + timedelta(seconds=next(ticks)))
        assert sweep.due()
        waits = iter([True])  # a Task waits once, as the first sweep starts
        monkeypatch.setattr(sweep, "work_waits", lambda: next(waits, False))
        live.operations.sweep_if_due()
        live.dispatcher.drain_for_tests()
        # The idle Host takes up what the first one left; asked again here, only one admits it.
        live.operations.sweep_if_due()
        live.dispatcher.drain_for_tests()
        reports = [
            json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(sweep.root.glob("*.json"))
        ]
        assert len(reports) == 2
        stopped, whole = sorted(reports, key=lambda report: str(report["finished_at"]))
        assert stopped["verified"] == [] and stopped["remaining"] == len(sweep.saved_studies())
        assert whole["remaining"] == 0 and whole["failed"] == [] and whole == sweep.last_report()
        assert sorted(whole["verified"]) == sorted(str(t.task_id) for t in sweep.saved_studies())
        assert not sweep.due()
        later = week_on + timedelta(days=16)
        monkeypatch.setattr(sweep, "clock", lambda: later)
        assert sweep.due()  # a week passed
        monkeypatch.setattr(sweep, "clock", lambda: week_on)
        monkeypatch.setattr(sweep, "installed", lambda: fixture_digest("new installed study code"))
        assert sweep.due()  # the installed study code moved
        assert all(
            path.stem
            == blake3_filename(canonical_hash(json.loads(path.read_text(encoding="utf-8"))))
            for path in sweep.root.glob("*.json")
        )


def test_hard_process_death_recovers_the_same_task_without_reexecuting_complete_evidence(
    inputs: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = tmp_path / "stage-written.json"
    script = r"""
import json, sys, threading
from pathlib import Path
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_workspace import (
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.research_experiments import (
    ResearchExperimentApplication, STAGES,
)
from tests.portfolio_strategy_lab.host_requests import _json, _request
from tests.portfolio_strategy_lab.local_web_support import _Resolver, _resolved
root, marker = Path(sys.argv[1]), Path(sys.argv[2])
original = ResearchExperimentApplication.execute_stage
def pause(self, **kwargs):
    result = original(self, **kwargs)
    if kwargs['work_item'].stage_id == STAGES[0] and result.failure_code is None:
        marker.write_text(json.dumps({'task_id': str(kwargs['task'].task_id)}), encoding='utf-8')
        print('TEST_BOUNDARY', flush=True)
        threading.Event().wait()
    return result
ResearchExperimentApplication.execute_stage = pause
with LocalPortfolioWebSession(workspace=root,
    workspace_manifest=read_research_workspace_manifest(root),
    resolver=_Resolver(_resolved())) as session:
    controls = _json(session, '/api/experiments/controls')
    document = controls['template']
    document['factor']['factor_ids'] = controls['factor_options'][-3:]
    plan = _json(session, '/api/experiments/plan', method='POST',
        payload={'experiment_document': document})
    assert plan['status'] == 'PLANNED', plan
    run = _json(session, '/api/experiments/run', method='POST',
        payload={'experiment_plan_hash': plan['plan_hash']})
    assert run['task_id'], run
    threading.Event().wait()
"""
    # The child is the root's one Host while it runs: this process lets go of the root it
    # holds (a seed test's history), and its next session takes it back.
    history.close_history()
    with spawn.InteractiveSession(timeout=180, stop_scope="tree") as session:
        process = session.start(
            [sys.executable, "-c", script, str(inputs), str(marker)],
            cwd=Path(__file__).resolve().parents[3],
            env={**os.environ, "PYTHONPATH": "src", "ALPHALATTICE_NETWORK_DISABLED": "1"},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        try:
            if not _wait_for_boundary(process, marker, 120):
                process.terminate()
                out, error = process.communicate(timeout=15)
                pytest.fail(
                    f"worker did not reach the committed evidence boundary: {out!r} {error!r}"
                )
            task_id = json.loads(marker.read_text(encoding="utf-8"))["task_id"]
            crash(process)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=15)
    from alphalattice.foundation.factor_research.experiments.execution import (
        FactorExperimentExecutor,
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("a complete evidence graph must not execute again")

    monkeypatch.setattr(FactorExperimentExecutor, "execute", forbidden)
    with _session(inputs) as recovered:
        assert task_id in {str(value) for value in recovered.resumed_task_ids}
        recovered.dispatcher.drain_for_tests()
        result = _json(recovered, f"/api/experiments/readback?task_id={task_id}")
        assert result["status"] == "EXPERIMENT_PUBLISHED", result
        assert (
            sum(
                row["task_id"] == task_id
                for row in _json(recovered, "/api/experiments")["experiments"]
            )
            == 1
        )


# ---- trying a feature is one request

_TRIAL_FIELDS = {
    "provider_adjusted_close",
    "close_split_adjusted",
    "open_split_adjusted",
    "high_split_adjusted",
    "low_split_adjusted",
    "volume_raw",
    "close_raw",
}


def test_a_feature_is_tried_in_one_request_and_reopened_when_asked_again(completed_alpha_case):
    alpha_case = completed_alpha_case
    root = alpha_case[0]
    with _session(root) as live:
        ops = live.operations
        rows = _json(live, "/api/experiments")["experiments"]
        alphas = [
            r
            for r in rows
            if r["kind"] == "alpha.model-development" and r["lifecycle"] == "SUCCEEDED"
        ]
        if alphas:
            alpha = alphas[0]
        else:
            plan = _json(
                live, "/api/experiments/plan", method="POST", payload=_alpha_payload(alpha_case)
            )
            sent = _json(
                live,
                "/api/experiments/run",
                method="POST",
                payload={"experiment_plan_hash": plan["plan_hash"]},
            )
            live.dispatcher.drain_for_tests()
            alpha = next(
                r
                for r in _json(live, "/api/experiments")["experiments"]
                if r["task_id"] == sent["task_id"]
            )
        controls = ops.execute(
            Request(
                operation="FEATURE_CATALOG_CONTROLS", input_binding_hash=alpha["input_binding_hash"]
            )
        )
        present = {d.get("factor_id") for d in controls.get("definitions") or []}
        formula = next(
            f
            for f in controls["registered_formulas"]
            if f["factor_id"] not in present
            and ".experimental." in str(f.get("formula_ref"))
            and set(f["required_fields"]) <= _TRIAL_FIELDS
        )
        document = json.loads(json.dumps(controls["template"]))
        document["edits"] = [
            {
                "operation": "CREATE",
                "factor_id": f"trial_{formula['factor_id']}",
                "specification": {**formula, "factor_id": f"trial_{formula['factor_id']}"},
            }
        ]
        document["reason"] = "Regression: try one registered formula."
        planned = ops.execute(Request(operation="FEATURE_CATALOG_PLAN", feature_document=document))
        plan_hash = planned.get("plan_hash") or planned["plan"]["plan_hash"]
        request = {"feature_plan_hash": plan_hash, "task_id": alpha["task_id"]}

        # A queued study stops the trial; cancelling its exact Task allows reopening.
        registry = live.session.task_control_registry
        baseline = registry.task(UUID(alpha["task_id"]))
        busy = registry.admit(
            input_envelope=baseline.input,
            goal=baseline.goal,
            plan=baseline.plan,
            observed_at=datetime.now(UTC),
        ).record
        stopped = _json(live, "/api/feature-trials", method="POST", payload=request)
        assert stopped["state"] == "STOPPED", stopped
        assert stopped["stopped"] == {
            "step": "FEATURE_BUILD",
            "failure_code": f"feature_research.finish_or_recover_existing_task:{busy.task_id}",
        }
        refused_again = _json(live, "/api/feature-trials", method="POST", payload=request)
        assert refused_again["state"] == "STOPPED"
        assert refused_again["stopped"] == stopped["stopped"]
        registry.request_cancel(
            task_id=busy.task_id,
            expected_task_hash=busy.record_hash,
            observed_at=datetime.now(UTC),
        )

        started = _json(live, "/api/feature-trials", method="POST", payload=request)
        assert (started["status"], started["state"]) == ("FEATURE_TRIAL", "RUNNING"), started
        assert started["stopped"] is None
        trial_id = started["feature_trial_id"]
        # The real CLI waits while the Host's idle hook advances the reopened chain.
        answer_path = root / "trial-wait-answer.json"
        waited = spawn.run(
            [
                sys.executable,
                "scripts/run_alphalattice.py",
                "--workspace",
                str(root),
                "trial",
                "show",
                trial_id,
                "--wait",
                "--max-wait",
                "600",
                "--output",
                str(answer_path),
            ],
            cwd=Path(__file__).resolve().parents[3],
            env={**os.environ, "ALPHALATTICE_NETWORK_DISABLED": "1"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=630,
            check=False,
        )
        assert waited.returncode == 0, (waited.stdout, waited.stderr)
        waited_answer = json.loads(answer_path.read_text(encoding="utf-8"))
        assert waited_answer["state"] == "COMPLETED", waited_answer
        assert waited_answer["stopped"] is None
        body = _json(live, f"/api/feature-trials/readback?feature_trial_id={trial_id}")
        assert body["state"] == "COMPLETED", body
        assert body["outcome"] in {"COMPARED", "FEATURE_NOT_ADMITTED_BY_SCREENING"}
        steps = {step["step"]: step["state"] for step in body["steps"]}
        assert steps["FEATURE_BUILD"] == steps["FACTOR_STUDY"] == "SUCCEEDED"
        if body["outcome"] == "COMPARED":
            assert steps["ALPHA_STUDY"] == "SUCCEEDED" and body["comparison"]["feature"]
            owner = body["comparison"]["alpha_without_and_with"]["owner_comparison"]
            assert (owner["status"], owner["relation"]) == ("COMPARABLE", "FEATURE_ADDITION")

        tasks = len(live.session.task_control_registry.tasks())
        again = _json(live, "/api/feature-trials", method="POST", payload=request)
        live.dispatcher.drain_for_tests(timeout=600)
        assert again["feature_trial_id"] == trial_id and again["state"] == "COMPLETED"
        assert _json(live, f"/api/feature-trials/readback?feature_trial_id={trial_id}") == body
        assert len(live.session.task_control_registry.tasks()) == tasks
        listed = _json(live, "/api/feature-trials")["trials"]
        assert [t["feature_trial_id"] for t in listed] == [trial_id]

        assert_trial_reads_during_saves(ops.trials, trial_id)

        # Name and keep damaged records; restart reuses unchanged steps.
        record = ops.trials._path(trial_id)
        record.write_bytes(record.read_bytes()[:40])
        damaged = _json(live, f"/api/feature-trials/readback?feature_trial_id={trial_id}")
        assert damaged["failure_code"] == "feature_trial.record_damaged", damaged
        assert "Start the trial again" in damaged["detail"]
        listing = _json(live, "/api/feature-trials")
        assert listing["trials"] == [] and listing["damaged"] == [
            {
                "status": "REFUSED",
                "feature_trial_id": trial_id,
                "failure_code": "feature_trial.record_damaged",
                "detail": (
                    "This trial's record in the workspace no longer reads: it was changed or cut "
                    "short. Start the trial again with its feature plan and study; the damaged "
                    "record is kept aside and every step that did not change is reused."
                ),
                "next_requests": {
                    "trials": {"operation": "FEATURE_TRIALS"},
                    "storage": {"operation": "STORAGE_READBACK"},
                },
            }
        ]
        restarted = _json(live, "/api/feature-trials", method="POST", payload=request)
        assert restarted["feature_trial_id"] == trial_id
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            progress = _drain_trial(live)
            restarted = _json(live, f"/api/feature-trials/readback?feature_trial_id={trial_id}")
            if restarted["state"] != "RUNNING":
                break
            progress.wait(max(0.0, deadline - time.monotonic()))
        assert restarted["state"] == "COMPLETED" and restarted["outcome"] == body["outcome"]
        assert len(live.session.task_control_registry.tasks()) == tasks
        kept = sorted(path.name for path in record.parent.iterdir())
        assert len(kept) == 2 and kept[0] == record.name
        assert kept[1].startswith(f"{record.name}.damaged-")

        cancelled_document = deepcopy(document)
        cancelled_document["edits"][0]["factor_id"] = "cancelled_trial_feature"
        cancelled_document["edits"][0]["specification"]["factor_id"] = "cancelled_trial_feature"
        cancelled_plan = ops.execute(
            Request(operation="FEATURE_CATALOG_PLAN", feature_document=cancelled_document)
        )
        cancelled_hash = cancelled_plan.get("plan_hash") or cancelled_plan["plan"]["plan_hash"]
        # Admission runs on this thread. Holding the writer boundary keeps its worker
        # from starting until the public cancellation has ended this queued Task.
        with live.session.mutation_gate.hold():
            pending = ops.execute(
                Request(
                    operation="FEATURE_TRIAL",
                    feature_plan_hash=cancelled_hash,
                    task_id=UUID(alpha["task_id"]),
                )
            )
            build = next(step for step in pending["steps"] if step["step"] == "FEATURE_BUILD")
            task = registry.task(UUID(build["task_id"]))
            registry.request_cancel(
                task_id=task.task_id,
                expected_task_hash=task.record_hash,
                observed_at=datetime.now(UTC),
            )
        live.dispatcher.drain_for_tests()
        cancelled = _json(
            live,
            "/api/feature-trials",
            method="POST",
            payload={"feature_plan_hash": cancelled_hash, "task_id": alpha["task_id"]},
        )
        assert cancelled["state"] == "STOPPED" and cancelled["stopped"]["step"] == "FEATURE_BUILD"
        cancelled_again = _json(
            live,
            "/api/feature-trials",
            method="POST",
            payload={"feature_plan_hash": cancelled_hash, "task_id": alpha["task_id"]},
        )
        assert cancelled_again["state"] == "STOPPED"
        assert cancelled_again["stopped"] == cancelled["stopped"]
        assert registry.task(task.task_id).lifecycle.value == "CANCELLED"


def test_a_formula_reading_the_sector_leaf_is_built_and_tried_but_not_activated(
    completed_alpha_case,
):
    """requirement: a formula reading `sector_return` is built from the day's Sector
    returns across the input's cross-section and tried like any feature; its review refuses the
    activation by name until the daily build carries the Sector child."""
    alpha_case = completed_alpha_case

    root = alpha_case[0]
    with _session(root) as live:
        ops = live.operations
        alpha = next(
            (
                r
                for r in _json(live, "/api/experiments")["experiments"]
                if r["kind"] == "alpha.model-development" and r["lifecycle"] == "SUCCEEDED"
            ),
            None,
        )
        if alpha is None:
            plan = _json(
                live, "/api/experiments/plan", method="POST", payload=_alpha_payload(alpha_case)
            )
            sent = _json(
                live,
                "/api/experiments/run",
                method="POST",
                payload={"experiment_plan_hash": plan["plan_hash"]},
            )
            live.dispatcher.drain_for_tests()
            alpha = next(
                r
                for r in _json(live, "/api/experiments")["experiments"]
                if r["task_id"] == sent["task_id"]
            )
        controls = ops.execute(
            Request(
                operation="FEATURE_CATALOG_CONTROLS", input_binding_hash=alpha["input_binding_hash"]
            )
        )
        assert "sector_return" in controls["formula_language"]["research_leaves"]
        base = next(
            f for f in controls["registered_formulas"] if ".experimental." in str(f["formula_ref"])
        )
        formula = "ts_sum(log(adjusted_close / lag(adjusted_close, 1)) - sector_return, 5)"
        document = json.loads(json.dumps(controls["template"]))
        document["edits"] = [
            {
                "operation": "CREATE",
                "factor_id": "formula_sector_gap_5",
                "specification": {
                    **base,
                    "factor_id": "formula_sector_gap_5",
                    "formula_ref": "factor.formula",
                    "formula": formula,
                    "lag_sessions": 0,
                },
                "preprocessing_recipe": "ROBUST_UNIVERSE_Z",
            }
        ]
        document["reason"] = "A formula reading the day's Sector return."
        planned = ops.execute(Request(operation="FEATURE_CATALOG_PLAN", feature_document=document))
        plan_hash = planned.get("plan_hash") or planned["plan"]["plan_hash"]
        request = {"feature_plan_hash": plan_hash, "task_id": alpha["task_id"]}
        started = _json(live, "/api/feature-trials", method="POST", payload=request)
        trial_id = started["feature_trial_id"]
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            progress = _drain_trial(live)
            body = _json(live, f"/api/feature-trials/readback?feature_trial_id={trial_id}")
            if body["state"] != "RUNNING":
                break
            progress.wait(max(0.0, deadline - time.monotonic()))
        assert body["state"] == "COMPLETED", (body["stopped"], body["steps"])

        query = f"feature_plan_hash={plan_hash}&feature_factor_id=formula_sector_gap_5"
        packet = _json(live, f"/api/feature-research/review?{query}")
        assert packet["contract"]["status"] == "PASSED", packet["contract"]
        kept = packet["declaration"]["specification"]
        assert kept["formula_ref"] == "factor.formula.sector"
        assert "sector_return_log" in kept["required_fields"]
        assert 0 < packet["build"]["coverage"] <= 1
        assert packet["active_panel"] == {
            "admitted": False,
            "reason": "feature_extension.sector_leaf_research_only:formula_sector_gap_5",
        }
        assert "activate" not in packet["next_requests"]


def test_a_trial_refused_its_study_names_the_studies_it_can_run_against(completed_alpha_case):
    """A trial refused its study names the studies it can run against."""
    alpha_case = completed_alpha_case

    root, _binding, factor_task, _decision, _original = alpha_case
    with _session(root) as live:
        ops = live.operations
        eligible = [
            r
            for r in _json(live, "/api/experiments")["experiments"]
            if r["kind"] == "alpha.model-development"
            and r["lifecycle"] == "SUCCEEDED"
            and "target_recipe_id" in r
        ]
        if not eligible:
            plan = _json(
                live, "/api/experiments/plan", method="POST", payload=_alpha_payload(alpha_case)
            )
            _json(
                live,
                "/api/experiments/run",
                method="POST",
                payload={"experiment_plan_hash": plan["plan_hash"]},
            )
            live.dispatcher.drain_for_tests()
            eligible = [
                r
                for r in _json(live, "/api/experiments")["experiments"]
                if r["kind"] == "alpha.model-development" and r["lifecycle"] == "SUCCEEDED"
            ]
        binding = eligible[0]["input_binding_hash"]
        controls = ops.execute(
            Request(operation="FEATURE_CATALOG_CONTROLS", input_binding_hash=binding)
        )
        base = next(
            f for f in controls["registered_formulas"] if ".experimental." in str(f["formula_ref"])
        )
        document = json.loads(json.dumps(controls["template"]))
        document["edits"] = [
            {
                "operation": "CREATE",
                "factor_id": "formula_way_on_20",
                "specification": {
                    **base,
                    "factor_id": "formula_way_on_20",
                    "formula_ref": "factor.formula",
                    "formula": "close / lag(close, 20) - 1",
                    "lag_sessions": 0,
                },
                "preprocessing_recipe": "ROBUST_UNIVERSE_Z",
            }
        ]
        document["reason"] = "A trial's way on."
        planned = ops.execute(Request(operation="FEATURE_CATALOG_PLAN", feature_document=document))
        plan_hash = planned.get("plan_hash") or planned["plan"]["plan_hash"]
        readback = ops.execute(
            Request(operation="FEATURE_CATALOG_READBACK", feature_plan_hash=plan_hash)
        )
        # the exported declaration is the document
        # `feature plan --file` reads, never a whole request around it, and plans as it is.
        from alphalattice.interface.local_application.client import document_field

        exported = root.parent / "feature-edit.yaml"
        # What `--save-declaration` writes for an answer that carries its `yaml`.
        exported.write_text(readback["yaml"], encoding="utf-8")
        field, declared = document_field(["feature_document"], str(exported))
        assert (field, declared) == ("feature_document", readback["document"])
        replanned = ops.execute(
            Request(operation="FEATURE_CATALOG_PLAN", feature_document=declared)
        )
        assert (replanned.get("plan_hash") or replanned["plan"]["plan_hash"]) == plan_hash
        assert "Factor study" in readback["trial_baseline"]
        assert readback["next_requests"]["trial"] == {
            "operation": "FEATURE_TRIAL",
            "feature_plan_hash": plan_hash,
            "task_id": None,
        }
        before = ops.execute(Request(operation="FEATURE_TRIALS"))["trials"]
        refused = ops.execute(
            Request(
                operation="FEATURE_TRIAL", feature_plan_hash=plan_hash, task_id=UUID(factor_task)
            )
        )
        assert refused["failure_code"] == "feature_trial.study_not_from_factor_evidence"
        offered = refused["next_requests"]
        assert offered and len(offered) <= 5
        studies = {r["task_id"]: r for r in _json(live, "/api/experiments")["experiments"]}
        for name, request in offered.items():
            task_id = name.removeprefix("trial:")
            assert request == {
                "operation": "FEATURE_TRIAL",
                "feature_plan_hash": plan_hash,
                "task_id": task_id,
            }
            study = studies[task_id]
            assert study["lifecycle"] == "SUCCEEDED"
            assert study["kind"].startswith("portfolio.") or (
                "target_recipe_id" in study and study["input_binding_hash"] == binding
            )
        assert ops.execute(Request(operation="FEATURE_TRIALS"))["trials"] == before


def test_a_formula_factor_is_reviewed_and_a_person_activates_it(completed_alpha_case):
    """A formula factor is reviewed and a person activates it."""
    from alphalattice.control.product_host.research_authoring.feature_research import CATEGORY

    alpha_case = completed_alpha_case

    from alphalattice.control.product_host.composition.research_workspace import (
        read_research_workspace_manifest,
    )
    from alphalattice.control.product_host.maintenance.data_update import (
        installed_data_update_binding,
    )
    from alphalattice.control.product_host.research_authoring.feature_activations import (
        activated_feature_specs,
        feature_catalog_for,
        workspace_feature_catalog,
    )

    root = alpha_case[0]
    with _session(root) as live:
        ops = live.operations
        alphas = [
            r
            for r in _json(live, "/api/experiments")["experiments"]
            if r["kind"] == "alpha.model-development" and r["lifecycle"] == "SUCCEEDED"
        ]
        if alphas:
            alpha = alphas[0]
        else:
            plan = _json(
                live, "/api/experiments/plan", method="POST", payload=_alpha_payload(alpha_case)
            )
            sent = _json(
                live,
                "/api/experiments/run",
                method="POST",
                payload={"experiment_plan_hash": plan["plan_hash"]},
            )
            live.dispatcher.drain_for_tests()
            alpha = next(
                r
                for r in _json(live, "/api/experiments")["experiments"]
                if r["task_id"] == sent["task_id"]
            )
        controls = ops.execute(
            Request(
                operation="FEATURE_CATALOG_CONTROLS", input_binding_hash=alpha["input_binding_hash"]
            )
        )
        assert controls["formula_language"]["preprocessing_recipes"]
        base = next(
            f for f in controls["registered_formulas"] if ".experimental." in str(f["formula_ref"])
        )
        specification = {
            **base,
            "factor_id": "formula_reversal_5",
            "formula_ref": "factor.formula",
            "formula": "-(close / lag(close, 5) - 1)",
            "lag_sessions": 0,
        }
        document = json.loads(json.dumps(controls["template"]))
        document["edits"] = [
            {
                "operation": "CREATE",
                "factor_id": "formula_reversal_5",
                "specification": specification,
                "preprocessing_recipe": "ROBUST_SECTOR_NEUTRAL_Z",
            }
        ]
        document["reason"] = "A formula factor, reviewed and activated."
        planned = ops.execute(Request(operation="FEATURE_CATALOG_PLAN", feature_document=document))
        plan_hash = planned.get("plan_hash") or planned["plan"]["plan_hash"]
        request = {"feature_plan_hash": plan_hash, "task_id": alpha["task_id"]}
        started = _json(live, "/api/feature-trials", method="POST", payload=request)
        trial_id = started["feature_trial_id"]
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            progress = _drain_trial(live)
            body = _json(live, f"/api/feature-trials/readback?feature_trial_id={trial_id}")
            if body["state"] != "RUNNING":
                break
            progress.wait(max(0.0, deadline - time.monotonic()))
        assert body["state"] == "COMPLETED", (body["stopped"], body["steps"])
        assert body["temporal_scope"]["status"] == "RECORDED"
        # the trial states what it can claim; a person activates from the packet.
        alpha_side = body["comparison"].get("alpha_without_and_with")
        assert body["standing"]["comparison"] == (
            alpha_side["standing"] if alpha_side else "NOT_APPLICABLE"
        )
        assert (body["standing"]["execution"], body["standing"]["activation"]) == (
            "SUCCEEDED",
            "NOT_ACTIVATABLE",
        )

        query = f"feature_plan_hash={plan_hash}&feature_factor_id=formula_reversal_5"
        packet = _json(live, f"/api/feature-research/review?{query}")
        assert (packet["status"], packet["state"]) == ("FEATURE_REVIEW", "NOT_ACTIVE")
        assert (packet["standing"]["contract"], packet["standing"]["activation"]) == (
            "PASSED",
            "A_PERSON_MAY_ACTIVATE",
        )
        assert packet["standing"]["comparison"] == body["standing"]["comparison"]
        assert packet["declaration"]["preprocessing_recipe"] == "ROBUST_SECTOR_NEUTRAL_Z"
        assert packet["contract"]["status"] == "PASSED", packet["contract"]
        assert packet["identity"]["moves"] == []
        assert 0 < packet["build"]["coverage"] <= 1
        assert packet["build"]["missing_share"] == pytest.approx(1 - packet["build"]["coverage"])
        assert [row["feature_trial_id"] for row in packet["trials"]] == [trial_id]
        assert packet["tried"]["workspace_formulas"] >= 1
        assert packet["active_panel"]["admitted"] is True
        activate = packet["next_requests"]["activate"]
        assert activate["operation"] == "FEATURE_ACTIVATE"
        # the listing names the factor with the requests its packet offers.
        listed = _json(live, "/api/feature-research")
        assert listed["status"] == "FEATURE_EXTENSIONS" and listed["page"] == 1
        row = next(
            v
            for v in listed["factors"]
            if (v["feature_plan_hash"], v["factor_id"]) == (plan_hash, "formula_reversal_5")
        )
        assert (row["state"], row["preprocessing_recipe"]) == (
            "NOT_ACTIVE",
            "ROBUST_SECTOR_NEUTRAL_Z",
        )
        assert row["trial"]["feature_trial_id"] == trial_id and row["trial"]["state"] == "COMPLETED"
        assert row["next_requests"]["activate"] == activate
        assert row["next_requests"]["review"] == {
            "operation": "FEATURE_REVIEW",
            "feature_plan_hash": plan_hash,
            "feature_factor_id": "formula_reversal_5",
        }
        assert "refused_plans" not in listed
        healthy_shape = set(listed)

        # Plant two malformed neighbours in the same closure store as the readable plan.
        plan_files = ops.trials.feature_builds.definitions().store.files
        corrupt_hash = fixture_digest("corrupt plan")
        mismatch_hash = fixture_digest("mismatched plan contents")
        mismatch_target = fixture_digest("mismatched plan filename")
        plan_files.write(f"{CATEGORY}/{blake3_filename(corrupt_hash)}.json", b"{")
        plan_files.write(
            f"{CATEGORY}/{blake3_filename(mismatch_target)}.json",
            json.dumps({"plan_hash": mismatch_hash}).encode(),
        )
        mixed = _json(live, "/api/feature-research")
        assert set(mixed) == healthy_shape | {"refused_plans"}
        assert (
            next(
                value
                for value in mixed["factors"]
                if (value["feature_plan_hash"], value["factor_id"])
                == (plan_hash, "formula_reversal_5")
            )
            == row
        )
        refusals = {value["feature_plan_hash"]: value for value in mixed["refused_plans"]}
        assert set(refusals) == {corrupt_hash, mismatch_target}
        assert refusals[corrupt_hash]["status"] == "REFUSED"
        assert refusals[corrupt_hash]["failure_code"].startswith(
            "feature_extension.plan_unreadable:"
        )
        assert refusals[mismatch_target]["failure_code"] == (
            "feature_research.plan_reference_mismatch"
        )
        assert refusals[mismatch_target]["next_requests"]["inputs"]["operation"] == (
            "RESEARCH_INPUTS"
        )
        assert (
            "feature controls --binding <selected-binding>" in refusals[mismatch_target]["detail"]
        )

        # the real completed trial under A cannot supply B's review or activation.
        for recipe, same_work in (("ROBUST_UNIVERSE_Z", False), ("ROBUST_SECTOR_NEUTRAL_Z", True)):
            changed = deepcopy(document)
            changed["reason"] = "Review the same formula under an explicit declaration."
            changed["edits"][0]["preprocessing_recipe"] = recipe
            other = ops.execute(Request(operation="FEATURE_CATALOG_PLAN", feature_document=changed))
            other_hash = other.get("plan_hash") or other["plan"]["plan_hash"]
            assert other_hash != plan_hash
            reviewed = ops.execute(
                Request(
                    operation="FEATURE_REVIEW",
                    feature_factor_id="formula_reversal_5",
                    feature_plan_hash=other_hash,
                )
            )
            assert reviewed["declaration"]["preprocessing_recipe"] == recipe
            if same_work:
                assert reviewed["trials"] == packet["trials"]
                assert reviewed["build"] == packet["build"]
                assert reviewed["next_requests"]["activate"]["feature_plan_hash"] == other_hash
            else:
                assert reviewed["trials"] == [] and reviewed["build"] is None
                assert reviewed["standing"]["activation"] == "HELD"
                assert "activate" not in reviewed["next_requests"]
        agent = ops.execute(
            Request(**{**activate, "operation": "FEATURE_ACTIVATE"}), caller="EXTERNAL_AUTOMATION"
        )
        assert agent["failure_code"] == "feature_extension.human_confirmation_required", agent
        assert activated_feature_specs(root) == ()
        payload = {k: v for k, v in activate.items() if k != "operation"}
        activated = _json(live, "/api/feature-research/activate", method="POST", payload=payload)
        assert activated["status"] == "ACTIVATED", activated
        assert activated["activation"]["packet_hash"] == packet["packet_hash"]
        assert [v.factor_id for v in activated_feature_specs(root)] == ["formula_reversal_5"]
        # The daily catalog takes it: the data update binds the catalog the activation made, the
        # manifest is rebound to it, and a Panel under either catalog resolves (part 3c-4).
        made = workspace_feature_catalog(root).binding.catalog_hash
        assert "formula_reversal_5" in workspace_feature_catalog(root).factor_ids
        assert installed_data_update_binding(root).feature_catalog_hash == made
        manifest = read_research_workspace_manifest(root)
        if manifest.data_update is not None:
            assert manifest.data_update.feature_catalog_hash == made
        assert feature_catalog_for(root, made) is not None
        again = _json(live, f"/api/feature-research/review?{query}")
        assert again["state"] == "ACTIVE" and "deactivate" in again["next_requests"]
        assert again["standing"]["activation"] == "ACTIVE"
        listed = _json(live, "/api/feature-research")["factors"]
        row = next(v for v in listed if v["feature_plan_hash"] == plan_hash)
        assert row["state"] == "ACTIVE"
        assert row["next_requests"]["deactivate"] == again["next_requests"]["deactivate"]
        _json(
            live,
            "/api/feature-research/deactivate",
            method="POST",
            payload={"feature_factor_id": "formula_reversal_5"},
        )
        assert activated_feature_specs(root) == ()
        shipped = installed_data_update_binding()
        assert installed_data_update_binding(root) == shipped
        manifest = read_research_workspace_manifest(root)
        if manifest.data_update is not None:
            assert manifest.data_update == shipped


def test_a_compact_prefixed_history_entry_reads_back_through_the_cli(inputs, published, capsys):
    """the printed experiment:<UUID> is accepted by history list --entry unchanged."""
    from run_alphalattice import main

    with _session(inputs):
        assert main(["--workspace", str(inputs), "history", "list"]) == 0
        shown = json.loads(capsys.readouterr().out)["data"]
        entry = next(
            row["entry_id"] for row in shown["entries"] if row["entry_id"].startswith("experiment:")
        )
        assert entry in (f"experiment:{published[0]}", f"experiment:{published[0][:12]}")
        assert (
            main(
                ["--workspace", str(inputs), "--view", "full", "history", "list", "--entry", entry]
            )
            == 0
        )
        selected = json.loads(capsys.readouterr().out)["data"]
        assert selected["entries"][0]["entry_id"] == f"experiment:{published[0]}"


def test_the_study_reads_answer_their_published_models(inputs: Path, published) -> None:
    """contract: beside a published study, each typed study read's
    answer validates against the model `alphalattice schema show` publishes for it."""

    from alphalattice.interface.local_application.answers import ANSWERS

    root = inputs
    with _session(root) as live:
        bridge = InstalledAgent(live.operations)
        for operation, fields in (
            ("EXPERIMENTS", {}),
            ("EXPERIMENT_READBACK", {"task_id": published[0]}),
            ("RESEARCH_INPUTS", {}),
            ("RESEARCH_HISTORY", {}),
        ):
            body = json.loads(
                bridge.invoke(PortfolioResearchAgentRequest(operation=operation, **fields))
            )
            assert body.get("status") != "REFUSED", (operation, body)
            ANSWERS[operation].model_validate(body)


def test_a_continuation_without_its_policy_is_told_the_field_and_the_draft(
    inputs: Path, published
) -> None:
    """regression: a continuation whose declaration lost `screening_policy` was refused
    as not installed with no way on, and one agent stopped there after 18 calls; the refusal
    names the field and what is installed, and offers the study's own draft."""

    with _session(inputs) as session:
        # A study over the input the workspace binds now: the curation test rebinds the shared
        # input, so the published fixture's study need not be draftable any more.
        task_id = _study_on_the_bound_input(session)
        draft = _json(
            session, "/api/experiments/draft", method="POST", payload={"task_id": task_id}
        )
        assert draft["status"] == "DRAFT_READY", draft
        document = draft["document"]
        del document["factor"]["screening_policy"]
        request = {key: value for key, value in draft["plan_request"].items() if key != "operation"}
        refused = _json(
            session,
            "/api/experiments/plan",
            method="POST",
            payload={**request, "experiment_document": document},
        )
    assert refused["failure_code"] == "factor_research.authoring_screening_policy_not_installed"
    assert "`factor.screening_policy`" in refused["detail"]
    assert "`BENJAMINI_YEKUTIELI_FDR`" in refused["detail"]
    assert refused["next_requests"] == {
        "draft": {"operation": "EXPERIMENT_DRAFT", "task_id": task_id}
    }


@pytest.fixture(scope="module")
def risk_seed(completed_alpha_seed, tmp_path_factory):
    """One real Risk prerequisite with the history needed to install the selected study."""
    from urllib.parse import urlencode

    from alphalattice.control.product_host.research_authoring.frozen_portfolio import (
        RISK_HISTORY_SESSIONS,
    )
    from alphalattice.investment.risk_research.experiments.window import REQUIRED_LOOKBACK_SESSIONS

    def build(root: Path) -> dict:
        alpha_case = completed_alpha_seed
        restore_seed(alpha_case[0])
        copy_workspace(alpha_case[0], root)
        with _session(root) as live:
            parent_id = next(
                row["task_id"]
                for row in _json(live, "/api/experiments")["experiments"]
                if row["kind"] == "alpha.model-development" and row["lifecycle"] == "SUCCEEDED"
            )
            alpha = _json(live, f"/api/experiments/readback?task_id={parent_id}")
            assert alpha["status"] == "EXPERIMENT_PUBLISHED", alpha
            draft = _json(
                live,
                "/api/experiments/portfolio-draft",
                method="POST",
                payload={
                    "task_id": parent_id,
                    "candidate_id": alpha["result"]["candidates"][0]["candidate_id"],
                },
            )
            assert draft["status"] == "PORTFOLIO_DRAFT_READY", draft
            document = draft["document"]
            document["portfolio"].update(RANKS)
            window = document["experiment"]["sessions"]

            binding = alpha_case[1]
            selection = {
                "research_input_id": binding.input_id,
                "input_binding_hash": binding.binding_hash,
            }
            controls = _json(
                live,
                "/api/experiments/controls?"
                + urlencode({**selection, "experiment_kind": "risk.covariance-development"}),
            )
            assert controls["status"] == "READY", controls
            risk_document = controls["template"]
            calendar = read_factor_bundle(root, binding.binding_hash).sessions
            first = calendar.index(date.fromisoformat(window["start"]))
            risk_start = first - (RISK_HISTORY_SESSIONS - REQUIRED_LOOKBACK_SESSIONS)
            assert risk_start > REQUIRED_LOOKBACK_SESSIONS
            risk_document["experiment"]["sessions"].update(
                start=calendar[risk_start].isoformat(), end=window["end"]
            )
            risk_document["experiment"]["sessions"]["as_of"] = deepcopy(window["as_of"])
            risk_plan = _json(
                live,
                "/api/experiments/plan",
                method="POST",
                payload={**selection, "experiment_document": risk_document},
            )
            assert risk_plan["status"] == "PLANNED", risk_plan
            risk_sent = _json(
                live,
                "/api/experiments/run",
                method="POST",
                payload={"experiment_plan_hash": risk_plan["plan_hash"]},
            )
            live.dispatcher.drain_for_tests(timeout=300)
            risk_task = risk_sent.get("task_id") or risk_sent["publication_task_id"]
            assert (
                _json(live, f"/api/experiments/readback?task_id={risk_task}")["status"]
                == "EXPERIMENT_PUBLISHED"
            )
            return {"document": document, "risk_task": risk_task}

    return session_workspace(tmp_path_factory, "risk_link", build)


@pytest.fixture
def risk_link(risk_seed, tmp_path):
    """Each consumer opens its own writable copy and Host."""
    from types import SimpleNamespace

    source, metadata = risk_seed
    root = copy_workspace(source, tmp_path / "risk-link" / "workspace", link_parquet=True)
    seed = read_research_workspace_manifest(root)
    current = ResearchWorkspaceManifest.research_only(
        seed.workspace_id, data_root=seed.data_root
    ).with_bindings(experiment_inputs=seed.experiment_inputs)
    publish_research_workspace_manifest(root, current)
    with LocalPortfolioWebSession.from_workspace(root) as live:
        budget = live.operations.set_cpu_budget("2", chosen_by="EXTERNAL_AUTOMATION")
        assert budget["status"] == "CPU_BUDGET" and budget["cpu_budget"] == 2
        yield SimpleNamespace(
            live=live, document=deepcopy(metadata["document"]), risk_task=metadata["risk_task"]
        )


def _planned(link, **portfolio):
    """The draft's Portfolio declaration with ``portfolio`` changed, planned."""

    from copy import deepcopy

    request = deepcopy(link.document)
    if "policy" in portfolio:  # it stands in place of the book's own ranks
        for rank in RANKS:
            del request["portfolio"][rank]
    request["portfolio"].update(portfolio)
    return _json(
        link.live, "/api/experiments/plan", method="POST", payload={"experiment_document": request}
    )


def _published(link, plan):
    """A planned Portfolio study, run and read back."""

    run = _json(
        link.live,
        "/api/experiments/run",
        method="POST",
        payload={"experiment_plan_hash": plan["plan_hash"]},
        timeout=180,
    )
    link.live.dispatcher.drain_for_tests()
    task_id = run.get("task_id") or run["publication_task_id"]
    body = _json(link.live, f"/api/experiments/readback?task_id={task_id}")
    assert body["status"] == "EXPERIMENT_PUBLISHED", (
        link.live.dispatcher.failure(UUID(task_id)) or body
    )
    return body


def _retain_sizing_sector_map(workspace, input_binding_hash):
    """Retain the bound input's Sector map in the writable test workspace."""
    from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
    from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
        PanelClosureArtifactStore,
    )
    from alphalattice.foundation.feature_engine.panels.closure_contracts import (
        SectorRevisionEntry,
        SectorRevisionMap,
    )
    from alphalattice.foundation.feature_engine.panels.feature_closure_ledger import (
        FeatureClosureLedger,
        identified,
    )
    from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
    from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository

    bundle = read_factor_bundle(workspace, input_binding_hash)
    source, artifacts = factor_input_paths(workspace, input_binding_hash)
    resolver = ArtifactResolver(artifacts)
    panel = resolver.load_feature_panel_manifest(
        resolver.feature_panel_manifest_uri(bundle.panel_snapshot_hash)
    )
    lineage = panel["safe_summary"]["lineage"]
    market = MarketDataRepository(source)
    manifest = market.load_universe_manifest_revision(lineage["manifest_revision"])
    evidence = FeatureStateRepository(market.database, market_data=market).bindable_sector_evidence(
        manifest
    )
    assert evidence is not None and evidence.sector_revision == lineage["sector_revision"]
    sector_map = identified(
        SectorRevisionMap,
        {
            "manifest_revision": manifest.revision_sha256,
            "sector_revision": evidence.sector_revision,
            "entries": tuple(SectorRevisionEntry(**entry) for entry in evidence.observations),
        },
        "map_hash",
    )
    ledger = FeatureClosureLedger(
        PanelClosureArtifactStore(ArtifactResolver(workspace / "artifacts"))
    )
    ledger.publish_sector_map(sector_map)


def _install_book_for_sizing_replay(live, book, portfolio_inputs, sessions, monkeypatch):
    """Supply a prepared Alpha refit's two projections and follow the offered install route."""
    from dataclasses import replace
    from types import SimpleNamespace

    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceModelTrainingInput,
        admit_research_workspace,
    )
    from alphalattice.control.product_host.research_authoring import frozen_portfolio
    from alphalattice.investment.alpha_research.experiments.lifecycle_authoring import (
        AlphaLifecycleResearchReceipt,
    )
    from alphalattice.investment.alpha_research.scores.product_lifecycle import (
        AlphaModelLifecycleRecipe,
    )
    from alphalattice.investment.alpha_research.scores.study_component import study_component
    from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
        PortfolioResearchSpec,
    )

    workspace = live.session.workspace
    owner = live.operations.research_strategies
    registry = live.session.task_control_registry
    lifecycle_task_id = UUID(int=1)
    component = study_component(
        plan_hash=book.alpha_program_hash,
        model_adapter_id="dynamic_panel_lightgbm",
        model_parameters=_lightgbm_parameters(),
        base_factor_ids=("mom_21",),
        target_recipe_id="CROSS_SECTIONAL_TOTAL_RETURN_STD_Z",
        training_factor_ids=("mom_21",),
    )
    task = registry.task(book.alpha_task_id).model_copy(update={"task_id": lifecycle_task_id})
    list_experiments, read_experiment, read_task = (
        owner.list_experiments,
        owner.read_experiment,
        registry.task,
    )
    (origin,) = (
        row
        for row in list_experiments()["experiments"]
        if row["task_id"] == str(book.alpha_task_id)
    )
    prepared_row = {
        **origin,
        "task_id": str(lifecycle_task_id),
        "component_recipe_id": component.component_id,
        "sessions": {"start": str(sessions[0]), "end": str(sessions[-1])},
    }
    count = len(sessions)
    projections = {
        fixture_digest(f"prepared refit projection {day}"): SimpleNamespace(
            ordered_listing_ids=portfolio_inputs.ordered_listing_ids,
            scores=portfolio_inputs.scores[index],
        )
        for index, day in enumerate(sessions)
    }
    prepared = AlphaLifecycleResearchReceipt.create(
        program_hash=prepared_row["program_hash"],
        authority_hash=fixture_digest("prepared refit authority"),
        method_binding_hash=fixture_digest("prepared refit method"),
        component_recipe_hash=component.recipe_hash,
        implementation_hash=fixture_digest("prepared refit implementation"),
        lifecycle=AlphaModelLifecycleRecipe.from_component(component),
        model_sets=(),
        projections=tuple(projections),
        projection_files=tuple(projections),
        formation_sessions=tuple(map(str, sessions)),
    )
    admission = ResearchWorkspaceModelTrainingInput(
        component_id=component.component_id,
        input_binding_hash=book.input_binding_hash,
        source_identity_hash=prepared.implementation_hash,
        authority_relative_path="artifacts/prepared-refit",
        authority_hash=prepared.authority_hash,
    )
    original = read_experiment(book.alpha_task_id)
    prepared_body = {
        **original,
        "document": {
            **original["document"],
            "experiment": {
                **original["document"]["experiment"],
                "data_snapshot_handle": admission.source_handle,
            },
            "alpha": {
                **original["document"]["alpha"],
                "component_recipe_id": component.component_id,
            },
        },
        "lifecycle_research": prepared.model_dump(mode="json"),
    }

    def read_prepared_training(path, *, expected_hash):
        assert path == workspace / admission.authority_relative_path
        assert expected_hash == admission.authority_hash
        return SimpleNamespace(component=component)

    with live.session.mutation_gate.hold():
        manifest = read_research_workspace_manifest(workspace)
        publish_research_workspace_manifest(
            workspace, manifest.with_bindings(model_training_inputs=(admission,))
        )
        _retain_sizing_sector_map(workspace, book.input_binding_hash)
    with monkeypatch.context() as fixture:
        fixture.setattr(
            owner,
            "list_experiments",
            lambda: {
                "experiments": [*list_experiments()["experiments"], prepared_row],
            },
        )
        fixture.setattr(
            owner,
            "read_experiment",
            lambda task_id: (
                prepared_body if task_id == lifecycle_task_id else read_experiment(task_id)
            ),
        )
        fixture.setattr(
            registry,
            "task",
            lambda task_id: task if task_id == lifecycle_task_id else read_task(task_id),
        )
        fixture.setattr(frozen_portfolio, "read_lifecycle_admission", read_prepared_training)
        fixture.setattr(
            frozen_portfolio, "read_lifecycle_projection", lambda _, key: projections[key]
        )
        plan = _json(
            live,
            "/api/research-strategies/plan",
            method="POST",
            payload={
                "experiment_document": {"portfolio_book": book.selection.model_dump(mode="json")}
            },
        )
        assert plan["status"] == "PLANNED", plan
        assert plan["declaration"]["alpha_task_ids"] == [str(lifecycle_task_id)]
        assert plan["declaration"]["risk_task_id"] == str(book.risk_task_id)
        prepare = plan["next_requests"]["prepare"]
        sent = _json(
            live,
            "/api/research-strategies/prepare",
            method="POST",
            payload={"experiment_plan_hash": prepare["experiment_plan_hash"]},
        )
        live.dispatcher.drain_for_tests()
        published = _json(live, f"/api/research-strategies/readback?task_id={sent['task_id']}")
        assert published["status"] == "SUCCEEDED", published
        assert published["authority"]["selected_book"] == book.model_dump(mode="json")
        offer = published["next_requests"]["install_non_default"]
        install = _json(
            live,
            "/api/research-strategies/install",
            method="POST",
            payload={"task_id": offer["task_id"]},
        )
    returns = portfolio_inputs.realized_simple_returns[:count]
    (package_id,) = install["strategy_package_ids"]
    assert install["status"] == "INSTALLED_NON_DEFAULT_RESEARCH"
    assert install["book_weight_rules"] == {package_id: "TOP_K_SCORE_RISK_COST"}
    assert install["portfolio_book"] == book.model_dump(mode="json")
    catalog = admit_research_workspace(workspace).catalog
    assert catalog is not None
    selected = catalog.select(strategy_id=package_id, score_source_mode="HISTORICAL_ARRAY_REPLAY")
    source = selected.score_source()
    sector = portfolio_inputs.sector_exposure_matrix
    anchor = portfolio_inputs.equal_weight_sector_exposure
    inputs = replace(
        portfolio_inputs,
        formation_sessions=sessions,
        scores=portfolio_inputs.scores[:count],
        decision_eligible=portfolio_inputs.decision_eligible[:count],
        execution_available=portfolio_inputs.execution_available[:count],
        realized_simple_returns=returns,
        causal_adv20=portfolio_inputs.causal_adv20[:count],
        sector_exposure_matrix=sector[:count] if sector.ndim == 3 else sector,
        equal_weight_sector_exposure=anchor[:count] if anchor.ndim == 2 else anchor,
    )
    shared = SimpleNamespace(
        formation_sessions=sessions, workspace=inputs, decision_eligible=inputs.decision_eligible
    )
    spec = PortfolioResearchSpec.create(
        strategy_package_id=package_id,
        top_k=book.top_k,
        tranche_controls=selected.package.uses_tranche_controls,
    )
    assert source.support(spec=spec).catalog_selection_width == book.top_k
    paths = {
        "omitted": {"strategy_package_id": package_id},
        "sealed": {"strategy_package_id": package_id, "top_k": book.top_k},
    }
    planned = {
        key: _json(live, "/api/plan", method="POST", payload={"spec": document})
        for key, document in paths.items()
    }
    assert "run" in planned["omitted"]["next_requests"], planned["omitted"]
    assert "run" in planned["sealed"]["next_requests"], planned["sealed"]
    assert planned["omitted"]["next_requests"]["run"]["spec"]["top_k"] == book.top_k
    assert planned["omitted"]["spec_hash"] == planned["sealed"]["spec_hash"]
    status, _, refusal = _request(
        live,
        "/api/plan",
        method="POST",
        payload={"spec": {"strategy_package_id": package_id, "top_k": 35}},
    )
    assert (status, json.loads(refusal)["refused"]) == (
        400,
        "portfolio_application.post_observed_controls_frozen",
    )

    return source.resolve_components(shared=shared, spec=spec), inputs


def test_a_portfolio_study_weighs_by_a_linked_risk_studys_volatility(risk_link):
    """A portfolio study weighs by a linked risk study's volatility."""

    link = risk_link
    refused = _planned(link, weight_rule="iv1")
    assert refused["failure_code"] == "portfolio_research.risk_study_required", refused
    source = link.document["portfolio"]
    assert refused["next_requests"] == {
        "portfolio_draft": {
            "operation": "EXPERIMENT_PORTFOLIO_DRAFT",
            "task_id": source["alpha_task_id"],
            "candidate_id": source["candidate_id"],
        }
    }, refused
    unread = _planned(link, risk_task_id=link.risk_task)
    assert unread["failure_code"] == "portfolio_research.risk_study_unread", unread
    weighed = _planned(link, weight_rule="iv1", risk_task_id=link.risk_task)
    assert weighed["status"] == "PLANNED", weighed
    assert (
        weighed["execution_preview"]["risk_disposition"]
        == "INVERSE_VOLATILITY_FROM_THE_LINKED_RISK_STUDY"
    )
    body = _published(link, weighed)
    source = body["portfolio_source"]
    assert source["risk_task_id"] == link.risk_task and source["risk_surface_hash"]
    # An unlinked study carries no risk surface (test_completed_alpha_hands_off_to_portfolio_
    # without_refitting), and iv1 weighs apart from and more concentrated than equal weight at
    # its owner (test_tranche_book.py::test_inverse_volatility_exponents_differ_and_equal_
    # weight_ignores_risk), so no second, equal-weight study is published here.


# A list under forty names is refused the exit rank a policy never sets.
@pytest.mark.parametrize("input_seed", ["sufficient"], indirect=True)
def test_a_portfolio_study_runs_a_catalog_policy_on_a_linked_risk_studys_covariance(
    risk_link, monkeypatch
):
    """A portfolio study runs a catalog policy on a linked risk study's covariance."""

    import numpy as np

    link, task = risk_link, risk_link.risk_task
    minimum = {"family": "TOP_K_MINIMUM_VARIANCE", "top_k": 10, "maximum_weight": 0.2}
    conflict = _planned(link, policy=minimum, weight_rule="iv1", risk_task_id=task)
    assert conflict["failure_code"] == "portfolio_research.policy_book_conflict", conflict
    assert conflict["fields"] == [["portfolio", "policy"]]
    draft = conflict["next_requests"]["portfolio_draft"]
    assert draft["operation"] == "EXPERIMENT_PORTFOLIO_DRAFT"
    assert draft["task_id"] == link.document["portfolio"]["alpha_task_id"]
    unlinked = _planned(link, policy=minimum)
    assert unlinked["failure_code"] == "portfolio_research.risk_study_required", unlinked
    wide = _planned(link, policy={**minimum, "top_k": 100_000}, risk_task_id=task)
    assert wide["failure_code"] == "portfolio_research.top_k_exceeds_universe", wide
    assert 0 < wide["expected"]["portfolio.policy.top_k"]["maximum"] < 100_000, wide
    thin = _planned(link, policy={**minimum, "maximum_weight": 0.01}, risk_task_id=task)
    assert thin["failure_code"] == "portfolio_research.policy_cap_infeasible", thin

    plan = _planned(link, policy=minimum, risk_task_id=task)
    assert plan["status"] == "PLANNED", plan
    preview = plan["execution_preview"]
    assert preview["risk_disposition"] == "COVARIANCE_FROM_THE_LINKED_RISK_STUDY"
    assert preview["solver_calls"] == preview["score_session_count"]
    variance = _published(link, plan)
    assert variance["receipt"]["spec"]["policy"]["family"] == "TOP_K_MINIMUM_VARIANCE"
    tranche = {"top_k", "tranches", "exit_rank", "weight_rule"}
    assert not tranche & set(variance["receipt"]["spec"]), variance["receipt"]["spec"]
    held = [w for w in variance["position"]["weights"] if w > 1e-9]
    assert 0 < len(held) <= 10 and max(held) <= 0.2 + 1e-6
    costed = _published(
        link,
        _planned(
            link,
            policy={
                "family": "TOP_K_SCORE_RISK_COST",
                "top_k": 10,
                "maximum_weight": 0.2,
                "risk_aversion": 10.0,
                "turnover_regularization": 0.001,
            },
            risk_task_id=task,
        ),
    )
    # Two objectives on one covariance and one score lane hold two books.
    assert costed["position"]["weights"] != variance["position"]["weights"]
    # The selection follows the published low-turnover recipe, not the editable draft
    # or a different receipt on the same input. This fixture has no refit of its Alpha yet.
    install = costed["next_requests"].get("install_selected_book")
    assert install is not None
    assert install["operation"] == "RESEARCH_STRATEGY_PLAN"
    document = install["experiment_document"]
    assert document == {
        "portfolio_book": {
            "task_id": costed["task_id"],
            "receipt_hash": costed["receipt"]["receipt_hash"],
        }
    }
    wait_for_lifecycle = _json(
        link.live,
        "/api/research-strategies/plan",
        method="POST",
        payload={"experiment_document": document},
    )
    assert wait_for_lifecycle["failure_code"] == (
        "research_strategy.portfolio_lifecycle_parent_required"
    ), wait_for_lifecycle
    assert wait_for_lifecycle["portfolio_book"] == document["portfolio_book"]
    assert wait_for_lifecycle["next_requests"]

    from alphalattice.capabilities.portfolio_backtesting.segments import (
        run_portfolio_walk_forward_segment,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.research_experiment import (
        PortfolioBookSelection,
        PortfolioReplayReceipt,
    )
    from alphalattice.investment.portfolio_strategy_lab.application.tranche_book_execution import (
        open_component_book,
    )

    receipt = PortfolioReplayReceipt.model_validate(costed["receipt"])
    book = receipt.selected_book(PortfolioBookSelection.model_validate(document["portfolio_book"]))
    alpha = receipt.source
    replay, _ = link.live.operations.experiments._prepare_portfolio(
        UUID(alpha.alpha_task_id), alpha.candidate_id, costed["document"]
    )
    inputs = replay.executor.inputs(link.live.session.workspace)
    sessions = inputs.formation_sessions[:2]
    assert len(sessions) == 2 and set(sessions) <= set(alpha.score_sessions)
    expected = [
        _json(
            link.live,
            f"/api/experiments/readback?task_id={costed['task_id']}&portfolio_session={session}",
        )["position"]
        for session in sessions
    ]
    resolution, installed_inputs = _install_book_for_sizing_replay(
        link.live, book, inputs, sessions, monkeypatch
    )
    opening = open_component_book(
        resolution.components,
        initial_sleeve_weights=None,
        schedule_offset=0,
        formation_sessions=sessions,
    )
    segment = run_portfolio_walk_forward_segment(
        workspace=installed_inputs,
        decision_provider=opening,
        start_index=0,
        stop_index=len(sessions),
        reference_mark=inputs.reference_mark,
    )
    assert opening.consumed_risk_projection_hashes == (book.risk_surface_hash,)
    for index, compared in enumerate(expected):
        np.testing.assert_array_equal(
            opening.target_weights_by_formation[index], compared["targets"]
        )
        np.testing.assert_array_equal(segment.executed_weights[index], compared["weights"])


def test_the_portfolio_draft_offers_the_weight_rules_risk_studies_and_policies(risk_link):
    """requirement: the draft offers the weight rule, the completed Risk
    studies on its research input and the catalog's families, each family's fields shown by
    `when` with the catalog's own bounds, so the Lab authors what PLAN admits without YAML."""

    link = risk_link
    source = link.document["portfolio"]
    draft = _json(
        link.live,
        "/api/experiments/portfolio-draft",
        method="POST",
        payload={"task_id": source["alpha_task_id"], "candidate_id": source["candidate_id"]},
    )
    assert draft["status"] == "PORTFOLIO_DRAFT_READY", draft
    controls = {tuple(value["path"]): value for value in draft["controls"]}
    assert controls[("portfolio", "weight_rule")]["options"] == ["ew", "iv1", "iv2"]
    assert controls[("portfolio", "risk_task_id")]["options"] == [link.risk_task]
    families = controls[("portfolio", "policy", "family")]["options"]
    assert families == [
        "TOP_K_EQUAL_WEIGHT",
        "TOP_K_MINIMUM_VARIANCE",
        "TOP_K_SCORE_RISK_COST",
        "SECTOR_DEVIATION_PENALTY",
    ]
    top_k = controls[("portfolio", "policy", "top_k")]
    assert top_k["when"] == [{"path": ["portfolio", "policy", "family"], "values": families}]
    assert (top_k["min"], top_k["step"]) == (1, 1) and top_k["max"] >= 1
    weight = controls[("portfolio", "policy", "maximum_weight")]
    assert (weight["min"], weight["min_exclusive"], weight["max"], weight["step"]) == (
        0.0,
        True,
        1.0,
        "any",
    )
    penalty = controls[("portfolio", "policy", "sector_deviation_penalty")]
    assert penalty["when"][0]["values"] == ["SECTOR_DEVIATION_PENALTY"]
    selected = draft["next_requests"]["plan_selected_book"]["experiment_document"]
    assert selected["portfolio_book"] == draft["document"]["portfolio"]
    selected["portfolio_book"].update(weight_rule="mu.iv2", risk_task_id=link.risk_task)
    awaiting = _json(
        link.live,
        "/api/research-strategies/plan",
        method="POST",
        payload={"experiment_document": selected},
    )
    assert awaiting["failure_code"] == "research_strategy.portfolio_lifecycle_parent_required"
    assert awaiting["portfolio_book"]["weight_rule"] == "mu.iv2"


def test_a_portfolio_draft_offers_only_risk_choices_its_reader_admits(
    risk_seed, tmp_path, monkeypatch
):
    """regression (class): a scoped or incomplete Risk read is not offered for
    sizing; an integrity failure remains a named refusal, rather than disappearing."""

    source, metadata = risk_seed
    root = copy_workspace(source, tmp_path / "workspace", link_parquet=True)
    try:
        with _session(root) as live:
            experiments = live.operations.experiments
            original_read = experiments.readback
            risk_task = metadata["risk_task"]
            source_portfolio = metadata["document"]["portfolio"]
            payload = {
                "task_id": source_portfolio["alpha_task_id"],
                "candidate_id": source_portfolio["candidate_id"],
            }
            task_count = len(live.session.task_control_registry.tasks())

            for cause in ("accepted", "scoped", "missing_input", "incomplete", "integrity"):

                def read(task_id, *args, _cause=cause, **kwargs):
                    if str(task_id) != risk_task:
                        return original_read(task_id, *args, **kwargs)
                    if _cause == "integrity":
                        raise AuthoringError("risk_research.covariance_chunk_identity_invalid")
                    body = deepcopy(original_read(task_id, *args, **kwargs))
                    if _cause == "scoped":
                        body["risk_surface"]["scope_surfaces"] = [body["risk_surface"].copy()]
                    elif _cause == "missing_input":
                        body.pop("risk_input")
                    elif _cause == "incomplete":
                        body["status"] = "BLOCKED"
                    return body

                # A public verified-reader port supplies these metadata cases; no
                # numerical artifact, scientific bound or stored result changes.
                monkeypatch.setattr(experiments, "readback", read)
                draft = _json(
                    live, "/api/experiments/portfolio-draft", method="POST", payload=payload
                )
                if cause == "integrity":
                    assert draft["status"] == "REFUSED", draft
                    assert (
                        draft["failure_code"] == "risk_research.covariance_chunk_identity_invalid"
                    )
                else:
                    assert draft["status"] == "PORTFOLIO_DRAFT_READY", draft
                    control = next(
                        row
                        for row in draft["controls"]
                        if row["path"] == ["portfolio", "risk_task_id"]
                    )
                    assert control["options"] == ([risk_task] if cause == "accepted" else [])
                assert len(live.session.task_control_registry.tasks()) == task_count
    finally:
        gc.collect()
        if root.exists():
            assert root.resolve().is_relative_to(tmp_path.resolve())
            shutil.rmtree(root)


def test_cli_wait_reads_a_real_alpha_task_whose_child_cannot_start(
    alpha_case, monkeypatch, tmp_path, capsys
):
    """OP4/OP18: inject at OS child start, run the real CLI, read stop and legal recovery."""

    from alphalattice.control.task_control.child import ChildInterrupted, run_in_child
    from run_alphalattice import main

    root = alpha_case[0]
    with _session(root) as live:
        payload = _alpha_payload(alpha_case, parameters={"family": "ridge", "alpha": 1.61})
        plan = _json(live, "/api/experiments/plan", method="POST", payload=payload)
        assert plan["status"] == "PLANNED", plan
        with pytest.raises(ChildInterrupted):
            run_in_child("devtools.testing.child_targets:exit_at_start", {})
        request = tmp_path / "run.json"
        request.write_text(
            json.dumps({"operation": "EXPERIMENT_RUN", "experiment_plan_hash": plan["plan_hash"]}),
            encoding="utf-8",
        )
        attempts = []

        def cannot_start(process):
            attempts.append(process.name)
            raise OSError(1455, "fixture paging file too small")

        with monkeypatch.context() as patch:
            patch.setattr(multiprocessing.get_context("spawn").Process, "start", cannot_start)
            code = main(
                [
                    "--workspace",
                    str(root),
                    "--view",
                    "full",
                    "request",
                    "--file",
                    str(request),
                    "--wait",
                    "--max-wait",
                    "30",
                ]
            )
        output = capsys.readouterr().out
        answer = json.loads(output)
        # The answer, never the caller's clock, proves the refusal came before the wait's cap:
        # a follower that waits out --max-wait answers MAX_WAIT_REACHED, not this refusal.
        assert (code, answer["outcome"]) == (2, "REFUSED"), answer
        assert answer["failure_code"] == "task_control.child_start_failed", answer
        assert attempts and "MAX_WAIT" not in output, answer
        assert "operating system" in answer["detail"] and answer["next_requests"]
        assert "fixture paging file" not in output
        task_id = answer["data"]["task_id"]
        assert main(["--workspace", str(root), "--view", "full", "task", "show", task_id]) == 2
        shown = json.loads(capsys.readouterr().out)
        assert shown["data"]["lifecycle"] == "RECOVERY_REQUIRED"
        assert shown["data"]["latest_failure_code"] == "task_control.child_start_failed"
        request.write_text(json.dumps(answer["next_requests"]["recovery"]), encoding="utf-8")
        assert (
            main(["--workspace", str(root), "--view", "full", "request", "--file", str(request)])
            == 3
        )
        recovery = json.loads(capsys.readouterr().out)["data"]
        assert recovery["stop"]["code"] == "task_control.child_start_failed"
        assert "operating system" in recovery["stop"]["detail"]
        assert any(a["action"] == "RECOVER" and a["available"] for a in recovery["actions"])
