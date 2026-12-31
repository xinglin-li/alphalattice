"""A held Friday reaches Monday's positions through the real, offline CLI."""

from __future__ import annotations

import gc
import json
import socket
import sys
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest

from alphalattice.capabilities.alpha_modeling.runtime.service import AlphaModelRuntimeService
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.foundation.causal_outcomes.execution.readers import planned_local_qa_schedule
from alphalattice.foundation.market_data_ops.sources.providers import market_provider
from alphalattice.foundation.market_data_ops.sources.universe import (
    bootstrap_from_candidate_manifest_document,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.cli import main
from alphalattice.interface.local_application.cli_contract import REQUEST_LANGUAGE
from alphalattice.investment.portfolio_strategy_lab.application.task import (
    PORTFOLIO_PUBLIC_TASK_KIND,
    portfolio_research_task_input,
)
from devtools.evaluation.golden_workspaces import remove_tree
from tests.portfolio_strategy_lab.activated_copy import end_preparation_goal
from tests.portfolio_strategy_lab.held_friday_provider import (
    append_friday,
    prepare_friday_parent,
    prepare_friday_sector,
)
from tests.portfolio_strategy_lab.host_requests import _activation_result, _json
from tests.workspace_maintenance.local_data_provider import (
    recording_provider,
)


@pytest.mark.parametrize("status", ("BLOCKED", "DEFERRED", "PROPOSAL_PUBLISHED"))
@pytest.mark.parametrize("broken", (False, True))
def test_prior_positions_keep_the_updates_own_next_requests(
    monkeypatch, status, broken, fake_host, tmp_path, capsys
):
    """adding the previous publication's review must keep the stop's way on."""
    from alphalattice.control.product_host.composition import portfolio_result_context as ops
    from alphalattice.oversight.chief_risk_officer.decision import book_evidence

    schedule = planned_local_qa_schedule(date(2026, 10, 8), date(2026, 10, 8))[0]
    entry_open = schedule.entry_open_at
    expiry_offset = {"PROPOSAL_PUBLISHED": -8400, "BLOCKED": 0, "DEFERRED": 3600}
    expiry = entry_open + timedelta(seconds=expiry_offset[status])
    publication = SimpleNamespace(
        content_hash="a" * 64,
        review_name="a" * 64,
        unpriced_holdings=(),
        left_holdings=(),
        provisional_session=None,
    )  # a pre-digest publication is named by its content hash
    monkeypatch.setattr(ops.PortfolioUpdatePublication, "model_validate", lambda _doc: publication)
    monkeypatch.setattr(
        ops,
        "portfolio_update_positions",
        lambda *_args: SimpleNamespace(
            weights=(0.00684997,),
            changes=None,
            preceding=None,
            basis="CONDITIONAL_ESTIMATE",
            schedule=schedule,
        ),
    )
    kept = {
        "network": {"operation": "NETWORK_ACCESS"},
        "resume": {"operation": "RESEARCH_UPDATE_RUN", "update_plan_hash": "b" * 64},
    }
    later = {"operation": "EVIDENCE_CRO_EXPORT", "review_publication_hash": "c" * 64}
    selectors = []
    standing = {
        "status": "REVIEWED",
        "cro": {"review_state": "PARTIAL"},
        "evidence_as_of": (expiry - timedelta(days=1)).isoformat(),
        "evidence_expires_at": expiry.isoformat(),
        "next_requests": {"review": later},
    }
    made_late = status == "PROPOSAL_PUBLISHED"
    if made_late:
        standing["lapsed"] = "Review expired"
    failure = "product_host.evidence_review_export_subject_mismatch"

    def review_standing(selector):
        selectors.append(selector)
        if broken:
            raise book_evidence.PortfolioEvidenceReviewError(failure)
        return standing

    readback = {
        "status": status,
        "task_id": str(UUID(int=8)),
        "publication": {},
        "history": [],
        "listing_labels": {"fixture-listing": "Fixture"},
        "next_requests": kept,
    }
    answer = ops.position_rows(dict(readback), review=review_standing)
    assert answer["status"] == status
    assert all(answer["next_requests"][key] == value for key, value in kept.items())
    assert answer["next_requests"]["evidence_preview"] == {
        "operation": "EVIDENCE_PREVIEW",
        **answer["review_selector"],
    }
    assert len(answer["position_rows"]) == 1
    assert answer["position_rows"][0]["weight"] == "0.68%"
    assert answer["position_rows"][0]["change_reference"] == {
        "unit": "bps",
        "prior_session": None,
    }
    if broken:
        assert answer["review_standing"]["status"] == "UNREADABLE"
        assert answer["review_standing"]["failure_code"] == failure
        assert "published_review" not in answer["next_requests"]
    else:
        assert answer["review_standing"] == standing
        assert answer["next_requests"]["published_review"] == later
    # A review that runs out before the open is never asked for again: its answer says to when
    # filings were read, by the market's clock.
    assert "review_expiry_warning" not in answer
    if broken:
        assert "filings_read_to" not in answer
    else:
        read_to = (expiry - timedelta(days=1)).astimezone(ZoneInfo("America/New_York"))
        assert f"{read_to:%Y-%m-%d %H:%M}" in answer["filings_read_to"]
        assert answer["filings_read_to"].startswith("Review expired. ") is made_late
    assert selectors[0].request_fields() == answer["review_selector"]
    if status == "PROPOSAL_PUBLISHED" and not broken:
        language = REQUEST_LANGUAGE.set("zh")
        try:
            chinese = ops.position_rows(
                dict(readback),
                review=lambda _: {**standing, "lapsed": "审阅已过期"},
            )
            assert (
                chinese["filings_read_to"]
                == f"审阅已过期. 公告查阅截至纽约时间 {read_to:%Y-%m-%d %H:%M}"
            )
        finally:
            REQUEST_LANGUAGE.reset(language)
        fake_host.answer = {**answer, "html": "<p>held positions</p>"}
        subject = ["research-update", "show", "--task", answer["task_id"]]
        line = ["--workspace", str(tmp_path), *subject]
        assert main(line, serve=lambda _: 99) == 0
        shown = json.loads(capsys.readouterr().out)
        for part in ("html", "listing_labels", "position_rows"):
            assert part in shown["omitted_sections"] and part not in shown["data"]
        assert shown["data"]["summary"]["positions_count"] == 1
        assert shown["data"]["summary"]["top_holdings"] == answer["position_rows"]
        assert shown["data"]["summary"]["position_basis"] == "CONDITIONAL_ESTIMATE"
        days = {day: answer["schedule"][day] for day in ("entry_session", "formation_session")}
        assert shown["data"]["schedule"].items() >= days.items()
        assert shown["data"]["review_standing"]["status"] == standing["status"]
        assert shown["data"]["filings_read_to"] == answer["filings_read_to"]
        assert "review_standing" in shown["omitted_sections"]
        assert "evidence_preview" in shown["next_commands"]  # what may follow is named whole
        assert main(["--view", "full", *line], serve=lambda _: 99) == 0
        full = json.loads(capsys.readouterr().out)
        assert all(full["data"][key] == value for key, value in fake_host.answer.items())
        fake_host.answer.update(status="BLOCKED", failure_code="data.truth_review_required")
        assert main(line, serve=lambda _: 99) == 2
        stopped = json.loads(capsys.readouterr().out)
        read_again = {"read_request"}  # which a read that ended keeps, and a stopped one lacks
        # A refusal prints the ways back its head holds, which the other read names.
        read_again |= {f"next_requests.{way}" for way in stopped["next_commands"]}
        read_again |= {*stopped["data"]}  # what one leaves out for its room the other may print
        assert {*shown["omitted_sections"]} - read_again <= {*stopped["omitted_sections"]}
        # regression (12-23): both hosts gave the person the JSON that holds the date's report,
        # never its page. Every form the hosts sent ends in the page, saved once.
        page, output = "<!doctype html><p>2026-10-09 持仓</p>", tmp_path / "output"
        delivered = {"status": "RESEARCH_DELIVERY_EXPORTED", "html": page}
        fake_host.answer = {**delivered, "summary": {"entry_session": "2026-10-09"}}
        chosen = answer["review_selector"]
        export = ["--workspace", str(tmp_path), "book", "export", "--review", "c" * 64]
        export += ["--update", chosen["update_task_id"], "--basis", chosen["position_basis"]]
        export += ["--update-publication", chosen["update_publication_hash"]]

        def exported(*options):
            assert main([*export, *options], serve=lambda _: 99) == 0
            said = json.loads(capsys.readouterr().out)
            return said.get("report_page", {}).get("file"), said

        first = output / "report-2026-10-09.html"
        for options in ((), ("--output", str(output / "delivery.json"))):
            file, said = exported(*options)
            assert file == str(first) and first.read_text("utf-8") == page
            assert list(said).index("report_page") < list(said).index("operation")
        fake_host.answer["html"] = f"{page}<p>corrected</p>"  # another page keeps the first
        assert exported()[0] == str(output / "report-2026-10-09-2.html")
        assert first.read_text("utf-8") == page
        kept = output / "mine.html"
        assert exported("--format", "html", "--output", str(kept))[0] == str(kept)
        assert len(list(output.glob("*.html"))) == 3 and "corrected" in kept.read_text("utf-8")
        (output / "report-2026-10-12.html").mkdir()  # no page can stand there: the export does
        fake_host.answer["summary"] = {"entry_session": "2026-10-12"}
        assert exported()[0] is None


@pytest.mark.real_evidence
def test_a_held_friday_runs_offline_on_saturday_and_a_missing_monday_names_its_need(
    tmp_path, fresh_strategy_book, monkeypatch, capsys, record_property
):
    """A held Friday runs offline on Saturday and a missing Monday names its need. Long (about
    9-17 min): a real installation's Friday preparation rounds, activation and a weekend."""
    monkeypatch.setenv("ALPHALATTICE_NETWORK_DISABLED", "1")
    # Native HTTP clients do not necessarily use Python's socket.connect.
    # No default-provider import is possible in this entirely offline fixture.
    monkeypatch.setitem(sys.modules, "yfinance", None)
    connect = socket.socket.connect

    def loopback_only(self, address):
        host = address[0] if isinstance(address, tuple) else address
        assert host in {"127.0.0.1", "localhost", "::1"}, "fixture attempted external access"
        return connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", loopback_only)
    backup_root = tmp_path / "backups"
    monkeypatch.setenv("ALPHALATTICE_BACKUP_ROOT", str(backup_root))

    def no_fit(*_args, **_kwargs):
        raise AssertionError("the September continuation must reuse the admitted fits")

    monkeypatch.setattr(AlphaModelRuntimeService, "fit", no_fit)
    workspace = fresh_strategy_book
    live = None
    try:
        (workspace / "runtime/local-research-connection.json").unlink(missing_ok=True)
        package = "RETURN_G6_MU_ONLY"
        # Finish all due retained candidate retries through their real owner too.
        # A prior failed listing's next retry is distinct from Friday's coverage.
        now = datetime(2026, 9, 11, 23, 5, tzinfo=UTC)
        live = LocalPortfolioWebSession.from_workspace(workspace, clock=lambda: now)
        market = MarketDataRepository(workspace)
        readiness = market.readiness.load("us-current-index-research")
        bootstrap = bootstrap_from_candidate_manifest_document(
            readiness.active_candidate_manifest_document
        )
        symbols = tuple(row.symbol for row in bootstrap.source_manifest.candidates)
        provider = recording_provider(now=now, symbols=symbols)
        universe = market.source_admission_manifest(market_profile_id="us-current-index-research")
        append_friday(provider, market, universe, date(2026, 9, 11))
        live.data_provider = provider
        live.data_source_loader = lambda **_kwargs: bootstrap
        live.start()
        prepare_friday_parent(
            provider, market, universe, date(2026, 9, 11), now, live.session.mutation_gate
        )

        def cli(*arguments):
            code = main(
                ["--workspace", str(workspace), "--view", "full", *arguments],
                serve=lambda _: 99,
            )
            answer = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
            return code, answer

        # A qualified child can be current while its retry parent still lacks Friday.
        # Finish that separately named preparation before claiming no upkeep is due.
        for _preparation_round in range(3):
            prepare_friday_sector(provider, market, universe, now, live.session.mutation_gate)
            code, prepared = cli("data-update", "plan")
            assert code == 0, prepared
            if prepared["data"]["status"] == "CONFIRMATION_REQUIRED":
                confirmed = _json(
                    live,
                    "/api/data-update/confirm",
                    method="POST",
                    payload={"update_plan_hash": prepared["data"]["plan_hash"]},
                )
                assert confirmed["task_id"], confirmed
            code, sent = cli("data-update", "run", "--plan", prepared["data"]["plan_hash"])
            assert code in {0, 3}, sent
            live.dispatcher.drain_for_tests()
            code, ready = cli("data-update", "show", "--task", sent["data"]["task_id"])
            assert code == 0, (
                ready["data"].get("task_lifecycle"),
                live.session.task_control_registry.task(UUID(sent["data"]["task_id"])).failure_code,
            )
            inputs = ready["data"]["inputs"]
            assert {
                inputs[name] for name in ("data_through", "adjusted_through", "panel_through")
            } == {"2026-09-11"}, ready
            parent = market.source_admission_manifest(market_profile_id="us-current-index-research")
            due = live.operations.data_update._readiness(market).plan_feature_candidate_recheck(
                observed_at=now
            )
            if (
                due is None
                and market.manifest_raw_through(parent) == date(2026, 9, 11)
                and market.manifest_provider_adjusted_through(parent) == date(2026, 9, 11)
            ):
                break
        else:
            pytest.fail("Friday fixture's complete candidate parent did not finish preparation")
        record_property("friday_preparation_rounds", _preparation_round + 1)
        books = [
            task
            for task in live.session.task_control_registry.tasks()
            if task.task_kind == PORTFOLIO_PUBLIC_TASK_KIND
            and task.lifecycle.value == "SUCCEEDED"
            and portfolio_research_task_input(task).selected_strategy_package_id == package
        ]
        book = str(max(books, key=lambda task: task.admitted_at).task_id)
        code, controls = cli("strategy-book", "controls", "--package", package)
        if controls["data"]["activation"]["status"] == "ACTIVE":
            assert (
                _json(
                    live,
                    "/api/strategy/deactivate",
                    method="POST",
                    payload={"strategy_package_id": package},
                )["status"]
                == "DEACTIVATED"
            )
        # A person's activation is fixture setup, through its human route;
        # the agent CLI must never claim that consent on the person's behalf.
        end_preparation_goal(live)
        activated = _activation_result(live, book)
        assert activated["status"] == "ACTIVATED", activated
        # Activation admits Friday's update in the same act; Friday's data is final, so it runs.
        first = activated["update"]
        assert first["plan"]["target_session"] == "2026-09-11", first
        live.dispatcher.drain_for_tests()
        code, result = cli("research-update", "show", "--task", first["run"]["task_id"])
        assert code == 0, result
        assert result["data"]["status"] == "PROPOSAL_PUBLISHED", result
        # Qualification binds the reference to its child. Finish the complete
        # parent's own Friday Sector receipt too: a Saturday candidate recheck
        # must not mistake that child's receipt for the parent's publication.
        prepare_friday_sector(provider, market, universe, now, live.session.mutation_gate)
        # Saturday sees final Friday data; source access is closed throughout: the provider is
        # asked nothing from here on.
        now = datetime(2026, 9, 12, 12, tzinfo=UTC)
        calls = list(provider.calls)
        code, held_data = cli("data-update", "plan")
        assert code == 0 and held_data["data"]["source_access"] == "LOCAL_ADMITTED_INPUTS", {
            "work": held_data["data"].get("work"),
            "inputs": {
                key: value
                for key, value in held_data["data"].get("inputs", {}).items()
                if key.endswith("_through") or key == "sources_checked_at"
            },
            "source_check_due": held_data["data"].get("source_check_due"),
            "candidate_retry": held_data["data"].get("candidate_data_recheck") is not None,
            "change": held_data["data"].get("change") is not None,
        }
        code, held_sent = cli("data-update", "run", "--plan", held_data["data"]["plan_hash"])
        assert code in {0, 3}, held_sent
        read = held_sent["next_requests"]["read"]
        assert read == {"operation": "DATA_UPDATE_READBACK", "task_id": held_sent["task_id"]}
        live.dispatcher.drain_for_tests()
        code, held_result = cli("data-update", "show", "--task", read["task_id"])
        held_record = live.session.task_control_registry.task(UUID(read["task_id"]))
        formation = live.operations.data_update.changes.formation_scope(
            live.operations.data_update.last_plan.before,
            live.operations.data_update.last_plan.change,
        )
        assert code == 0 and held_result["data"]["task_lifecycle"] == "SUCCEEDED", {
            "failure": held_record.failure_code,
            "formation_listings": 0 if formation is None else len(formation.listings),
            "valuation_grants": len(live.operations.data_update.last_plan.valuation_grants),
            "feature_recheck": live.operations.data_update.last_plan.request.candidate_recheck
            is not None,
        }
        # Friday's proposal is published; until Monday settles, it answers Saturday's plan.
        code, planned = cli("research-update", "plan", "--package", package)
        assert code == 0 and planned["data"]["cached"] is True, {
            key: planned["data"].get(key)
            for key in ("status", "cached", "target_session", "decision_sessions", "source_access")
        }
        assert planned["data"]["target_session"] == "2026-09-11"
        code, friday = cli(
            "research-update", "plan", "--package", package, "--through", "2026-09-11"
        )
        assert code == 0 and friday["data"]["cached"] is True
        assert friday["data"]["target_session"] == "2026-09-11"
        proposal = result["data"]["publication"]["pending_proposal"]
        assert proposal["schedule"]["formation_session"] == "2026-09-11"
        assert proposal["schedule"]["entry_session"] == "2026-09-14"
        assert any(weight > 0 for weight in proposal["estimated_weights"])
        assert provider.calls == calls
        record_property("weekend_clock", now.isoformat())
        record_property("formation_session", proposal["schedule"]["formation_session"])
        record_property("entry_session", proposal["schedule"]["entry_session"])
        record_property("weekend_provider_calls", len(provider.calls) - len(calls))
        # Monday after provider finality is genuinely absent, not an equal bound: only the
        # declared network provider could fetch it.
        live.operations.data_update.provider = market_provider(workspace, "yfinance")
        now = datetime(2026, 9, 14, 23, tzinfo=UTC)
        code, older = cli("research-update", "show", "--task", first["run"]["task_id"])
        assert (code, older["data"]["latest_session"]) == (0, "2026-09-14"), older
        assert older["next_requests"]["plan"] == {
            "operation": "RESEARCH_UPDATE_PLAN",
            "strategy_package_id": package,
            "observed_through": "2026-09-14",
        }
        code, missing = cli("research-update", "plan", "--package", package)
        assert code == 0, missing
        assert missing["data"]["target_session"] == "2026-09-14"
        assert missing["data"]["source_access"] == "EXPLICIT_NETWORK_REQUIRED"
        code, sent = cli("research-update", "run", "--plan", missing["data"]["update_plan_hash"])
        assert code in {0, 3}, sent
        live.dispatcher.drain_for_tests()
        code, refusal = cli("research-update", "show", "--task", sent["data"]["task_id"])
        assert code == 2, refusal
        assert refusal["failure_code"].startswith(
            "research_update.input_source_access_not_admitted:"
        )
        assert "2026-09-14,DATA" in refusal["failure_code"]
        assert "missing market data through session 2026-09-14" in refusal["detail"]
        assert "2026-09-14" in refusal["detail"]
        access = refusal["data"]["network_access"]
        assert access["decided_by"] == "OPERATOR_OFFLINE_SWITCH"
        assert not access["network_allowed"] and not access["next_requests"]
        assert refusal["data"]["next_action"] == "STOP_AND_TELL_PERSON_NETWORK_IS_HELD_OFFLINE"
        assert "ALPHALATTICE_NETWORK_DISABLED=1" in refusal["detail"]
        assert "restart" not in refusal["detail"]
        assert "network set" not in refusal["detail"]
        assert refusal["next_requests"]["network"] == {"operation": "NETWORK_ACCESS"}
        record_property("missing_target", missing["data"]["target_session"])
        record_property("missing_refusal", refusal["failure_code"])
    finally:
        if live is not None:
            live.stop()
        del live
        gc.collect()
        assert not (left := remove_tree(workspace, tmp_path)), left
        if backup_root.exists():
            assert not (left := remove_tree(backup_root, tmp_path)), left
