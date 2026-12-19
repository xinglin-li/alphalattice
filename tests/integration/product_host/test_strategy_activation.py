"""Activation runs an installed reviewed strategy forward (LS1; OW12).

The current product prepares its installed Rebound Return Book on the sufficient data set.
Offline: the research update decides the sessions the workspace's data already covers, and its
data step needs no source for them, which a provider refusing every fetch proves.
"""

from __future__ import annotations

import gc
import json
import logging
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import Context
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from threading import Barrier, current_thread
from typing import Any
from uuid import UUID

import pytest

from alphalattice.capabilities.alpha_modeling.runtime.service import AlphaModelRuntimeService
from alphalattice.control.data_platform.maintenance.registry import (
    DuckDbWorkspaceMaintenanceRegistry,
)
from alphalattice.control.product_host.composition.local_web_session import (
    LocalPortfolioWebSession,
)
from alphalattice.control.product_host.composition.plain_refusals import explain
from alphalattice.control.task_control.contracts import TaskRecord
from alphalattice.control.workspace_runtime.content_store import ContentAddressedStore
from alphalattice.interface.local_application.cli import main
from alphalattice.interface.local_application.cli_contract import error_projection
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
    PortfolioResearchRequestDocument,
)
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.investment.portfolio_strategy_lab.application.task import (
    PORTFOLIO_PUBLIC_TASK_KIND,
    portfolio_research_task_input,
)
from alphalattice.kernel.execution.events import EVENTS
from alphalattice.kernel.identity import blake3_filename
from devtools.evaluation.golden_workspaces import remove_tree
from tests._support.alternative_evidence_desk_fixtures import (
    review_on_the_store as review_on_the_store,
)
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.activated_copy import (
    PACKAGE,
    end_preparation_goal,
    forward_copy,
    lifecycle_settled,
)
from tests.portfolio_strategy_lab.activation_review_support import (
    activation_cli,
    publish_activation_review,
)
from tests.portfolio_strategy_lab.host_requests import (
    _activation_result,
    _json,
    _request,
    with_lifecycle,
)
from tests.workspace_maintenance.local_data_provider import HeldDataProvider

HELD_DATA_CLOCK = datetime(2026, 9, 11, tzinfo=UTC)
SETTLE_SECONDS = 360
"""The bound of every wait on a Task reaching its provider stop or its end, sized for a full
run's load (1217-T1-1)."""


def provider_stopped(live) -> TaskRecord:
    """Activation's update attempt, once it stands at its provider stop (1217-T1-1): its Task, read
    by its identity, has left QUEUED and RUNNING and its command no longer runs. It waits on the
    dispatcher's event for that Task alone, published when its command returns, within
    SETTLE_SECONDS; no other work holds it and no tick rescans the registry."""
    registry = live.session.task_control_registry
    (attempt,) = [t.task_id for t in registry.tasks() if t.task_kind == ADVANCEMENT_TASK_KIND]
    deadline = time.monotonic() + SETTLE_SECONDS
    with EVENTS.subscribed(("task", str(attempt))) as returned:  # before the read it is about
        heard = 0
        while (task := registry.task(attempt)).lifecycle.value in {"QUEUED", "RUNNING"} or (
            live.dispatcher.command_running(attempt)
        ):
            left = deadline - time.monotonic()
            heard = returned.wait(heard, timeout=max(left, 0.001), what=f"update attempt {attempt}")
        return task


@pytest.mark.usefixtures("review_on_the_store")
def test_history_retains_readable_cro_metadata_beside_a_corrupt_peer(tmp_path, monkeypatch):
    """OP4/EV: one bad publication cannot hide peers or become a claim of no review."""
    from alphalattice.control.product_host.composition.evidence_review_projection import (
        EvidenceCroProjector,
    )
    from alphalattice.interface.local_application.answers import answer_problem
    from alphalattice.oversight.chief_risk_officer.decision.portfolio_review import (
        PortfolioReviewPublication,
    )
    from tests.alternative_evidence_desk.review_http_support import build_authority
    from tests.portfolio_strategy_lab.activation_review_support import activation_review_host

    with activation_review_host(
        tmp_path / "workspace",
        review_authority_for_report=lambda report: build_authority(
            tmp_path=tmp_path, report=report
        ),
    ) as book:
        live = book.live
        view = publish_activation_review(live, book.result_hash)
        store = live.review.review_publications.store
        bad_identity = fixture_digest("unreadable CRO review publication")
        corrupt = store.root / "cro-review-publications" / f"{blake3_filename(bad_identity)}.json"
        corrupt.write_text("{", encoding="utf-8")

        def no_full_read(*_args, **_kwargs):
            raise AssertionError("History metadata opened a full Evidence or CRO read")

        with monkeypatch.context() as metadata:
            metadata.setattr(EvidenceCroProjector, "projection", no_full_read)
            metadata.setattr(live.review.review_publications, "read", no_full_read)
            history = _json(live, "/api/research-history?history_limit=50")
        assert history["status"] == "PARTIAL_METADATA_READBACK"
        assert answer_problem("RESEARCH_HISTORY", history) is None
        healthy = next(
            row
            for row in history["entries"]
            if row["entry_id"] == f"review:{view.publication.publication_hash}"
        )
        assert healthy["book_summary"]["state"] == "NOT_READ"
        assert healthy["book_summary"]["next_requests"]["review"] == {
            "operation": "EVIDENCE_CRO",
            "result_hash": book.result_hash,
        }
        blocked = next(
            row for row in history["blocked_entries"] if row["record_id"] == bad_identity
        )
        assert blocked["entry_id"] == f"review:{bad_identity}" and blocked["status"] == "REFUSED"
        assert blocked["failure_code"] and blocked["detail"]
        assert blocked["next_requests"] == {
            "workspace": {"operation": "WORKSPACE_SHOW"},
            "backups": {"operation": "WORKSPACE_BACKUPS"},
        }
        # Discovery is partial; the scientific store's original strict collection remains strict.
        with pytest.raises(ValueError):
            store.values("cro-review-publications", PortfolioReviewPublication)


class _NoFetch:
    """A provider that refuses every fetch: the store holds each session the update reaches."""

    name = "yfinance"

    def __getattr__(self, call: str) -> object:
        raise AssertionError(f"the data step fetched ({call}) a session the store holds")


@pytest.mark.real_evidence
@pytest.mark.untyped_failure
def test_a_reviewed_research_book_runs_forward_when_a_person_activates_it(
    tmp_path: Path, book_under_review: Path, monkeypatch, capsys
) -> None:
    """Activation reuses sealed studies and publishes their held sessions through a real update."""
    from alphalattice.capabilities.domain_contracts.spans import absorb, collect, readout
    from alphalattice.interface.local_application.client import LocalResearchClient

    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")

    def no_fit(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("an activation and the sessions its studies scored fit no model")

    monkeypatch.setattr(AlphaModelRuntimeService, "fit", no_fit)
    workspace = book_under_review
    (workspace / "runtime/local-research-connection.json").unlink(missing_ok=True)
    live = LocalPortfolioWebSession.from_workspace(workspace, clock=lambda: HELD_DATA_CLOCK)
    live.data_provider = _NoFetch()
    live.start()
    try:
        end_preparation_goal(live)
        operations = live.operations
        books = [
            task
            for task in live.session.task_control_registry.tasks()
            if task.task_kind == PORTFOLIO_PUBLIC_TASK_KIND
            and task.lifecycle.value == "SUCCEEDED"
            and portfolio_research_task_input(task).selected_strategy_package_id == PACKAGE
        ]
        assert books, "the prepared workspace holds no completed Rebound Return Book"
        book = str(max(books, key=lambda task: task.admitted_at).task_id)
        controls = operations.execute(
            PortfolioResearchOperationRequest(operation="CONTROLS", strategy_package_id=PACKAGE)
        )
        if controls["activation"]["status"] == "ACTIVE":
            stopped = _json(
                live,
                "/api/strategy/deactivate",
                method="POST",
                payload={"strategy_package_id": PACKAGE},
            )
            assert stopped["status"] == "DEACTIVATED", stopped
        offered = operations.execute(
            PortfolioResearchOperationRequest(operation="CONTROLS", strategy_package_id=PACKAGE)
        )["activation"]
        assert offered["next_requests"] == {
            "activate": {"operation": "STRATEGY_ACTIVATE", "task_id": book}
        }, offered
        recorded = live.application.pipeline.find_for_task(UUID(book))
        assert recorded is not None
        report = activation_cli(live, capsys, "result", "show", recorded.result_hash)
        review_standing = report["review_standing"]
        assert review_standing["book_selector"] == {"result_hash": recorded.result_hash}
        assert offered["review_standing"] == review_standing
        holdings = offered["review_holdings"]
        assert holdings["claim"] == "BOOK_LAST_HOLDINGS_NOT_NEXT_POSITIONS"
        assert holdings["book_task_id"] == book
        assert holdings["formation_session"] == report["book"]["formation_session"]
        assert holdings["entry_session"] > holdings["formation_session"]
        assert holdings["held_count"] == len(holdings["positions"]) > 0
        assert {row["listing_id"]: row["weight"] for row in holdings["positions"]} == {
            row["listing_id"]: row["weight"]
            for row in report["book"]["positions"]
            if row["weight"] != "0.000%"
        }
        shown = operations.execute(PortfolioResearchOperationRequest(operation="WORKSPACE_SHOW"))
        (forward,) = [i for i in shown["intents"] if i.get("strategy_package_id") == PACKAGE]
        assert (forward["flow"], forward["activation"], forward["next_requests"]) == (
            "RUN_FORWARD",
            offered,
            {"books": {"operation": "CONTROLS", "strategy_package_id": PACKAGE}},
        )
        book_controls = LocalResearchClient(workspace).request(forward["next_requests"]["books"])
        assert book_controls["strategy_package_id"] == PACKAGE
        assert book_controls["activation"] == offered
        daily = _json(live, "/api/research-update/automation")
        assert PACKAGE not in [row["strategy_package_id"] for row in daily["runs_forward"]]
        status, _headers, body = _request(
            live,
            "/api/research-update/automation",
            method="POST",
            payload={"automation_enabled": True, "automation_package_ids": [PACKAGE]},
        )
        # The refusal reads through the registered projection the HTTP seam answers with, so a
        # field the projection later registers moves both sides together (1205-T1-6).
        refused = {"refused": "research_update.automation_package_not_installed"}
        assert (status, json.loads(body)) == (400, {**refused, **error_projection(refused)})
        recovery = operations.execute(
            PortfolioResearchOperationRequest(
                **explain("research_update.automation_package_not_installed")["next_requests"][
                    "automation"
                ]
            )
        )
        assert recovery["runs_forward"] == daily["runs_forward"]
        assert operations.scoring is not None and operations.research_updates is not None
        completed = operations.scoring.additional_publications
        assert completed is not None
        plan_update = operations.research_updates.plan

        def certify_twice(publications, opened):
            def certify():
                with collect() as certification:
                    value = completed(publications, opened)
                return value, readout(certification)

            result, first = Context().run(certify)
            absorb(first)
            absorb(Context().run(certify)[1])
            return result

        def completed_budget(ledger):
            observed = sum(
                row["count"]
                for row in readout(ledger)["spans"]
                if (row["category"], row["detail"]) == ("verify", "completed_scores")
            )
            assert observed == 1, (
                f"COUNT STOP op=completed_scores observed={observed} budget=1 "
                "way_on=retain_request_certification"
            )

        def counted_plan(package_id, target=None):
            for planted in (True, False):
                with monkeypatch.context() as probe:
                    if planted:
                        probe.setattr(operations.scoring, "additional_publications", certify_twice)
                    with collect() as ledger:
                        plan = plan_update(package_id, target)
                    if planted:
                        with pytest.raises(AssertionError, match="COUNT STOP") as excess:
                            completed_budget(ledger)
                        assert "observed=0 " not in str(excess.value)
                    else:
                        completed_budget(ledger)
            return plan

        from alphalattice.investment.alpha_research.publication.artifacts import (
            AlphaCurrentArtifactStore,
        )

        def decoded_all(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("activation decoded every observation value to bind its grant")

        with monkeypatch.context() as counted:
            counted.setattr(operations.research_updates, "plan", counted_plan)
            # Activation proves each observation part once, in its admission's check; the grant
            # binds the ids the observations' snapshot names.
            counted.setattr(AlphaCurrentArtifactStore, "load_frozen_observations", decoded_all)
            activated = _activation_result(live, book)
        assert activated["status"] == "ACTIVATED", activated
        assert set(activated["stage_seconds"]) == {"book", "models", "seed", "checkpoint", "bind"}
        assert activated["review_standing"] == review_standing
        assert activated["strategy_dates"]["information_cutoff"] == "2026-09-10"
        assert (
            activated["strategy_dates"]["forward_book_first_decided_session"]
            == activated["next_decision_session"]
        )
        assert activated["strategy_dates"]["forward_book_start_basis"] == "ACTIVE"
        assert activated["strategy_dates"]["first_actionable_session"] > "2026-09-10"
        actionable_source = activated["strategy_dates"]["first_actionable_source"]
        assert datetime.fromisoformat(actionable_source["entry_at"]) > datetime.fromisoformat(
            actionable_source["activated_at"]
        )
        replay = activated["strategy_dates"]["replayed_in_sample_forward_sessions"]
        assert (replay["count"], replay["first_session"], replay["last_session"]) == (
            2,
            "2026-09-09",
            "2026-09-10",
        )
        renewals = activated["strategy_dates"]["model_renewals"]["components"]
        assert renewals and all(r["next_fit_vintage"] == "2026-10" for r in renewals)
        assert activated["fit_calls"] == 0
        assert activated["next_decision_session"] == "2026-09-09"
        assert all(model["reused_fits"] > 0 for model in activated["models"]), activated
        assert activated["calibration_seed_hash"] is not None
        again = _json(live, "/api/strategy/activate", method="POST", payload={"task_id": book})
        assert again["failure_code"] == "strategy_activation.already_active", again
        controls = operations.execute(
            PortfolioResearchOperationRequest(operation="CONTROLS", strategy_package_id=PACKAGE)
        )
        state = controls["activation"]
        assert state["status"] == "ACTIVE" and state["book_task_id"] == book
        # regression (a lead's Daily): a strategy that runs forward offers its date's update plan,
        # so the lead plans with its own verb, not the book's preview through a raw request.
        assert controls["next_requests"]["update"] == {
            "operation": "RESEARCH_UPDATE_PLAN",
            "strategy_package_id": PACKAGE,
        }
        recorded = live.application.pipeline.find_for_task(UUID(book))
        assert recorded is not None
        assert (
            main(
                [
                    "--workspace",
                    str(workspace),
                    "--view",
                    "full",
                    "result",
                    "show",
                    recorded.result_hash,
                ],
                serve=lambda _: 99,
            )
            == 0
        )
        readback = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"]
        assert readback["strategy_dates"]["information_cutoff"] == "2026-09-10"
        assert readback["strategy_dates"]["book_sessions_after_cutoff"]["count"] == 0
        assert readback["strategy_dates"]["book_sessions_after_cutoff"]["first_session"] is None
        assert (
            main(
                [
                    "--workspace",
                    str(workspace),
                    "--view",
                    "full",
                    "result",
                    "show",
                    recorded.result_hash,
                    "--session",
                    "2026-09-08",
                ],
                serve=lambda _: 99,
            )
            == 0
        )
        positioned = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"]
        assert positioned["strategy_dates"] == readback["strategy_dates"]
        assert positioned["reading_context"]["strategy"]["strategy_id"] == PACKAGE
        assert state["next_requests"] == {
            "deactivate": {"operation": "STRATEGY_DEACTIVATE", "strategy_package_id": PACKAGE}
        }
        daily = _json(live, "/api/research-update/automation")
        (row,) = [row for row in daily["runs_forward"] if row["strategy_package_id"] == PACKAGE]
        assert (row["status"], row["book_task_id"]) == ("ACTIVE", book)
        assert row["first_forward_session"] == "2026-09-09"
        assert PACKAGE in daily["next_requests"]["enable"]["automation_package_ids"]
        assert operations.automation is not None and PACKAGE in operations.automation.installed
        plan = operations.execute(
            PortfolioResearchOperationRequest(
                operation="RESEARCH_UPDATE_PLAN",
                strategy_package_id=PACKAGE,
                observed_through="2026-09-10",
            ),
            caller="EXTERNAL_AUTOMATION",
        )
        assert plan["status"] == "PLANNED", plan
        assert plan["decision_sessions"] == ["2026-09-09", "2026-09-10"]
        assert plan["target_session"] == "2026-09-10"
        assert plan["update_plan_hash"] == activated["update"]["plan"]["update_plan_hash"]
        assert plan["next_requests"] == {
            "run": {
                "operation": "RESEARCH_UPDATE_RUN",
                "update_plan_hash": plan["update_plan_hash"],
            }
        }
        shown = operations.execute(PortfolioResearchOperationRequest(operation="WORKSPACE_SHOW"))
        (forward,) = [i for i in shown["intents"] if i.get("strategy_package_id") == PACKAGE]
        assert forward["activation"]["status"] == "ACTIVE"
        assert forward["next_requests"] == {
            "update": {"operation": "RESEARCH_UPDATE_PLAN", "strategy_package_id": PACKAGE}
        }
        sent = activated["update"]["run"]
        assert sent["status"] == "ADMITTED", sent
        assert lifecycle_settled(live, str(sent["task_id"])) == "SUCCEEDED"
        assert operations.activations is not None and operations.research_updates is not None
        read_task = PortfolioResearchOperationRequest(
            operation="RESEARCH_UPDATE_READBACK", task_id=UUID(str(sent["task_id"]))
        )
        door = PortfolioResearchOperationRequest(operation="RESEARCH_UPDATE_AUTOMATION_READBACK")
        why = "Automation metadata opened full review/update readback"
        gate, caller = Barrier(2, timeout=30), current_thread()
        first = True

        def read_metadata():
            gate.wait()
            return operations.execute(door)

        def guard(read):
            def checked(*args, **kwargs):
                nonlocal first
                assert current_thread() is not metadata, why
                if current_thread() is caller and first:
                    first = False
                    gate.wait()
                return read(*args, **kwargs)

            return checked

        with ThreadPoolExecutor(max_workers=1) as reader, monkeypatch.context() as probe:
            metadata = reader.submit(current_thread).result(timeout=30)
            # A sealed update's full readback is answered by its owner or, once verified, by the
            # Host's held copy (`readbacks.book`), which every read of it enters; the caller's
            # read meets the gate there even when its owner is never called again.
            for owner, method in (
                (operations.activations, "read_review"),
                (operations.research_updates, "readback"),
                (operations.readbacks, "book"),
            ):
                probe.setattr(owner, method, guard(getattr(owner, method)))
            daily = reader.submit(read_metadata)
            result = operations.execute(read_task, caller="EXTERNAL_AUTOMATION")
            daily = daily.result(timeout=30)
            assert result["status"] == "PROPOSAL_PUBLISHED", result
            probe.setattr(operations.automation, "readback", lambda: operations.execute(read_task))
            with pytest.raises(AssertionError, match=why):
                reader.submit(operations.execute, door).result(timeout=30)
        (running,) = [row for row in daily["runs_forward"] if row["strategy_package_id"] == PACKAGE]
        latest = running["latest_update"]
        assert "review_standing" not in running
        assert latest["task_id"] == str(sent["task_id"]) and latest["lifecycle"] == "SUCCEEDED"
        assert latest["verification"] == "METADATA_ONLY_SELECTED_READBACK_VERIFIES_DESCENDANTS"
        assert latest["target_session"] == result["update"]["target_session"]
        assert latest["claim"] == result["publication"]["claim"]
        assert latest["review_selector"] == result["review_selector"]
        assert latest["next_requests"]["readback"] == {
            "operation": "RESEARCH_UPDATE_READBACK",
            "task_id": str(sent["task_id"]),
        }

        proposal = result["publication"]["pending_proposal"]
        assert proposal["schedule"]["formation_session"] == "2026-09-10"
        assert proposal["schedule"]["entry_session"] == "2026-09-11"
        assert datetime.fromisoformat(
            proposal["schedule"]["formation_close_at"]
        ) < datetime.fromisoformat(proposal["schedule"]["entry_open_at"])
        assert any(weight > 0 for weight in proposal["estimated_weights"])
        offered_preview = result["next_requests"]["evidence_preview"]
        assert offered_preview == {"operation": "EVIDENCE_PREVIEW", **result["review_selector"]}
        preview = operations.execute(
            PortfolioResearchRequestDocument.model_validate(offered_preview).to_operation_request(),
            caller="EXTERNAL_AUTOMATION",
        )
        assert preview["status"] == "EVIDENCE_PREREQUISITES_MISSING", preview
        assert preview["failure_code"] == "REFUSED_NO_ADMITTED_EVIDENCE_AUTHORITY", preview

        def score_plan(session: str, component: str | None) -> dict[str, object]:
            return operations.execute(
                PortfolioResearchOperationRequest(
                    operation="STRATEGY_SCORE_PLAN",
                    strategy_package_id=PACKAGE,
                    formation_session=session,
                    component_id=component,
                ),
                caller="EXTERNAL_AUTOMATION",
            )

        component = None
        first = score_plan("2026-09-09", component)
        if str(first.get("failure_code", "")).startswith("strategy_score.component_required:"):
            component = str(first["failure_code"]).split(":", 1)[1].split(",")[0]
            first = score_plan("2026-09-09", component)
        second = score_plan("2026-09-10", component)
        assert first["status"] == second["status"] == "PLANNED", (first, second)
        assert first["score_plan_hash"] != second["score_plan_hash"]
        reopened = operations.scoring.prepare(str(first["score_plan_hash"]))
        assert reopened.formation_session.isoformat() == "2026-09-09"
        replay = next(
            task.task_id
            for task in live.session.task_control_registry.tasks()
            if isinstance(task.input.payload.get("plan"), dict)
            and task.input.payload["plan"].get("model_training_source") is not None
        )
        drafted = operations.execute(
            PortfolioResearchOperationRequest(
                operation="EXPERIMENT_PORTFOLIO_DRAFT", task_id=replay, candidate_id="any"
            ),
            caller="EXTERNAL_AUTOMATION",
        )
        assert drafted["failure_code"] == "portfolio_research.alpha_development_required", drafted
        assert drafted["prerequisites"]["flow"] == "BOOK", drafted
        enable = daily["next_requests"]["enable"]
        on = _json(
            live,
            "/api/research-update/automation",
            method="POST",
            payload={k: enable[k] for k in ("automation_enabled", "automation_package_ids")},
        )
        assert on["status"] == "ENABLED_SERVICE_LIFETIME", on
        assert "enable" not in on["next_requests"] and "disable" in on["next_requests"]
        off = on["next_requests"]["disable"]
        assert (
            _json(
                live,
                "/api/research-update/automation",
                method="POST",
                payload={k: off[k] for k in ("automation_enabled", "automation_package_ids")},
            )["status"]
            == "DISABLED"
        )
        stopped = _json(
            live,
            "/api/strategy/deactivate",
            method="POST",
            payload={"strategy_package_id": PACKAGE},
        )
        assert stopped["status"] == "DEACTIVATED", stopped
        after = operations.execute(
            PortfolioResearchOperationRequest(operation="CONTROLS", strategy_package_id=PACKAGE)
        )
        assert after["strategy_dates"]["forward_book_start_basis"] == "IF_ACTIVATED"
        assert after["strategy_dates"]["information_cutoff"] == "2026-09-10"
        assert after["activation"] == {
            "status": "INACTIVE",
            "strategy_dates": after["strategy_dates"],
            "review_standing": review_standing,
            "review_holdings": holdings,
            "next_requests": {"activate": {"operation": "STRATEGY_ACTIVATE", "task_id": book}},
        }
    finally:
        live.stop()
        operations = None
        del live
        gc.collect()
        assert not (left := remove_tree(workspace, tmp_path)), left


@pytest.mark.proves("portfolio_strategy_lab.selected_book_keeps_its_sizing_in_daily")
def test_a_selected_portfolio_book_runs_in_daily_and_refuses_missing_risk(
    fresh_strategy_book: Path, monkeypatch
) -> None:
    """Install the selected covariance policy, then compare its Daily target and failure."""
    import numpy as np

    from alphalattice.capabilities.alpha_modeling.adapters.lightgbm_dynamic_panel import (
        build_dynamic_panel_lightgbm_recipe,
    )
    from alphalattice.control.product_host.composition import daily_portfolio_sizing
    from alphalattice.control.product_host.research_authoring.model_training import (
        frozen_training_factor_ids,
    )
    from alphalattice.foundation.data_layer.history import carry_results
    from alphalattice.investment.alpha_research.scores.product_recipe import PRODUCT_ESTIMATOR_POINT
    from alphalattice.investment.portfolio_strategy_lab.inputs.shared_lanes import (
        sector_exposure_lanes,
    )
    from alphalattice.investment.portfolio_strategy_lab.optimizer.service import (
        PortfolioOptimizer,
    )
    from alphalattice.investment.portfolio_strategy_lab.policies.contracts import (
        BoundPolicyDecisionInput,
    )
    from alphalattice.investment.risk_research.surfaces.returns import RiskReturnSurfaceError
    from devtools.evaluation.forms import decode_golden_acquisition
    from tests.pytest_environment import owning, served_root

    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")
    clock = [HELD_DATA_CLOCK]
    next_clock = HELD_DATA_CLOCK + timedelta(days=1)
    workspace = fresh_strategy_book
    receipt = workspace.with_name(f"{workspace.name}.golden.json")
    acquisition = decode_golden_acquisition(json.loads(receipt.read_bytes()))
    golden = Path(acquisition["cache"]) / "workspace"
    # Strategy Plan reopens the linked historical returns in addition to the book's results.
    with owning(served_root(golden)):
        carry_results(golden, workspace, root=served_root(golden))
    provider = HeldDataProvider(workspace, through=next_clock.date())
    (workspace / "runtime/local-research-connection.json").unlink(missing_ok=True)
    live = LocalPortfolioWebSession.from_workspace(workspace, clock=lambda: clock[0])
    live.data_provider = provider
    live.start()
    try:
        end_preparation_goal(live)
        operations = live.operations

        def request(document):
            return operations.execute(
                PortfolioResearchRequestDocument.model_validate(document).to_operation_request(),
                caller="HUMAN",
            )

        def run_and_read(offer, read_operation):
            sent = request(offer)
            assert "task_id" in sent, sent
            expect_settled(sent)
            return request({"operation": read_operation, "task_id": sent["task_id"]})

        def expect_settled(sent, status="SUCCEEDED"):
            task_id = UUID(str(sent["task_id"]))
            live.dispatcher.drain_for_tests(timeout=SETTLE_SECONDS)
            task = live.session.task_control_registry.task(task_id)
            assert task.lifecycle.value == status, (
                f"{task.task_kind} {task_id}: {task.failure_code}\n"
                f"{live.dispatcher.failure(task_id)}"
            )

        studies = operations.experiments.listing()["experiments"]
        assert all(row["kind"] != "risk.covariance-development" for row in studies)
        (returns,) = [
            row
            for row in studies
            if row["lifecycle"] == "SUCCEEDED"
            and row["research_lane"] == "PROMOTION"
            and row["kind"] == "risk.return-surface"
        ]
        return_result = request({"operation": "EXPERIMENT_READBACK", "task_id": returns["task_id"]})
        assert return_result["status"] == "EXPERIMENT_PUBLISHED", return_result
        assert return_result["execution_numerical_call_count"] == 0
        authority = {
            "research_input_id": returns["input_id"],
            "input_binding_hash": returns["input_binding_hash"],
        }
        strategy_controls = request({"operation": "RESEARCH_STRATEGY_CONTROLS"})
        default_plan = request(strategy_controls["next_requests"]["plan"])
        assert default_plan["status"] == "PLANNED", default_plan
        assert default_plan["declaration"]["risk_task_id"] == returns["task_id"]
        (default_preparation,) = [
            task
            for task in live.session.task_control_registry.tasks()
            if task.task_kind == "research_strategy_preparation"
            and task.lifecycle.value == "SUCCEEDED"
        ]
        default_inputs = request(
            {"operation": "RESEARCH_STRATEGY_READBACK", "task_id": str(default_preparation.task_id)}
        )
        installed = request(default_inputs["next_requests"]["install_non_default"])
        assert installed["status"] == "REUSED_EXACT", installed
        assert installed["first_use_strategy_package_id"] == "BALANCED_G2_G6_EQUAL_CAPITAL"
        factor_controls = request({"operation": "EXPERIMENT_CONTROLS", **authority})
        assert factor_controls["status"] == "READY", factor_controls
        factor_document = factor_controls["template"]
        training_axis = set(frozen_training_factor_ids())
        factor_document["factor"]["factor_ids"] = [
            name for name in factor_controls["factor_options"] if name in training_axis
        ][:4]
        factor_plan = request(
            {
                "operation": "EXPERIMENT_PLAN",
                **authority,
                "experiment_document": factor_document,
            }
        )
        assert factor_plan["status"] == "PLANNED", factor_plan
        factor = run_and_read(factor_plan["next_requests"]["run"], "EXPERIMENT_READBACK")
        choices = request({"operation": "EXPERIMENT_CURATION", "task_id": factor["task_id"]})
        offered = [value for value in choices["choices"] if value["roles"]]
        assert offered, choices
        chosen = offered[0]
        curated = request(
            {
                "operation": "EXPERIMENT_CURATE",
                "task_id": factor["task_id"],
                "experiment_curation": {
                    "expected_receipt_hash": choices["receipt_hash"],
                    "choices": [
                        {
                            "factor_id": chosen["factor_id"],
                            "role": chosen["roles"][0],
                            "rationale": "Use the first admitted factor for this fixture.",
                        }
                    ],
                    "limitations_acknowledged": choices["limitations"],
                },
            }
        )
        handoff = request(curated["next_requests"]["handoff"])
        declaration = handoff["document"]
        seed = declaration["experiment"]["determinism"]["seed"]
        declaration["alpha"].update(
            target_recipe_id="CROSS_SECTIONAL_TOTAL_RETURN_STD_Z",
            model_capability_handle="capability-2",
            model_parameters=dict(
                build_dynamic_panel_lightgbm_recipe(
                    PRODUCT_ESTIMATOR_POINT.resolve(seed=seed)
                ).parameters
            ),
        )
        alpha_plan = request(
            {
                "operation": "EXPERIMENT_PLAN",
                **authority,
                "factor_task_id": factor["task_id"],
                "curation_receipt_hash": curated["decision"]["receipt_hash"],
                "experiment_document": declaration,
            }
        )
        assert alpha_plan["status"] == "PLANNED", alpha_plan
        alpha = run_and_read(alpha_plan["next_requests"]["run"], "EXPERIMENT_READBACK")
        candidates = alpha["result"]["candidates"]
        draft = request(
            {
                "operation": "EXPERIMENT_PORTFOLIO_DRAFT",
                "task_id": alpha["task_id"],
                "candidate_id": candidates[0]["candidate_id"],
            }
        )
        assert draft["status"] == "PORTFOLIO_DRAFT_READY", draft
        draft["document"]["portfolio"].update(
            policy={
                "family": "TOP_K_SCORE_RISK_COST",
                "top_k": 20,
                "maximum_weight": 0.15,
                "risk_aversion": 10.0,
                "turnover_regularization": 0.001,
            },
            unavailable_return_policy="quarantine_listings",
        )
        selection = draft["next_requests"]["plan_selected_book"]
        missing = request(selection)
        if missing["failure_code"] == "research_strategy.portfolio_lifecycle_parent_required":
            (offer,) = missing["next_requests"].values()
            training = request(offer)
            if offer["operation"] == "MODEL_TRAINING_INPUT_PLAN":
                prepared = run_and_read(
                    training["next_requests"]["prepare"], "MODEL_TRAINING_INPUT_READBACK"
                )
                training = request(prepared["next_requests"][f"controls:{missing['component_id']}"])
            assert training["status"] == "DRAFT_READY", training
            study = request(
                {**training["plan_request"], "experiment_document": training["document"]}
            )
            assert study["status"] == "PLANNED", study
            run_and_read(study["next_requests"]["run"], "EXPERIMENT_READBACK")
            missing = request(selection)
        assert missing["failure_code"] == "portfolio_research.risk_study_required", missing
        portfolio = selection["experiment_document"]["portfolio_book"]
        portfolio["risk_task_id"] = returns["task_id"]
        wrong_parent = request(selection)
        assert wrong_parent["failure_code"] == (
            f"research_strategy.portfolio_risk_authority_retired:{returns['task_id']}"
        )
        risk_controls = request(missing["next_requests"]["risk"])
        assert risk_controls["method"] == "risk.covariance-development"
        risk_document = risk_controls["template"]
        (window,) = missing["risk_windows"]
        sessions = risk_document["experiment"]["sessions"]
        assert sessions["start"] == (window["formation_history"]["start"] or window["start"])
        assert sessions["end"] == window["end"]
        risk_plan = request(
            {"operation": "EXPERIMENT_PLAN", **authority, "experiment_document": risk_document}
        )
        assert risk_plan["status"] == "PLANNED", risk_plan
        risk = run_and_read(risk_plan["next_requests"]["run"], "EXPERIMENT_READBACK")
        assert risk["execution_numerical_call_count"] > 0
        matched_returns = return_result
        if returns["sessions"] != sessions:
            # Compare both study kinds over the book's exact window.
            return_controls = request(
                {
                    "operation": "EXPERIMENT_CONTROLS",
                    **authority,
                    "experiment_kind": "risk.return-surface",
                }
            )
            return_document = return_controls["template"]
            return_document["experiment"]["sessions"] = sessions
            return_plan = request(
                {
                    "operation": "EXPERIMENT_PLAN",
                    **authority,
                    "experiment_document": return_document,
                }
            )
            assert return_plan["status"] == "PLANNED", return_plan
            matched_returns = run_and_read(
                return_plan["next_requests"]["run"], "EXPERIMENT_READBACK"
            )
        assert matched_returns["execution_numerical_call_count"] == 0
        assert risk["risk_input"] == matched_returns["risk_input"]
        portfolio["risk_task_id"] = risk["task_id"]
        plan = request(selection)
        assert plan["status"] == "PLANNED", plan
        prepared = run_and_read(plan["next_requests"]["prepare"], "RESEARCH_STRATEGY_READBACK")
        install = request(prepared["next_requests"]["install_non_default"])
        assert install["status"] == "INSTALLED_NON_DEFAULT_RESEARCH", install
        (package,) = install["strategy_package_ids"]

        historical = request({"operation": "PLAN", "spec": {"strategy_package_id": package}})
        assert "run" in historical["next_requests"], historical
        book = request(historical["next_requests"]["run"])
        assert "task_id" in book, book
        expect_settled(book)
        loads: Counter[str] = Counter()  # each sealed market-inputs snapshot opened cold
        read = ContentAddressedStore.load_model

        def counted(store, **query):
            heads = query["category"] == "decision-observation-heads"
            if heads and store.root.name == "advancement":  # the Task's own ledger, a cold open
                loads[query["content_hash"]] += 1
            return read(store, **query)

        with monkeypatch.context() as counting:
            counting.setattr(ContentAddressedStore, "load_model", counted)
            activated = _activation_result(
                live,
                lambda _: request({"operation": "STRATEGY_ACTIVATE", "task_id": book["task_id"]}),
            )
            assert activated["status"] == "ACTIVATED", activated
            first_update = activated["update"]
            assert first_update["plan"]["status"] == "PLANNED", first_update
            expect_settled(first_update["run"])
        # Its stages and input checks take the snapshot it sealed as verified once.
        assert loads and max(loads.values()) == 1, loads

        updates = operations.research_updates
        assert updates is not None
        checkpoint = updates.updates.store.load_decision_checkpoint(activated["checkpoint_hash"])
        selected = checkpoint.selected_book
        assert (
            selected is not None
            and selected.top_k == 20
            and selected.risk_task_id == UUID(risk["task_id"])
        )
        recorded = live.application.pipeline.find_for_task(UUID(book["task_id"]))
        assert recorded is not None
        ledger = live.application.ledger
        report = ledger.load_result(recorded.result_hash)
        execution = ledger.load_execution(report.execution_ledger_hash)
        boundary = execution.final_boundary
        assert boundary is not None and boundary.sleeve_weights_hash is not None
        assert checkpoint.initial_book.next_position == boundary.decided_formation_count
        assert checkpoint.initial_book.cash == boundary.optimizer_reference_cash
        for category, digest, carried in (
            (
                "boundary-weights",
                boundary.optimizer_reference_hash,
                checkpoint.initial_book.weights,
            ),
            ("boundary-sleeves", boundary.sleeve_weights_hash, checkpoint.initial_book.sleeves),
        ):
            sealed = np.frombuffer(
                ledger.load_lane(category=category, content_hash=digest), dtype="<f8"
            )
            np.testing.assert_array_equal(np.asarray(carried).ravel(), sealed)

        history = updates.updates.history(checkpoint.content_hash)
        publication = history[-1]
        proposal = publication.pending_proposal
        assert proposal is not None
        prepared = proposal.input
        assert prepared.kind == "PreparedPortfolioComponentInput"
        sizing = prepared.forward_sizing
        assert sizing is not None and sizing.risk is not None
        day, listings = proposal.schedule.formation_session, prepared.ordered_listing_ids
        forecast = daily_portfolio_sizing.DailyPortfolioSizing(workspace).read_risk(sizing.risk)
        lane = forecast.covariance_lane(sessions=(day,), listing_ids=listings)
        sector, anchor = sector_exposure_lanes(
            dict(zip(listings, sizing.sectors, strict=True)), listings=listings, sessions=(day,)
        )
        formation = prepared.formation_input()
        expected = selected.installed_policy().decide(
            policy=selected.policy,
            inputs=BoundPolicyDecisionInput(
                scores=formation.scores,
                covariance=lane.values[0],
                covariance_validation=lane,
                decision_eligible=formation.decision_eligible,
                reference_weights=np.asarray(proposal.reference_weights),
                previous_target_weights=np.asarray(proposal.book.sleeves[0]),
                sector_exposure_matrix=sector,
                equal_weight_sector_exposure=anchor,
                ordered_listing_ids=listings,
                formation_index=0,
            ),
            optimizer=PortfolioOptimizer(),
        )
        np.testing.assert_array_equal(proposal.estimated_weights, expected.target_weights)

        def unavailable(*_args, **_kwargs):
            raise RiskReturnSurfaceError("risk_research.forecast_return_window_missing")

        clock[0] = next_clock
        plan = request({"operation": "RESEARCH_UPDATE_PLAN", "strategy_package_id": package})
        assert plan["target_session"] > str(day), plan
        with monkeypatch.context() as fault:
            fault.setattr(daily_portfolio_sizing, "causal_forecast_returns", unavailable)
            blocked = request(plan["next_requests"]["run"])
            expect_settled(blocked, "BLOCKED")
        refused = request({"operation": "RESEARCH_UPDATE_READBACK", "task_id": blocked["task_id"]})
        assert refused["failure_code"].startswith(
            "research_update.risk_return_window_unavailable"
        ), refused
        assert refused.get("detail")
        assert refused["next_action"] == "READ_UPDATE_AND_PLAN_AGAIN"
        assert updates.updates.history(checkpoint.content_hash) == history
    finally:
        live.stop()


@pytest.mark.parametrize("active", (False, True))
@pytest.mark.parametrize(
    "package,cutoff",
    (("RETURN_G6_MU_ONLY", "2026-07-03"), ("BALANCED_G2_G6_EQUAL_CAPITAL", "2026-07-05")),
)
def test_installed_strategy_dates_follow_sealed_records_on_the_cli(
    tmp_path, capsys, monkeypatch, active, package, cutoff
):
    """Installed strategy dates follow sealed records on the CLI."""

    from alphalattice.control.product_host.composition.entry import main as date_cli
    from tests.portfolio_strategy_lab.strategy_dates_support import date_host

    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    with date_host(tmp_path / "workspace", active=active) as live:
        prefix = ["--workspace", str(live.workspace), "--view", "full"]
        assert date_cli([*prefix, "strategy-book", "controls", "--package", package]) == 0
        controls = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"]
        dates = controls["strategy_dates"]
        assert dates["information_cutoff"] == cutoff
        assert dates["information_cutoff_status"] == "KNOWN"
        assert dates["forward_book_start_basis"] == ("ACTIVE" if active else "IF_ACTIVATED")
        assert dates["forward_book_first_decided_session"] == (
            "2026-07-23" if active else "2026-07-01"
        )
        assert dates["forward_book_start_detail"]
        assert dates["first_actionable_session"] == ("2026-07-23" if active else "2026-10-05")
        assert dates["first_actionable_basis"] == ("ACTIVE" if active else "IF_ACTIVATED")
        assert dates["first_actionable_source"]["latest_completed_session"] == (
            "2026-07-22" if active else "2026-10-02"
        )
        replay = dates["replayed_in_sample_forward_sessions"]
        assert replay["count"] == (0 if active else 2)
        assert replay["first_session"] == (None if active else "2026-07-01")
        assert replay["last_session"] == (None if active else "2026-07-02")
        assert "causal replay in-sample, never out-of-sample" in replay["detail"]
        assert dates == controls["activation"]["strategy_dates"]
        renewal = dates["model_renewals"]
        assert renewal["detail"]
        if active:
            assert renewal["status"] == "KNOWN"
            assert {r["component_id"] for r in renewal["components"]} == (
                {"G6_R0_FAST_REBOUND"}
                if package == "RETURN_G6_MU_ONLY"
                else {"G2_R0_TREND", "G6_R0_FAST_REBOUND"}
            )
            for component in renewal["components"]:
                assert component["remaining_fit_vintages"] == ["2026-01", "2026-04", "2026-07"]
                assert component["next_fit_vintage"] == "2026-01"
                assert component["renewal_through"] == "2026-09-30"
                assert component["grant_file"] and component["grant_hash"]
        else:
            assert renewal["status"] == "INACTIVE"
            assert renewal["components"] == []
            assert "inactive" in renewal["detail"] and "no fit vintage" in renewal["detail"]
        sources = dates["information_sources"]
        assert {s["kind"] for s in sources} >= {
            "FROZEN_RESEARCH_WINDOW",
            "POST_OBSERVED_SESSION_AXIS",
            "TRAINING_OBSERVATIONS",
            "TRAINING_OBSERVATION_AXIS",
            "PREPARED_REFIT_WINDOWS",
            "FIT_VINTAGES",
        }
        assert all(s["record_id"] and s["relative_path"] and s["field"] for s in sources)
        assert max(s["through"] for s in sources) == cutoff
        assert {s["component_id"] for s in sources if s["kind"] == "TRAINING_OBSERVATIONS"} == (
            {"G6_R0_FAST_REBOUND"}
            if package == "RETURN_G6_MU_ONLY"
            else {"G2_R0_TREND", "G6_R0_FAST_REBOUND"}
        )
        assert date_cli([*prefix, "workspace", "show"]) == 0
        listing = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"][
            "installed_strategies"
        ]
        assert next(p for p in listing if p["strategy_id"] == package)["strategy_dates"] == dates
        assert live.operations.activations.state(package)["strategy_dates"] == dates
        # The public owner is also the book readback's source. Equality is not after cutoff.
        day = date.fromisoformat(cutoff)

        book = live.operations.activations.dates(
            package,
            book_sessions=(
                day - timedelta(days=1),
                day,
                day + timedelta(days=1),
                day + timedelta(days=2),
            ),
        )
        assert book["book_sessions_after_cutoff"]["count"] == 2
        assert (
            book["book_sessions_after_cutoff"]["first_session"]
            == (day + timedelta(days=1)).isoformat()
        )


_BALANCED, _RETURN = "BALANCED_G2_G6_EQUAL_CAPITAL", "RETURN_G6_MU_ONLY"


@pytest.mark.proves("product_host.a_daily_continues_what_runs_forward")
@pytest.mark.untyped_failure  # one row plants an untyped failure to count its incident
@pytest.mark.parametrize(
    "active",
    ((_BALANCED,), (_RETURN,), True, ()),
    ids=("research-book", "installed-package", "both", "none"),
)
def test_the_daily_reads_and_continues_what_runs_forward(
    tmp_path, capsys, monkeypatch, caplog, active
):
    """Whichever book a person activated, the Daily's first read names it, the update with no
    package continues it, and another package's update names it. Each record here is sealed as
    every activation route seals it, by the types a pre-change activation used: no recovery."""
    from alphalattice.control.product_host.composition.entry import main as cli
    from tests.portfolio_strategy_lab.strategy_dates_support import date_host

    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    running = (_BALANCED, _RETURN) if active is True else active

    def read(*argv: str) -> tuple[int, dict[str, Any]]:
        code = cli(["--workspace", str(live.workspace), "--view", "full", *argv])
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    def update(package: str) -> dict[str, str]:
        return {"operation": "RESEARCH_UPDATE_PLAN", "strategy_package_id": package}

    with date_host(tmp_path / "workspace", active=active) as live:
        _code, shown = read("workspace", "show")
        assert shown["data"]["runs_forward"] == [
            {"strategy_package_id": p, "status": "ACTIVE"} for p in running
        ]
        owner, planned = live.operations.research_updates, []
        plan = owner.plan
        monkeypatch.setattr(owner, "plan", lambda p, t=None: planned.append(p) or plan(p, t))
        _code, unnamed = read("research-update", "plan")
        assert planned == list(running[:1] if len(running) == 1 else ()), unnamed
        if len(running) == 1:  # continued: what refuses it now is its own update's state
            assert unnamed["failure_code"] != "portfolio_update.not_installed", unnamed
            idle = {_BALANCED, _RETURN} - set(running)
            code, other = read("research-update", "plan", "--package", *idle)
            assert code == 2 and other["failure_code"] == "portfolio_update.not_installed"
            assert other["data"]["next_requests"]["update"] == update(running[0])
            assert f"`{running[0]}` runs forward" in other["data"]["detail"]
            # An untyped failure is projected once: one incident logged, and only the
            # not-running refusal reads what runs forward.
            reads: list[int] = []
            monkeypatch.setattr(
                live.operations.activations, "running", lambda: reads.append(1) or running
            )

            def lost(_package: str, _target: object = None) -> dict[str, object]:
                raise FileNotFoundError("a sealed record went missing")

            monkeypatch.setattr(owner, "plan", lost)
            caplog.clear()
            with caplog.at_level(logging.ERROR, logger="alphalattice.local_web"):
                _code, broken = read("research-update", "plan", "--package", running[0])
            incident = broken["failure_code"].rpartition(":")[2]
            assert broken["failure_code"].startswith("research_update.refused:FileNotFoundError")
            logged = [r for r in caplog.records if incident in r.getMessage()]
            assert len(logged) == 1 and reads == [], (logged, reads)
        elif running:
            assert unnamed["failure_code"] == "research_update.strategy_package_required"
            assert unnamed["data"]["strategy_package_ids"] == list(running)
            assert unnamed["data"]["next_requests"] == {f"plan:{p}": update(p) for p in running}
        else:
            assert unnamed["failure_code"] == "portfolio_update.not_installed", unnamed
            assert unnamed["data"]["next_requests"] == {
                f"books:{p}": {"operation": "CONTROLS", "strategy_package_id": p}
                for p in (_BALANCED, _RETURN)
            }
    # A book already running is refused toward its update, which continues it unnamed.
    assert explain("strategy_activation.already_active")["next_requests"] == {
        "update": {"operation": "RESEARCH_UPDATE_PLAN"}
    }


@pytest.mark.parametrize("gap", ("missing", "undated"))
def test_strategy_with_a_missing_training_date_says_what_is_unknown(
    tmp_path, capsys, monkeypatch, gap
):
    """a missing sealed record cannot become study_end or a guessed information cutoff."""
    from alphalattice.control.product_host.composition.entry import main as date_cli
    from tests.portfolio_strategy_lab.strategy_dates_support import date_host

    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    with date_host(
        tmp_path / "workspace", missing=gap == "missing", undated=gap == "undated"
    ) as live:
        assert (
            date_cli(
                [
                    "--workspace",
                    str(live.workspace),
                    "--view",
                    "full",
                    "strategy-book",
                    "controls",
                    "--package",
                    PACKAGE,
                ]
            )
            == 0
        )
        data = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"][
            "strategy_dates"
        ]
        assert data["information_cutoff"] is None
        assert data["information_cutoff_status"] == "UNAVAILABLE"
        assert "cannot be determined" in data["information_cutoff_detail"]
        absent = [s for s in data["information_sources"] if s["status"] == "UNAVAILABLE"]
        assert absent and all(s["detail"] and s["relative_path"] for s in absent)
        assert data["latest_dated_information"] == "2026-07-02"
        assert data["forward_book_first_decided_session"] == "2026-07-01"
        assert data["first_actionable_session"] == "2026-10-05"
        assert data["replayed_in_sample_forward_sessions"]["count"] is None


@pytest.mark.parametrize("active", (False, True))
def test_date_read_locates_the_original_studys_fits_without_bulk_verification(tmp_path, active):
    """inactive packages select training by the sealed study, with its actual fit metadata."""
    from tests.portfolio_strategy_lab.strategy_dates_support import date_host, study_date_owner

    with date_host(tmp_path / "workspace", active=active) as live:
        owner = study_date_owner(live)
        for package, cutoff in (
            (PACKAGE, "2026-07-03"),
            ("BALANCED_G2_G6_EQUAL_CAPITAL", "2026-07-05"),
        ):
            answer = owner.dates(package)
            assert answer["information_cutoff"] == cutoff
            fits = [s for s in answer["information_sources"] if s["kind"] == "FIT_VINTAGES"]
            assert fits and all(s["relative_path"].startswith("studies/") for s in fits)
            assert all(s["status"] == "KNOWN" and s["vintages"] for s in fits)
            assert answer["forward_book_first_decided_session"] == (
                "2026-07-23" if active else "2026-07-01"
            )
            renewal = answer["model_renewals"]
            if active:
                assert renewal["status"] == "UNAVAILABLE"
                assert renewal["components"]
                for component in renewal["components"]:
                    assert component["status"] == "UNAVAILABLE"
                    assert component["remaining_fit_vintages"] is None
                    assert component["next_fit_vintage"] is None
                    assert component["grant_file"] is None
                    assert "No active grant is bound" in component["detail"]
            else:
                assert renewal["status"] == "INACTIVE"
                assert renewal["components"] == []


def test_conditional_start_uses_the_activations_admitted_score_axis(tmp_path, capsys, monkeypatch):
    """an interior component gap cannot silently become an activatable book axis."""
    from alphalattice.control.product_host.composition.entry import main as date_cli
    from tests.portfolio_strategy_lab.strategy_dates_support import date_host

    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    with date_host(tmp_path / "workspace", score_gap=True) as live:
        for package, known in ((PACKAGE, True), ("BALANCED_G2_G6_EQUAL_CAPITAL", False)):
            assert (
                date_cli(
                    [
                        "--workspace",
                        str(live.workspace),
                        "--view",
                        "full",
                        "strategy-book",
                        "controls",
                        "--package",
                        package,
                    ]
                )
                == 0
            )
            dates = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"][
                "strategy_dates"
            ]
            if known:
                assert dates["information_cutoff"] == "2026-07-03"
                assert dates["forward_book_first_decided_session"] == "2026-07-01"
            else:
                assert dates["information_cutoff"] is None
                assert dates["information_cutoff_detail"]
                assert dates["forward_book_first_decided_session"] is None
                assert dates["forward_book_start_basis"] == "UNAVAILABLE"
                assert dates["forward_book_start_detail"]


def test_a_position_row_whose_entry_open_has_passed_says_so() -> None:
    """requirement (the person's date): a conditional estimate read after its entry's open says
    the open has passed; before it, it stays a conditional execution."""
    from alphalattice.control.product_host.composition.strategy_activation import position_basis

    opened = datetime(2026, 10, 9, 13, 30, tzinfo=UTC)
    before, after = opened - timedelta(minutes=1), opened + timedelta(minutes=1)
    assert position_basis("CONDITIONAL_ESTIMATE", opened, before).endswith("conditional execution")
    assert position_basis("CONDITIONAL_ESTIMATE", opened, after).endswith("open has passed")
    assert position_basis("OBSERVED_RESEARCH_ENTRY", opened, after) == "Observed research entry"


@pytest.mark.parametrize(
    "clock,completed,actionable,entry_at",
    (
        ("2026-07-02T12:00Z", "2026-07-01", "2026-07-02", "2026-07-02T13:30Z"),
        ("2026-07-02T13:30Z", "2026-07-01", "2026-07-06", "2026-07-06T13:30Z"),
        ("2026-07-02T19:59Z", "2026-07-01", "2026-07-06", "2026-07-06T13:30Z"),
        ("2026-07-02T20:30Z", "2026-07-02", "2026-07-06", "2026-07-06T13:30Z"),
        ("2026-07-03T16:00Z", "2026-07-02", "2026-07-06", "2026-07-06T13:30Z"),
        ("2026-11-27T13:00Z", "2026-11-25", "2026-11-27", "2026-11-27T14:30Z"),
        ("2026-11-27T17:59Z", "2026-11-25", "2026-11-30", "2026-11-30T14:30Z"),
        ("2026-11-27T18:30Z", "2026-11-27", "2026-11-30", "2026-11-30T14:30Z"),
        ("2026-03-09T19:59Z", "2026-03-06", "2026-03-10", "2026-03-10T13:30Z"),
        ("2026-03-09T20:30Z", "2026-03-09", "2026-03-10", "2026-03-10T13:30Z"),
    ),
    ids=(
        "before-open",
        "at-open",
        "intraday",
        "after-close-before-provider-finality",
        "holiday",
        "early-close-before-open",
        "early-close-intraday",
        "early-close-after",
        "dst-intraday",
        "dst-after",
    ),
)
@pytest.mark.parametrize("active", (False, True), ids=("inactive", "active"))
def test_actionable_entry_is_strictly_after_activation_or_clock_on_the_cli(
    tmp_path, capsys, monkeypatch, active, clock, completed, actionable, entry_at
):
    """Actionable entry is strictly after activation or clock on the CLI."""

    from alphalattice.control.product_host.composition.entry import main as date_cli
    from tests.portfolio_strategy_lab.strategy_dates_support import date_host

    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    instant = datetime.fromisoformat(clock)
    observed = [instant]
    with date_host(
        tmp_path / "workspace", active=active, clock=lambda: observed[0], activated_at=instant
    ) as live:
        prefix = ["--workspace", str(live.workspace), "--view", "full"]
        for package in ("RETURN_G6_MU_ONLY", "BALANCED_G2_G6_EQUAL_CAPITAL"):
            assert date_cli([*prefix, "strategy-book", "controls", "--package", package]) == 0
            controls = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"]
            dates = controls["strategy_dates"]
            assert dates["first_actionable_session"] == actionable
            assert dates["first_actionable_basis"] == ("ACTIVE" if active else "IF_ACTIVATED")
            source = dates["first_actionable_source"]
            assert source["latest_completed_session"] == completed
            assert source["reference"] == ("ACTIVATION" if active else "CURRENT_CLOCK")
            if active:
                assert datetime.fromisoformat(source["activated_at"]) == instant
            else:
                assert source["observed_on"] == instant.date().isoformat()
            assert "observed_at" not in source
            entry = datetime.fromisoformat(source["entry_at"])
            assert entry == datetime.fromisoformat(entry_at)
            assert entry > instant
            assert source["formation_session"] < actionable
            assert "strictly after" in source["rule"]
            assert dates == controls["activation"]["strategy_dates"]
            # Every date producer must read the same result as the clock advances
            # within this market phase. Compare the complete answer, without masking fields.
            observed[0] += timedelta(microseconds=137)
            assert date_cli([*prefix, "strategy-book", "controls", "--package", package]) == 0
            repeated = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"]
            assert repeated == controls
            assert date_cli([*prefix, "workspace", "show"]) == 0
            listing = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"][
                "installed_strategies"
            ]
            assert next(p for p in listing if p["strategy_id"] == package)["strategy_dates"] == (
                dates
            )


@pytest.mark.parametrize("active", (False,), ids=("inactive",))
def test_friday_intraday_activation_names_mondays_entry_on_the_cli(
    tmp_path, capsys, monkeypatch, active
):
    """Friday intraday activation names Monday's entry on the CLI."""
    from alphalattice.control.product_host.composition.entry import main as date_cli
    from tests.portfolio_strategy_lab.strategy_dates_support import date_host

    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    activation = datetime(2026, 10, 2, 16, 8, 5, tzinfo=UTC)
    now = datetime(2026, 10, 6, 16, 8, 5, tzinfo=UTC)
    with date_host(
        tmp_path / "workspace", active=active, activated_at=activation, observed_at=now
    ) as live:
        for package in ("RETURN_G6_MU_ONLY", "BALANCED_G2_G6_EQUAL_CAPITAL"):
            assert (
                date_cli(
                    [
                        "--workspace",
                        str(live.workspace),
                        "--view",
                        "full",
                        "strategy-book",
                        "controls",
                        "--package",
                        package,
                    ]
                )
                == 0
            )
            dates = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"][
                "strategy_dates"
            ]
            source = dates["first_actionable_source"]
            assert source["reference"] == ("ACTIVATION" if active else "CURRENT_CLOCK")
            assert dates["first_actionable_session"] == ("2026-10-05" if active else "2026-10-07")
            assert source["entry_at"] == (
                "2026-10-05T13:30:00+00:00" if active else "2026-10-07T13:30:00+00:00"
            )
            if active:
                assert datetime.fromisoformat(source["activated_at"]) == activation
            else:
                assert source["observed_on"] == now.date().isoformat()
            assert "observed_at" not in source


def test_conditional_actionable_readback_changes_at_the_entry_boundary(
    tmp_path, capsys, monkeypatch
):
    """Stable same-phase reads must still advance at the exact entry, without clock rounding."""
    from alphalattice.control.product_host.composition.entry import main as date_cli
    from tests.portfolio_strategy_lab.strategy_dates_support import date_host

    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    observed = [datetime(2026, 10, 2, 13, 29, 59, 999999, tzinfo=UTC)]
    with date_host(tmp_path / "workspace", clock=lambda: observed[0]) as live:
        for package in ("RETURN_G6_MU_ONLY", "BALANCED_G2_G6_EQUAL_CAPITAL"):
            dates = []
            for instant in (
                datetime(2026, 10, 2, 13, 29, 59, 999999, tzinfo=UTC),
                datetime(2026, 10, 2, 13, 30, tzinfo=UTC),
            ):
                observed[0] = instant
                assert (
                    date_cli(
                        [
                            "--workspace",
                            str(live.workspace),
                            "--view",
                            "full",
                            "strategy-book",
                            "controls",
                            "--package",
                            package,
                        ]
                    )
                    == 0
                )
                dates.append(
                    json.loads(capsys.readouterr().out.strip().splitlines()[-1])["data"][
                        "strategy_dates"
                    ]
                )
            assert [d["first_actionable_session"] for d in dates] == ["2026-10-02", "2026-10-05"]
            assert {d["first_actionable_source"]["observed_on"] for d in dates} == {"2026-10-02"}
            assert all("observed_at" not in d["first_actionable_source"] for d in dates)


@pytest.mark.real_evidence
@pytest.mark.parametrize("writer", ["own", "another", "later"])
def test_an_update_the_provider_defers_waits_with_it_and_resumes_once_due(
    tmp_path: Path,
    book_under_review: Path,
    working_membership_provider,
    monkeypatch,
    capsys,
    writer: str,
) -> None:
    """An update the provider defers resumes once due on the universe its own data stage moved;
    another writer's bind, before or after that move is recorded, leaves its binding changed.
    Long (about 2 min each): a copy of the real research installation, activated, deferred."""

    clock = [datetime(2026, 9, 11, 23, 5, tzinfo=UTC)]
    provider = working_membership_provider(book_under_review)
    with forward_copy(
        tmp_path,
        monkeypatch,
        capsys,
        workspace=book_under_review,
        provider=provider,
        clock=lambda: clock[0],
    ) as (live, cli, attempts):
        # Activation admits this same update; let that attempt reach its provider stop.
        provider_stopped(live)
        registry = live.session.task_control_registry
        plan, deferred_at = tmp_path / "plan.json", tmp_path / "deferred.json"
        code, planned = cli(
            "research-update", "plan", "--package", PACKAGE, "--through", "2026-09-11",
            "--output", str(plan),
        )  # fmt: skip
        assert code == 0, planned
        task = planned["data"]["in_flight"]["task_id"]
        code, deferred = cli(
            "research-update", "show", "--task", task, "--output", str(deferred_at)
        )
        # It waits with the provider: deferred, with its data stage's retry time, its read
        # saying so and offering the resume bound to its own plan.
        retry = deferred["data"].get("retry_after_at")
        seen = with_lifecycle(deferred, registry, task)
        assert deferred["task_id"] == task
        assert registry.task(UUID(task)).lifecycle.value == "DEFERRED", seen
        assert (code, deferred["data"]["status"]) == (3, "DEFERRED"), seen
        assert retry is not None, seen
        assert deferred["data"]["next_requests"]["resume"] == {
            "operation": "RESEARCH_UPDATE_RUN",
            "update_plan_hash": planned["data"]["update_plan_hash"],
        }
        asked, held = len(provider.calls), registry.task(UUID(task)).record_hash
        # A rerun before its time is refused with that time, and asks nothing of the provider.
        code, early = cli("research-update", "run", "--from", str(plan))
        assert (code, early["failure_code"]) == (2, "workspace_data_update.retry_not_due"), early
        assert early["data"]["retry_after_at"] == retry, early
        assert len(provider.calls) == asked
        assert registry.task(UUID(task)).record_hash == held
        binds = DuckDbWorkspaceMaintenanceRegistry(
            live.workspace / "market-data.duckdb", gate=live.session.mutation_gate
        )
        own, second = binds.working_binds()[-1], tmp_path / "second.json"
        input_plan = registry.task(UUID(task)).input.payload["plan"]["data_plan"]["request"]
        assert own.owner_task == task, {
            "candidate_recheck": input_plan.get("candidate_recheck") is not None,
            "candidate_data_recheck": input_plan.get("candidate_data_recheck") is not None,
            "authority": own.authority,
            "provider_calls": provider.calls[:8],
        }

        def bind_another() -> None:
            binds.owned_by("another-task").record_working_manifest(
                own.cycle_id, manifest_revision=own.manifest_revision,
                authority=own.authority, observed_at=clock[0],
            )  # fmt: skip

        if writer == "another":
            bind_another()
        # Once the time has passed, the resume takes up the same Task from the stage it deferred
        # in and asks the provider again, whose day is still not final: it defers again.
        clock[0] = datetime.fromisoformat(retry) + timedelta(minutes=1)
        code, resumed = cli(
            "request", "--from", str(deferred_at), "--action", "resume", "--wait",
            "--output", str(second),
        )  # fmt: skip
        seen = with_lifecycle(resumed, registry, task)
        if writer == "another":
            assert resumed["failure_code"] == "research_update.binding_changed", seen
            assert len(provider.calls) == asked, seen
            return
        moved = resumed["data"]["admission"]["resumed_on_own_move"]
        assert moved["plan_hash"] == planned["data"]["update_plan_hash"], seen
        assert (moved["cycle_id"], moved["owner_task"]) == (own.cycle_id, task), seen
        assert resumed["data"]["admission"]["task_id"] == task, seen
        assert (code, resumed["data"]["task_id"]) == (3, task), (
            registry.task(UUID(task)).failure_code,
            seen,
        )
        assert resumed["data"]["lifecycle"] == "DEFERRED", seen
        assert len(provider.calls) > asked
        assert attempts(task) == {"verify_request": 1, "update_inputs": 2}
        if writer == "later":
            # Its own move is recorded; another Task's bind after it still refuses the next resume.
            bind_another()
            asked, again_at = len(provider.calls), resumed["data"]["retry_after_at"]
            clock[0] = datetime.fromisoformat(again_at) + timedelta(hours=1)
            code, again = cli("request", "--from", str(second), "--action", "resume")
            assert (code, again["failure_code"]) == (2, "research_update.binding_changed"), again
            assert len(provider.calls) == asked


@pytest.mark.proves("data_platform.a_research_updates_audit_stop_resumes_by_its_own_run")
def test_an_update_stopped_for_its_audit_resumes_as_itself_once_the_audit_is_confirmed(
    tmp_path: Path, book_under_review: Path, working_membership_provider, monkeypatch, capsys
) -> None:
    """An update whose data stage bound its own universe and then stopped for a full-history audit
    resumes, once the agent confirms the audit the data update proposes, as the same Task on that
    universe. Long (about 2.5 min): a copy of the real research installation, activated."""

    clock = [datetime(2026, 9, 11, 23, 5, tzinfo=UTC)]
    provider = working_membership_provider(book_under_review)
    provider.unavailable = False
    provider.restate_held_price("SAA")
    with forward_copy(
        tmp_path,
        monkeypatch,
        capsys,
        workspace=book_under_review,
        provider=provider,
        clock=lambda: clock[0],
    ) as (live, cli, attempts):
        # Activation admits the update; its data stage binds the candidate retry's universe, then
        # the restated bar stops it for the audit.
        provider_stopped(live)
        registry = live.session.task_control_registry
        (stopped,) = [t for t in registry.tasks() if t.task_kind == ADVANCEMENT_TASK_KIND]
        task = str(stopped.task_id)
        audit_code = "data.full_history_audit_approval_required"
        assert (stopped.lifecycle.value, stopped.failure_code) == ("BLOCKED", audit_code), stopped
        own = live.operations.data_update._registry().working_binds()[-1]
        assert (own.owner_task, own.authority) == (task, "candidate_preparation"), own
        # The data update's plan finds that stop and proposes its audit; the agent confirms it.
        planned_at, confirmed_at, resumed_at = (tmp_path / f"{n}.json" for n in "pcr")
        _, planned = cli("data-update", "plan", "--output", str(planned_at))
        assert planned["data"]["change"]["action"] == "FULL_HISTORY_AUDIT", planned
        _, confirmed = cli(
            "request", "--from", str(planned_at), "--action", "confirm",
            "--output", str(confirmed_at),
        )  # fmt: skip
        assert confirmed["data"]["status"] == "APPROVED", confirmed
        assert confirmed["data"]["task_id"] == task, confirmed
        plan_hash = stopped.input.payload["plan"]["content_hash"]
        assert confirmed["data"]["next_requests"]["resume"] == {
            "operation": "RESEARCH_UPDATE_RUN",
            "update_plan_hash": plan_hash,
        }, confirmed
        # The offered run resumes the same Task on the universe its own stage bound, and its data
        # stage runs again with the audit admitted.
        _, resumed = cli(
            "request", "--from", str(confirmed_at), "--action", "resume", "--wait",
            "--output", str(resumed_at),
        )  # fmt: skip
        seen = with_lifecycle(resumed, registry, task)
        assert resumed.get("failure_code") != "research_update.binding_changed", seen
        moved = resumed["data"]["admission"]["resumed_on_own_move"]
        assert (moved["plan_hash"], moved["cycle_id"], moved["owner_task"]) == (
            plan_hash,
            own.cycle_id,
            task,
        ), seen
        assert resumed["data"]["admission"]["task_id"] == task, seen
        assert attempts(task)["update_inputs"] == 2, seen
        assert registry.task(UUID(task)).failure_code != audit_code, seen
        updates = [t.task_id for t in registry.tasks() if t.task_kind == ADVANCEMENT_TASK_KIND]
        assert updates == [UUID(task)], seen


def _held_data(provider: list[HeldDataProvider]) -> Callable[[Path], HeldDataProvider]:
    """The copy's own bars through Monday 2026-09-14, refused until a test says the provider's
    bars are final."""

    def build(workspace: Path) -> HeldDataProvider:
        provider.append(HeldDataProvider(workspace, through=date(2026, 9, 14)))
        provider[0].unavailable = True
        # A recorded signal that the day's bars are not final yet: the provider asks to wait.
        provider[0].unavailable_code = "data.daily_bar_not_final"
        return provider[0]

    return build


def _until(
    found: Callable[[], object],
    what: str,
    live: LocalPortfolioWebSession,
    automation: Callable[[], object] | None = None,
) -> Any:
    """What `found` returns once it is something, read every second within half an hour; else
    every Task the Host holds, with its worker's failure where its command raised one, and the
    automation's own read when given, so a red names whether its cycle ran, refused or waits."""
    end = time.monotonic() + 1800.0
    while time.monotonic() < end:
        if value := found():
            return value
        time.sleep(1)
    tasks = [
        (str(t.task_id), t.task_kind, t.lifecycle.value, t.failure_code)
        + ((failure,) if (failure := live.dispatcher.failure(t.task_id)) else ())
        for t in live.session.task_control_registry.tasks()
        if t.task_kind != "study_verification_sweep"
    ]
    shown = ""
    if automation is not None:
        try:
            shown = "\nautomation show: " + json.dumps(automation(), indent=1, default=str)
        except Exception as error:  # the Tasks above still name the red
            shown = f"\nautomation show failed: {type(error).__name__}: {error}"
    raise AssertionError(f"{what}: {json.dumps(tasks, indent=1)}{shown}")


@pytest.mark.real_evidence
def test_the_daily_update_resumes_its_deferral_then_goes_on_to_the_next_session(
    tmp_path: Path, book_under_review: Path, monkeypatch, capsys
) -> None:
    """the real Host's daily automation resumes Friday's deferral at its retry time,
    publishes Friday once the provider's bars are final, and plans Monday on that publication.
    Nothing queues behind the deferral. Offline: the provider serves the copy's own bars."""

    clock = [datetime(2026, 9, 11, 22, tzinfo=UTC)]  # Friday's bars are due
    held: list[HeldDataProvider] = []
    with forward_copy(
        tmp_path,
        monkeypatch,
        capsys,
        workspace=book_under_review,
        provider_from=_held_data(held),
        clock=lambda: clock[0],
    ) as (live, cli, attempts):
        provider, registry = held[0], live.session.task_control_registry
        automation = live.operations.automation
        assert automation is not None

        def updates() -> list[Any]:
            return [t for t in registry.tasks() if t.task_kind == ADVANCEMENT_TASK_KIND]

        def daily() -> dict[str, Any]:
            return cli("automation", "show")[1]["data"]

        def armed(at: str) -> bool:
            # A failed cycle ends the wait with the automation's read, never a timeout.
            read = daily()
            assert read["failure_code"] is None, json.dumps(read, indent=1, default=str)
            return bool(read["next_due_at"] == at)

        def wake(at: datetime) -> None:
            # The scheduler's own timer firing at `at`: it signals only work due by then.
            clock[0] = at
            assert automation.wake.signal_due_work(at), json.dumps(daily(), default=str)

        on = _json(
            live,
            "/api/research-update/automation",
            method="POST",
            payload={"automation_enabled": True, "automation_package_ids": [PACKAGE]},
        )
        assert on["status"] == "ENABLED_SERVICE_LIFETIME", on
        friday = _until(
            lambda: next((t for t in updates() if t.lifecycle.value == "DEFERRED"), None),
            "Friday's update deferred",
            live,
            daily,
        )
        _, read = cli("research-update", "show", "--task", str(friday.task_id))
        retry, seen = (
            read["data"]["retry_after_at"],
            with_lifecycle(read, registry, str(friday.task_id)),
        )
        assert (read["data"]["status"], retry is not None) == ("DEFERRED", True), seen
        # The automation wakes at the deferral's retry time, not at Monday's session, and nothing
        # queues behind the deferral, the Host's own sweep among them.
        _until(lambda: armed(retry), "armed at the retry time", live, daily)
        assert [t.task_kind for t in registry.tasks() if t.lifecycle.value == "QUEUED"] == []
        # By its retry time the provider's bars are final: the automation resumes the same Task
        # from the stage it deferred in, and it publishes Friday.
        provider.unavailable = False
        wake(datetime.fromisoformat(retry) + timedelta(minutes=1))
        _until(
            lambda: registry.task(friday.task_id).lifecycle.value == "SUCCEEDED",
            "Friday published",
            live,
            daily,
        )
        assert attempts(str(friday.task_id))["update_inputs"] == 2
        # Monday's bars are ready: its cycle plans Monday from Friday's publication, with no
        # person acting. Monday's positions published are (c)'s to read.
        _, published = cli("research-update", "show", "--task", str(friday.task_id))
        friday_publication = published["data"]["publication"]["content_hash"]
        _until(lambda: armed("2026-09-14T22:00:00+00:00"), "armed at Monday", live, daily)
        wake(datetime(2026, 9, 14, 22, tzinfo=UTC))
        monday = _until(
            lambda: next((t for t in updates() if t.task_id != friday.task_id), None),
            "Monday planned",
            live,
            daily,
        )
        planned = monday.input.payload["plan"]
        assert (planned["target"], planned["parent_hash"]) == (
            "2026-09-14",
            friday_publication,
        ), planned
        assert len(updates()) == 2, [(t.task_id, t.lifecycle.value) for t in updates()]
        assert daily()["status"] == "ENABLED_SERVICE_LIFETIME"
        # The person turns the daily update off: nothing reads Monday's update as the Host stops.
        _json(
            live,
            "/api/research-update/automation",
            method="POST",
            payload={"automation_enabled": False, "automation_package_ids": []},
        )
        cli("task", "cancel", str(monday.task_id))


@pytest.mark.real_evidence
def test_a_plan_answers_the_update_that_waits_and_a_cancelled_one_leaves_a_way_on(
    tmp_path: Path, book_under_review: Path, working_membership_provider, monkeypatch, capsys
) -> None:
    """A plan answers the update that waits, and a cancelled one leaves a way on, never a stranded
    workspace. Long (about 3 min): a real installation's deferral, cancel and data update."""

    clock = [datetime(2026, 9, 14, 23, tzinfo=UTC)]
    provider = working_membership_provider(book_under_review)
    with forward_copy(
        tmp_path,
        monkeypatch,
        capsys,
        workspace=book_under_review,
        provider=provider,
        clock=lambda: clock[0],
    ) as (live, cli, _attempts):
        # Activation admits this same update; let that attempt reach its provider stop.
        provider_stopped(live)
        registry = live.session.task_control_registry
        plan = tmp_path / "plan.json"
        # Activation admitted Monday's update, the latest settled close: its plan, run, waits.
        code, planned = cli("research-update", "plan", "--package", PACKAGE, "--output", str(plan))
        assert code == 0, planned
        task = planned["data"]["in_flight"]["task_id"]
        # A Daily's first read, in the bounded default view, names the book that runs forward,
        # and the update with no package named answers that book's same update.
        shell = ["--workspace", str(live.workspace), "workspace", "show"]
        assert main(shell, serve=lambda _: 99) == 0
        shown = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert shown["data"]["runs_forward"] == [
            {"strategy_package_id": PACKAGE, "status": "ACTIVE"}
        ], shown.get("omitted_sections")
        code, unnamed = cli("research-update", "plan")
        assert code == 0, unnamed
        assert unnamed["data"]["update_plan_hash"] == planned["data"]["update_plan_hash"]
        code, deferred = cli("research-update", "show", "--task", task)
        retry = deferred["data"].get("retry_after_at")
        seen = with_lifecycle(deferred, registry, task)
        assert deferred["task_id"] == task
        assert registry.task(UUID(task)).lifecycle.value == "DEFERRED", seen
        assert (code, deferred["data"]["status"], retry is not None) == (3, "DEFERRED", True), seen
        # A plan of the strategy for another session answers the update that waits.
        later = tmp_path / "later.json"
        code, again = cli(
            "research-update", "plan", "--package", PACKAGE, "--through", "2026-09-11",
            "--output", str(later),
        )  # fmt: skip
        assert code == 0, again
        assert again["data"]["update_plan_hash"] == planned["data"]["update_plan_hash"], again
        assert again["data"]["target_session"] == "2026-09-14", again
        code, early = cli("research-update", "run", "--from", str(later))
        assert (code, early["failure_code"]) == (2, "workspace_data_update.retry_not_due"), early
        assert early["data"]["retry_after_at"] == retry, early
        updates = [t.task_id for t in registry.tasks() if t.task_kind == ADVANCEMENT_TASK_KIND]
        assert updates == [UUID(task)], updates
        # A study verification asked for meanwhile waits for the running place, owned: the
        # Supervisor's pass finds nothing parked.
        code, sweep = cli("study", "verify-all")
        verifying = sweep["data"]["task_id"]
        assert registry.task(UUID(verifying)).lifecycle.value == "QUEUED", sweep
        live.operations.supervisor.supervise_once()
        code, waiting = cli("task", "show", verifying)
        seen = with_lifecycle(waiting, registry, verifying)
        assert waiting["data"]["lifecycle"] == "QUEUED", seen
        assert not waiting["data"].get("incident"), seen
        # The person cancels the deferral: the verification it held back runs. Its data stage had
        # bound its candidate list: the cancel returns it to its Panel's own and says so.
        code, cancelled = cli("task", "cancel", task)
        assert registry.task(UUID(task)).lifecycle.value == "CANCELLED", cancelled
        assert "restored_membership" in cancelled["data"], {
            "status": cancelled["data"].get("status"),
            "authorities": [
                (bind.authority, bind.owner_task == task)
                for bind in live.operations.data_update._registry().working_binds()
            ],
            "provider_calls": provider.calls[:8],
        }
        assert cancelled["data"]["restored_membership"]["owner_task"] == task, cancelled
        _until(
            lambda: registry.task(UUID(verifying)).lifecycle.value == "SUCCEEDED",
            "the verification ran",
            live,
        )
        # The next plan plans, restoring nothing twice; the data update settles what was left.
        code, replanned = cli("research-update", "plan", "--package", PACKAGE)
        seen = with_lifecycle(replanned, registry, None)
        assert code == 0 and "restored_membership" not in replanned["data"], seen
        data_plan = tmp_path / "data-plan.json"
        code, planned_data = cli("data-update", "plan", "--output", str(data_plan))
        assert code == 0 and planned_data["data"]["status"] == "PLANNED", planned_data
        code, waits = cli("data-update", "run", "--from", str(data_plan), "--wait")
        data_task, data_retry = waits["data"]["task_id"], waits["data"]["retry_after_at"]
        seen = with_lifecycle(waits, registry, data_task)
        assert (code, waits["data"]["lifecycle"]) == (3, "DEFERRED"), seen
        # The data door's next plan answers the data update that waits.
        resumed_plan = tmp_path / "data-again.json"
        code, again = cli("data-update", "plan", "--output", str(resumed_plan))
        assert again["data"]["plan_hash"] == planned_data["data"]["plan_hash"], again
        # When the bars are final, one member's unexplained move still needs a data decision.
        provider.leave_unexplained_move("SAA", date(2026, 9, 14))
        provider.unavailable = False
        clock[0] = datetime.fromisoformat(data_retry) + timedelta(minutes=1)
        code, settled = cli("data-update", "run", "--from", str(resumed_plan), "--wait")
        seen = with_lifecycle(settled, registry, data_task)
        assert settled["data"]["task_id"] == data_task, seen
        assert (code, settled["failure_code"]) == (2, "data.truth_review_required"), seen
        assert settled["next_requests"]["issues"] == {"operation": "DATA_ISSUES"}, seen


def test_current_performance_follows_exact_books_daily_publications_and_keeps_history_fixed(
    tmp_path, monkeypatch
):
    """CONTRACT: the current view reads the book/cost-bound realized window separately."""
    from alphalattice.capabilities.domain_contracts.identity import canonical_hash
    from alphalattice.control.product_host.composition import portfolio_result_context
    from alphalattice.control.product_host.composition.portfolio_research_operations import (
        PortfolioResearchOperations,
    )
    from alphalattice.foundation.causal_outcomes.execution.readers import planned_local_qa_schedule
    from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
        PortfolioDecisionCheckpoint,
        PortfolioUpdatePublication,
        advance_decision_state,
    )
    from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
        REBOUND_RETURN_BOOK_RECIPE,
    )
    from tests.portfolio_strategy_lab.activation_review_support import activation_review_host
    from tests.portfolio_strategy_lab.synthetic_numerical import (
        build_numerical,
        prepared_for,
        snapshot_for,
    )

    with activation_review_host(tmp_path / "workspace") as book:
        live = book.live
        package = next(iter(live.application.resolver.installed_packages().values()))
        n = build_numerical(
            installed_package=package,
            book_recipe=REBOUND_RETURN_BOOK_RECIPE,
            first_day=next(
                point.formation_session
                for point in planned_local_qa_schedule(book.last_session, date(2026, 9, 30))
                if point.formation_session > book.last_session
            ),
        )
        n.checkpoint = PortfolioDecisionCheckpoint.create(
            **{
                k: getattr(n.checkpoint, k)
                for k in PortfolioDecisionCheckpoint.model_fields
                if k not in {"content_hash", "purpose", "activated_at", "book_task_id"}
            },
            purpose="PERSON_ACTIVATED_FORWARD_RESEARCH",
            activated_at=live.clock(),
            book_task_id=book.task_id,
        )
        live.application.ledger.publish_decision_checkpoint(n.checkpoint)
        html_hash, _ = live.application.ledger.publish_html("<html>Synthetic daily holdings</html>")
        prefix, publications, previous = [], [], None
        for offset in range(5):
            index = n.first + offset
            previous = advance_decision_state(
                checkpoint=n.checkpoint,
                previous=previous,
                prepared=prepared_for(n, index),
                observed=snapshot_for(n, index),
                plan_hash=canonical_hash(offset),
                published_at=live.clock(),
            )
            previous = PortfolioUpdatePublication.create(
                **{
                    k: getattr(previous, k)
                    for k in PortfolioUpdatePublication.model_fields
                    if k not in {"content_hash", "html_hash"}
                },
                html_hash=html_hash,
            )
            live.application.ledger.publish_decision_update(previous)
            prefix.append(previous)
            publications.append(
                {
                    **live.operations.updates.publication_body(
                        n.checkpoint, previous, tuple(prefix), task_id=UUID(int=offset + 1)
                    ),
                    "date_risk": {
                        "risk_status": "NOT_EVALUATED",
                        "reason": "risk_research.installed_risk_surface_absent",
                    },
                    "review_selector": {
                        "update_task_id": str(UUID(int=offset + 1)),
                        "update_publication_hash": previous.content_hash,
                        "position_basis": "CONDITIONAL_ESTIMATE"
                        if previous.pending_proposal
                        else "OBSERVED_RESEARCH_ENTRY",
                    },
                    "review_standing": {"status": "NOT_REVIEWED"},
                }
            )
        current = publications[3]
        original = PortfolioResearchOperations.execute
        requests = []

        def read(owner, request, **kwargs):
            if request.operation in {"RESEARCH_UPDATE_READBACK", "PORTFOLIO_UPDATE_READBACK"}:
                requests.append(request)
                assert request.strategy_package_id == package.strategy_id
                return (
                    current
                    if request.operation == "RESEARCH_UPDATE_READBACK"
                    else {"status": "NO_PORTFOLIO_UPDATE"}
                )
            return original(owner, request, **kwargs)

        monkeypatch.setattr(PortfolioResearchOperations, "execute", read)
        monkeypatch.setattr(
            portfolio_result_context,
            "forward_update_read_requests",
            lambda _operations, **_selection: (
                PortfolioResearchOperationRequest(
                    operation="RESEARCH_UPDATE_READBACK",
                    task_id=UUID(current["task_id"]),
                    strategy_package_id=package.strategy_id,
                ),
            ),
        )
        path = (
            f"/api/workbench/portfolio?task_id={book.task_id}&portfolio_session={book.last_session}"
        )
        pinned = _json(live, path)
        before_holdings_read = len(requests)
        selected_holdings = _json(live, path + "&scope=holdings")
        assert len(requests) == before_holdings_read  # No daily/model closure for a date change.
        assert "rolling_performance" not in selected_holdings
        assert "forward_holdings" not in selected_holdings
        assert selected_holdings["subject"] == pinned["subject"]
        assert selected_holdings["holdings"] == pinned["holdings"]
        first = _json(live, path + "&performance=latest")
        assert (
            live.operations.execute(
                PortfolioResearchOperationRequest(
                    operation="PORTFOLIO_READBACK",
                    task_id=book.task_id,
                    portfolio_session=book.last_session.isoformat(),
                    performance="latest",
                ),
                caller="EXTERNAL_AUTOMATION",
            )
            == first
        )
        assert first["forward_performance"]["available"] is True
        assert len(first["forward_performance"]["series"]) == 2
        assert (
            first["forward_performance"]["cost_bps_per_side"]
            == pinned["declaration"]["cost_bps_per_side"]
        )
        assert first["forward_performance"]["selected_window_metric_provenance"][
            "source_book_task_id"
        ] == str(book.task_id)
        assert (
            first["forward_holdings"]["publication_hash"] == current["publication"]["content_hash"]
        )
        assert first["forward_holdings"]["source_book_task_id"] == str(book.task_id)
        assert first["forward_holdings"]["formation_session"] != first["subject"]["session"]
        assert first["forward_holdings"]["holdings"] != first["holdings"]
        for key in ("date_risk", "review_selector", "review_standing"):
            assert first["forward_holdings"][key] == current[key]
        current = publications[4]
        second = _json(live, path + "&performance=latest")
        assert len(second["forward_performance"]["series"]) == 3
        assert (
            second["forward_performance"]["selected_window_metrics"]
            != first["forward_performance"]["selected_window_metrics"]
        )
        assert (
            second["forward_holdings"]["publication_hash"]
            != first["forward_holdings"]["publication_hash"]
        )
        assert (
            second["forward_holdings"]["observed_through"]
            != first["forward_holdings"]["observed_through"]
        )
        assert second["forward_holdings"]["review_selector"] == current["review_selector"]
        reopened = _json(live, path)
        for key in ("subject", "holdings", "holdings_basis", "position", "metrics", "series"):
            assert second[key] == reopened[key] == pinned[key]
        assert all(request.strategy_package_id == package.strategy_id for request in requests)
        current = {
            **current,
            "realized_performance": {
                **current["realized_performance"],
                "source_book_task_id": str(UUID(int=999)),
            },
        }
        # Identical strategy names still cannot borrow another book's activation history.
        assert _json(live, path + "&performance=latest")["forward_performance"] == {
            "status": "NO_REALIZED_FORWARD_PUBLICATION",
            "available": False,
        }


def test_activation_over_the_real_storage_cap_is_a_worded_http_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Activation names the storage cap and a Python-visible allocation refusal."""
    from pyarrow import ArrowMemoryError

    from alphalattice.control.product_host.composition import research_workspace
    from alphalattice.control.product_host.composition.research_workspace import (
        read_research_workspace_manifest,
    )
    from alphalattice.control.product_host.storage.inventory import (
        managed_file_inventory,
        unique_managed_bytes,
    )
    from alphalattice.interface.local_application.cli_contract import (
        ANSWER_LANGUAGE,
        refusal_words,
        worded,
    )
    from tests.portfolio_strategy_lab.activation_review_support import activation_review_host
    from tests.portfolio_strategy_lab.storage_capacity_support import sparse_capacity_ballast

    with activation_review_host(tmp_path / "workspace") as book:
        live = book.live
        cap = live.operations.storage.capacity_cap_bytes()
        configured = _json(
            live,
            "/api/workspace/storage/cap",
            method="POST",
            payload={"storage_cap_bytes": str(cap)},
        )
        assert configured["capacity"]["cap_bytes"] == cap
        manifest = read_research_workspace_manifest(live.workspace)
        checkpoints = live.application.ledger.root / "decision-checkpoints"
        before = set(checkpoints.glob("*.json"))
        activation = type(live.operations.activations)

        def allocation_refused(*_args: object) -> None:
            raise ArrowMemoryError("the allocator refused the request")

        with monkeypatch.context() as failed:
            failed.setattr(activation, "activate", allocation_refused)
            response = _activation_result(live, str(book.task_id))
        assert response["status"] == "REFUSED"
        assert response["failure_code"] == "execution.memory_allocation_refused"
        with sparse_capacity_ballast(live.workspace, cap_bytes=cap) as ballast:
            assert ballast.stat().st_size > cap
            status, _headers, raw = _request(
                live,
                "/api/strategy/activate",
                method="POST",
                payload={"task_id": str(book.task_id)},
            )
            refused = json.loads(raw)
            code = "storage.managed_capacity_exceeded"
            assert (status, refused["status"], refused["failure_code"]) == (
                200,
                "REFUSED",
                code,
            ), refused
            assert refused["detail"] == refusal_words(code)["detail"]
            assert refused["next_requests"] == {
                "cap": {"operation": "STORAGE_CAP_SHOW"},
                "storage": {"operation": "STORAGE_READBACK"},
                "cleanup": {"operation": "STORAGE_PLAN"},
            }
            assert unique_managed_bytes(managed_file_inventory(live.workspace)) > cap
            language = ANSWER_LANGUAGE.set("zh")
            try:
                assert worded(refused["detail"]) == worded(refusal_words(code)["detail"])
                assert worded(refused["detail"]) != refused["detail"]
            finally:
                ANSWER_LANGUAGE.reset(language)
            assert set(checkpoints.glob("*.json")) == before
            assert read_research_workspace_manifest(live.workspace) == manifest
        assert not ballast.exists()

        publish = research_workspace.publish_research_workspace_manifest
        manifest_readback_due = False

        def publish_then_refuse_readback(workspace, updated):
            nonlocal manifest_readback_due
            path = publish(workspace, updated)
            manifest_readback_due = True
            return path

        def read_manifest(workspace):
            nonlocal manifest_readback_due
            if manifest_readback_due:
                manifest_readback_due = False
                allocation_refused()
            return read_research_workspace_manifest(workspace)

        with monkeypatch.context() as failed:
            failed.setattr(
                research_workspace,
                "publish_research_workspace_manifest",
                publish_then_refuse_readback,
            )
            failed.setattr(research_workspace, "read_research_workspace_manifest", read_manifest)
            failed.setattr(activation, "dates", allocation_refused)
            response = _activation_result(live, str(book.task_id))
        assert not manifest_readback_due
        published = read_research_workspace_manifest(live.workspace)
        assert published.decision_updates
        assert response["status"] == "ACTIVATED"
        assert response["manifest_readback"] == {
            "status": "REFUSED",
            "failure_code": "execution.memory_allocation_refused",
        }
        assert response["strategy_dates"] is None
        assert response["date_readback"]["failure_code"] == "execution.memory_allocation_refused"
        assert "plan" in response["update"]
        assert published.manifest_hash == response["workspace_manifest_hash"]
        assert any(
            binding.checkpoint_hash == response["checkpoint_hash"]
            for binding in published.decision_updates
        )
