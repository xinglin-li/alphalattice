"""The exact book's activation standing through the product's real readers."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic
from uuid import UUID, uuid4

import numpy as np
import pytest

from alphalattice.capabilities.portfolio_backtesting.metrics import evaluate_net_simple_return_path
from alphalattice.interface.local_application.cli import main
from tests._support.alternative_evidence_desk_fixtures import (
    review_on_the_store as review_on_the_store,
)
from tests.portfolio_strategy_lab.activation_review_support import (
    PACKAGE,
    activation_cli,
    publish_activation_review,
)
from tests.portfolio_strategy_lab.cli_support import _cli
from tests.portfolio_strategy_lab.host_requests import _activation_result, _json
from tests.portfolio_strategy_lab.local_web_support import TEST_PACKAGE

pytestmark = pytest.mark.usefixtures("review_on_the_store")  # its review runs on the Host's store


@pytest.mark.parametrize("reviewed", [True], ids=["reviewed"])
def test_every_activation_surface_reads_the_exact_books_published_review(
    tmp_path, capsys, reviewed, monkeypatch
):
    """Activation surfaces read the exact book's published review without starting research work."""

    from alphalattice.control.product_host.composition import strategy_activation_task
    from alphalattice.interface.local_application.cli_contract import refusal_words
    from alphalattice.interface.local_application.client import LocalResearchClient
    from tests.alternative_evidence_desk.review_http_support import build_authority
    from tests.portfolio_strategy_lab.activation_review_support import activation_review_host

    with activation_review_host(
        tmp_path / "workspace",
        review_authority_for_report=lambda report: build_authority(
            tmp_path=tmp_path, report=report
        ),
    ) as book:
        live, task_id, result_hash = book.live, str(book.task_id), book.result_hash
        view = publish_activation_review(live, result_hash) if reviewed else None
        # An unrelated current analysis selection must not hide this book's published review.
        live.review.selected_analysis_publication_hash = "f" * 64
        before = (
            len(live.session.task_control_registry.tasks()),
            live.review.artifacts.write_count,
        )
        raw = activation_cli(live, capsys, "result", "show", result_hash)
        standing = raw["review_standing"]
        assert raw["standing"]["activation"] == "A_PERSON_MAY_ACTIVATE"
        # Saved-window facts remain beside the book's review in the combined answer.
        assert raw["selected_window_metrics"]["cumulative_return"] == (
            book.report.window_cumulative_net_wealth - 1.0
        )
        assert raw["selected_window_metrics"]["cost_bps"] == float(
            raw["readouts"]["platform_one_way_cost_bps"]
        )
        assert "annualized_return" in raw["selected_window_metrics"]
        assert raw["selected_window_metric_provenance"]["status"] == (
            "DERIVED_FROM_SEALED_NET_RETURN_PATH"
        )
        assert standing["book_selector"] == {"result_hash": result_hash}
        if view is None:
            assert standing["status"] == "NOT_REVIEWED"
            assert standing["detail"] == "This book has not been reviewed."
            assert standing["coverage"] is standing["cro"] is standing["published_at"] is None
        else:
            assert standing["status"] == "REVIEWED"
            assert standing["review_publication_hash"] == view.publication.publication_hash
            assert standing["published_at"] == view.publication.published_at.isoformat()
            assert standing["evidence_as_of"] == view.dossier.evidence_as_of.isoformat()
            coverage = standing["coverage"]
            assert coverage["prepared"]["scope"] == "ANALYSIS_LINKED_PACKETS"
            assert coverage["prepared"]["with_preparation_receipt"] > 0
            assert coverage["prepared"]["preparation_unknown"] == 0
            assert coverage["analyzed"]["scope_issuers"] == len(view.dossier.issuers)
            assert coverage["reviewed"]["reviewed_ending_weight_coverage"] == (
                view.dossier.coverage.reviewed_ending_weight_coverage
            )
            assert standing["cro"] == {
                "route": view.recommendation.route.value,
                "review_state": view.recommendation.review_state.value,
                "reasons": list(view.recommendation.reasons),
            }
        compact = activation_cli(live, capsys, "result", "show", result_hash, view="compact")
        assert compact["standing"]["statements"] == raw["standing"]["statements"]
        concise = compact["review_standing"]
        # Compact CLI references are executable short names; the standing facts stay whole.
        for field in standing.keys() - {
            "book_selector",
            "review_publication_hash",
            "next_requests",
        }:
            assert concise[field] == standing[field]
        assert result_hash.startswith(concise["book_selector"]["result_hash"])
        if reviewed:
            assert standing["review_publication_hash"].startswith(
                concise["review_publication_hash"]
            )
        positioned = activation_cli(
            live, capsys, "result", "show", result_hash, "--session", book.last_session.isoformat()
        )
        assert positioned["review_standing"] == standing
        assert positioned["selected_window_metrics"] == raw["selected_window_metrics"]
        body = positioned
        store = live.service.application.ledger
        execution = store.load_execution(book.report.execution_ledger_hash)
        economics = store.load_economics(book.report.economic_ledger_hash)
        net = np.asarray(
            [
                economics.net_simple_returns[i]
                for i, session in enumerate(execution.formation_sessions)
                if book.report.window_guard.selected_start
                <= session
                <= book.report.window_guard.selected_end
            ],
            dtype=np.float64,
        )
        expected = evaluate_net_simple_return_path(net_simple_returns=net)
        absences = body["selected_window_metric_absences"]
        benchmark_absences = {
            "information_ratio",
            "benchmark_relative_return",
            "beta",
            "tracking_error",
            "zero_cash_jensen_alpha",
        }
        assert set(absences) == benchmark_absences | (
            {"sortino"} if not np.isfinite(expected.sortino) else set()
        )
        assert all(
            set(absences[name]) == {"status", "reason", "detail"}
            and absences[name]["status"] == "UNAVAILABLE"
            and absences[name]["reason"] == "NOT_RECORDED_IN_DECLARED_PATH_REPORT"
            and absences[name]["detail"]
            for name in benchmark_absences
        )
        if not np.isfinite(expected.sortino):
            assert absences["sortino"]["reason"] == "ZERO_DOWNSIDE_DEVIATION"
        assert raw["selected_window_metric_absences"] == absences

        offered = activation_cli(live, capsys, "strategy-book", "controls", "--package", PACKAGE)[
            "activation"
        ]
        assert offered["next_requests"]["activate"]["task_id"] == task_id
        assert offered["review_standing"] == standing
        assert offered["review_holdings"]["claim"] == "BOOK_LAST_HOLDINGS_NOT_NEXT_POSITIONS"
        assert "reviewed" not in offered["review_holdings"]["detail"].lower()
        shown = activation_cli(live, capsys, "workspace", "show")
        (intent,) = [i for i in shown["intents"] if i.get("strategy_package_id") == PACKAGE]
        assert intent["activation"]["review_standing"] == standing
        books_request = {"operation": "CONTROLS", "strategy_package_id": PACKAGE}
        plan_request = {"operation": "RESEARCH_UPDATE_PLAN", "strategy_package_id": PACKAGE}
        first = LocalResearchClient(live.workspace)
        discovered = first.request(include_context=True)
        (forward,) = [
            row for row in discovered["intents"] if row.get("strategy_package_id") == PACKAGE
        ]
        assert forward["flow"] == "RUN_FORWARD"
        assert forward["activation"] == offered
        assert forward["activation"]["status"] == "INACTIVE"
        assert forward["next_requests"] == {"books": books_request}
        idle = first.request(plan_request)
        assert idle["status"] == "REFUSED"
        assert idle["failure_code"] == "portfolio_update.not_installed"
        assert idle["next_requests"] == {"books": books_request}
        assert idle["activation"] == offered
        assert (
            main(
                [
                    "--workspace",
                    str(live.workspace),
                    "--view",
                    "full",
                    "research-update",
                    "plan",
                    "--package",
                    PACKAGE,
                ],
                serve=lambda _: 99,
            )
            == 2
        )
        refused_cli = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert refused_cli["outcome"] == "REFUSED"
        assert refused_cli["failure_code"] == "portfolio_update.not_installed"
        assert refused_cli["detail"] == refused_cli["data"]["detail"] == idle["detail"]
        assert refused_cli["data"]["next_requests"] == {"books": books_request}
        assert refused_cli["data"]["activation"] == offered
        fresh = LocalResearchClient(live.workspace)
        book_controls = fresh.request(idle["next_requests"]["books"])
        assert book_controls["strategy_package_id"] == PACKAGE
        assert book_controls["activation"] == offered
        activate_request = book_controls["activation"]["next_requests"]["activate"]
        assert activate_request == {"operation": "STRATEGY_ACTIVATE", "task_id": task_id}
        denied = fresh.request(activate_request)
        assert denied["status"] == "REFUSED"
        assert denied["failure_code"] == "strategy_activation.human_confirmation_required"
        assert fresh.request(books_request)["activation"] == offered
        panel = _json(
            live,
            f"/api/workbench/portfolio?task_id={task_id}"
            f"&portfolio_session={book.last_session.isoformat()}",
        )
        # the Strategies page tells the same book: one card, a recorded figure, and none of a year
        [card] = _json(live, "/api/workbench/strategies")["strategies"]
        recorded = raw["selected_window_metrics"]
        told = {figure["name"]: figure["value"] for figure in card["opened"]}
        assert (card["key"], card["state"]) == (task_id, "saved")
        fallen = f"{abs(100 * recorded['maximum_drawdown']):.0f}%"
        assert told["Max drawdown"].lstrip("\u2212") == fallen
        assert told.keys().isdisjoint({"Annual", "Sharpe", "Volatility"})
        assert panel["standing"] == raw["standing"]
        assert panel["review_standing"] == standing
        assert panel["metricAbsences"] == raw["selected_window_metric_absences"]
        for alias, name in (
            ("annual", "annualized_return"),
            ("vol", "annualized_volatility"),
            ("drawdown", "maximum_drawdown"),
            ("sharpe", "sharpe"),
            ("sortino", "sortino"),
        ):
            if name not in body["selected_window_metrics"]:
                assert panel["metrics"][alias] is None
        for alias in (
            "informationRatio",
            "benchmarkRelative",
            "beta",
            "trackingError",
            "jensenAlpha",
        ):
            assert panel["metrics"][alias] is None

        assert (
            len(live.session.task_control_registry.tasks()),
            live.review.artifacts.write_count,
        ) == (before)
        # A first use stands open beside it, and this strategy is none of its own.
        declared = {
            "kind": "FIRST_USE",
            "title": "First use",
            "objective": "Build another reviewed book.",
            "target_date": live.operations.dispatcher.clock().date().isoformat(),
            "first_use_list": "large",
            "criteria": [{"criterion_id": "book", "text": "A reviewed book."}],
        }
        opened = fresh.request(
            {"operation": "GOAL_OPEN", "goal_declaration": declared, "change_reason": "First"}
        )
        goals = live.operations.goals
        beside = goals.first_use()
        assert beside is not None and goals.first_use_delegation(beside)["active"], opened
        routes = _json(live, "/api/session")["routes"]
        route = routes.get("STRATEGY_ACTIVATE_RUN", routes["STRATEGY_ACTIVATE"])["path"]
        entered, release = Event(), Event()
        committed, finish_handoff = Event(), Event()
        first_update = strategy_activation_task.first_update
        activations = live.operations.activations
        run_activation = activations.activate

        def held(book_id):
            entered.set()
            assert release.wait(15), "the serving-path checks did not finish"
            return run_activation(book_id)

        def held_handoff(host, activated, provenance):
            assert activated["status"] == "ACTIVATED"
            committed.set()
            assert finish_handoff.wait(15), "the cancellation check did not finish"
            return first_update(host, activated, provenance)

        with monkeypatch.context() as blocked, ThreadPoolExecutor(max_workers=1) as callers:
            blocked.setattr(activations, "activate", held)
            blocked.setattr(strategy_activation_task, "first_update", held_handoff)
            try:
                deadline = monotonic() + 300.0
                try:
                    admitted = _json(
                        live, route, method="POST", payload={"task_id": task_id}, timeout=3.0
                    )
                except TimeoutError:
                    pytest.fail("Activation did not return its Task ID while the step was held")
                assert admitted["status"] == "ADMITTED" and admitted["task_id"] != task_id
                assert entered.wait(5)
                joined = _json(
                    live, route, method="POST", payload={"task_id": task_id}, timeout=3.0
                )
                assert joined["status"] == "JOINED" and joined["task_id"] == admitted["task_id"]
                follower = callers.submit(
                    _activation_result, live, lambda _: admitted, deadline=deadline
                )
                status = fresh.request({"operation": "STATUS", "task_id": task_id}, timeout=3)
                assert status["lifecycle"] == "SUCCEEDED"
                exit_code, followed, _stdout = _cli(
                    live.workspace,
                    "--request-timeout",
                    "3",
                    "task",
                    "show",
                    task_id,
                    "--wait",
                    "--max-wait",
                    "3",
                )
                assert exit_code == 0 and followed["data"]["lifecycle"] == "SUCCEEDED"
                held_status = fresh.request(
                    {"operation": "STATUS", "task_id": admitted["task_id"], "wait_seconds": 0.1},
                    timeout=3,
                )
                assert held_status["lifecycle"] == "RUNNING"
                assert not follower.done()
                release.set()
                assert committed.wait(30)
                task_read = {"operation": "STATUS", "task_id": admitted["task_id"]}
                activated_status = fresh.request(task_read, timeout=3)
                assert activated_status["current_stage"] == "first_update"
                assert activated_status["cancel_available"] is False
                cancelled = fresh.request({**task_read, "operation": "CANCEL"}, timeout=3)
                assert cancelled["cancel_requested"] is False
            finally:
                release.set()
                finish_handoff.set()
            activated = follower.result(timeout=300)
        assert activated["task_id"] == admitted["task_id"]
        assert activated["lifecycle"] == "SUCCEEDED", {
            k: activated.get(k)
            for k in (
                "failure_code",
                "latest_failure_code",
                "failure_cause",
                "worker_failure",
                "current_stage",
            )
        }
        activated = activated["activation_result"]
        assert activated["status"] == "ACTIVATED", activated
        assert activated["fit_calls"] == 0
        assert activated["review_standing"] == standing
        active = activation_cli(live, capsys, "strategy-book", "controls", "--package", PACKAGE)[
            "activation"
        ]
        assert active["status"] == "ACTIVE" and active["review_standing"] == standing
        after = LocalResearchClient(live.workspace)
        active_controls = after.request(books_request)
        assert active_controls["activation"] == active
        assert active_controls["activation"]["book_task_id"] == task_id
        unsupported = after.request(plan_request)
        assert unsupported["failure_code"] == "research_update.model_epoch_unavailable"
        assert unsupported["detail"] == refusal_words(unsupported["failure_code"])["detail"]
        assert unsupported["next_action"] == "READ_STRATEGY_CONTROLS_AND_PLAN_WITH_MODEL_SUPPORT"
        assert unsupported["next_requests"] == {"books": books_request}
        reopened = after.request(include_context=True)
        (forward,) = [
            row for row in reopened["intents"] if row.get("strategy_package_id") == PACKAGE
        ]
        assert forward["activation"] == active
        assert forward["next_requests"] == {"update": plan_request}
        assert not [
            entry
            for entry in goals.store.first_use_attributed(beside.goal_id)
            if str(entry.get("operation")).startswith(("RESEARCH_UPDATE", "ROAD"))
        ]
        # The activation names the person's one-click stop beside its update.
        assert activated["next_requests"] == {
            "update": plan_request,
            "deactivate": {"operation": "STRATEGY_DEACTIVATE", "strategy_package_id": PACKAGE},
        }

        stopped = _json(
            live,
            "/api/strategy/deactivate",
            method="POST",
            payload={"strategy_package_id": PACKAGE},
        )
        assert stopped["status"] == "DEACTIVATED"

        def reactivate(timeout: float) -> dict:
            first = _json(
                live,
                "/api/strategy/activate",
                method="POST",
                payload={"task_id": task_id},
                timeout=timeout,
            )
            if "status" not in first.get("next_requests", {}):
                assert "task_id" not in first and "activation_result" not in first, first
            return first

        legacy = _activation_result(live, reactivate)
        for key in (
            "status",
            "book_task_id",
            "strategy_package_id",
            "review_standing",
            "fit_calls",
        ):
            assert legacy[key] == activated[key]

        def no_review_read(*_args, **_kwargs):
            raise AssertionError("Automation discovery opened full review standing")

        with monkeypatch.context() as metadata:
            metadata.setattr(live.operations.activations, "read_review", no_review_read)
            automation = activation_cli(live, capsys, "automation", "show")
        (running,) = [r for r in automation["runs_forward"] if r["strategy_package_id"] == PACKAGE]
        assert "review_standing" not in running
        for field in (
            "status",
            "book_task_id",
            "first_forward_session",
            "horizon",
            "strategy_dates",
        ):
            assert running[field] == active[field]
        assert activation_cli(live, capsys, "result", "show", result_hash)["standing"][
            "activation"
        ] == ("ACTIVE")
        # Old completed books can retain their Task and ledger without a pipeline manifest.
        # The same activation admission still names the exact book's review in that case.
        lineage = live.application.pipeline.content.root.resolve()
        retained = lineage.with_name("pipeline-not-retained")
        assert lineage.is_relative_to(live.workspace.resolve())
        assert retained.is_relative_to(live.workspace.resolve())
        lineage.rename(retained)
        assert live.application.pipeline.find_for_task(UUID(task_id)) is None
        historical = activation_cli(
            live, capsys, "strategy-book", "controls", "--package", PACKAGE
        )["activation"]
        assert historical["review_standing"] == standing
        historical_report = activation_cli(live, capsys, "result", "show", result_hash)
        assert historical_report["review_standing"] == standing
        assert historical_report["standing"]["activation"] == "ACTIVE"


def test_an_absent_or_inactive_book_keeps_its_selected_way_on(live):
    """An absent or inactive book keeps the selected package in its way on."""
    absent = _json(live, "/api/strategy/activate", method="POST", payload={"task_id": str(uuid4())})
    assert absent["status"] == "REFUSED", absent
    assert absent["failure_code"] == "strategy_activation.book_task_absent"
    installed = {"operation": "CONTROLS", "strategy_package_id": TEST_PACKAGE.strategy_id}
    assert absent["detail"] and absent["next_requests"] == {"books": installed}
    idle = _json(
        live,
        "/api/strategy/deactivate",
        method="POST",
        payload={"strategy_package_id": "RETURN_G6_MU_ONLY"},
    )
    assert idle["status"] == "REFUSED" and idle["failure_code"] == "strategy_activation.not_active"
    package = {"operation": "CONTROLS", "strategy_package_id": "RETURN_G6_MU_ONLY"}
    assert idle["next_requests"] == {"books": package}
    code, scored, _ = _cli(live.workspace, "score", "plan", "--package", "RETURN_G6_MU_ONLY")
    assert code == 2 and scored["next_requests"]["books"] == package, scored
    assert "--package RETURN_G6_MU_ONLY" in scored["next_commands"]["books"]


@pytest.mark.proves("product_host.a_legacy_activation_refuses_or_hands_off_and_joins_at_stop")
@pytest.mark.parametrize("terminal", ["refused", "ended", "in-flight", "zero-route-wait"])
def test_activation_follow_and_stop_leave_no_writer(tmp_path, monkeypatch, terminal):
    """An activation's request and worker each leave their own part of the Host's stop."""
    from alphalattice.control.workspace_runtime.mutation_gate import request_deadline
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )
    from alphalattice.kernel.execution import EVENTS
    from tests.portfolio_strategy_lab.activation_review_support import activation_review_host

    route = "/api/strategy/activate"
    with activation_review_host(tmp_path / "workspace") as book:
        live = book.live
        dispatcher, web, session = live.dispatcher, live.web, live.session
        assert dispatcher is not None and web is not None and session is not None
        lease = session.writer_lease
        assert lease is not None and lease.held
        request = {"task_id": str(book.task_id)}
        read_after_drain = models_started = None
        if terminal == "in-flight":
            entered, read_after_drain, models_started = Event(), Event(), Event()
            read_review = book.activation.read_review
            assert read_review is not None

            def held_review(task_id):
                standing = read_review(task_id)
                (task,) = dispatcher.finishing()
                with EVENTS.subscribed(("task", task)) as moved:
                    entered.set()
                    end = monotonic() + 10
                    seen = 0
                    while not dispatcher.closing:
                        seen = moved.wait(seen, timeout=end - monotonic(), what="activation drain")
                read_after_drain.set()
                return standing

            def read_model_study(_task_id):
                models_started.set()
                raise AssertionError("activation started reading models during Host drain")

            monkeypatch.setattr(book.activation, "read_review", held_review)
            monkeypatch.setattr(book.activation, "read_experiment", read_model_study)

        def admit(timeout: float) -> dict:
            if terminal not in {"in-flight", "zero-route-wait"}:
                return _json(live, route, method="POST", payload=request, timeout=timeout)
            assert live.operations is not None
            wait = 0.2 if terminal == "in-flight" else 0.0
            with request_deadline(monotonic() + wait):
                first = live.operations.execute(
                    PortfolioResearchOperationRequest("STRATEGY_ACTIVATE", task_id=book.task_id)
                )
            assert first["status"] == "ADMITTED", first
            assert first["next_requests"] == {
                "status": {"operation": "STATUS", "task_id": first["task_id"]}
            }
            return first

        try:
            if terminal == "in-flight":
                admit(0.2)
                assert entered.wait(5)
            else:
                result = _activation_result(live, admit)
                assert result["status"] == "ACTIVATED", result
                if terminal == "refused":
                    before = dispatcher.admissions
                    again = _json(live, route, method="POST", payload=request)
                    assert again["failure_code"] == "strategy_activation.already_active"
                    assert dispatcher.admissions == before
        finally:
            live.stop()
            # Close the captured dispatcher even if the assertion finds a leaked scope.
            worker_alive = dispatcher.worker_alive
            if worker_alive:
                dispatcher.close(timeout=5)
        assert not worker_alive and not lease.held and not web.live_request_threads()
        if read_after_drain is not None:
            assert read_after_drain.is_set()
            assert not models_started.is_set()
