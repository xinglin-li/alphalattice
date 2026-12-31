"""A fifty-name book reviewed once: every listing accounted for, in bounded units.

The controlled fifty-issuer fixture (`portfolio_coverage_support`) proves the
route's scheduling, isolation, accounting and reuse at fifty-name scale through
the real local service -- socket, session token, the one dispatcher, Task
Control -- with recorded documents, a citing automation actor for the analyst
answer and submitted CRO assessments. It proves nothing about financial recall
or real-world latency; those are the retained-filing drivers' to prove.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import urllib.parse
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from alphalattice.control.observation_runtime.telemetry.progress import WorkProgressProjection
from alphalattice.control.product_host.composition import evidence_review_resume as resume_module
from alphalattice.control.product_host.composition.evidence_review_application import (
    AlternativeEvidenceRefreshCommand,
    EvidenceReviewApplication,
)
from alphalattice.control.product_host.composition.evidence_source_ways import PACKAGE_RULE
from alphalattice.control.task_control.contracts import TaskLifecycle, WorkItemLifecycle
from alphalattice.control.task_control.registry import DuckDbTaskControlRegistry
from alphalattice.evidence.alternative_evidence.analysis.contracts import EvidenceTopic
from alphalattice.evidence.alternative_evidence.contracts import (
    AlternativeEvidenceIssuerNumbers,
    AlternativeEvidenceRequest,
    seal_contract,
)
from alphalattice.evidence.alternative_evidence.publication.contracts import (
    AlternativeEvidenceAnalysisPublication,
)
from alphalattice.evidence.alternative_evidence.runtime.coverage import (
    COVERAGE_RUN_PURPOSE,
    UNIT_LIMIT,
    AlternativeEvidenceCoverageRun,
    AlternativeEvidenceUnitFailure,
    coverage_intent_hash,
)
from alphalattice.evidence.alternative_evidence.runtime.task_adapter import (
    UNIT_FAILURE_CATEGORY,
    AlternativeEvidenceDocumentTaskAdapter,
)
from alphalattice.evidence.alternative_evidence.sources.admission import admit_official_source
from alphalattice.evidence.alternative_evidence.sources.contracts import (
    SecFilingInventoryRead,
    inventory_read_key,
)
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application.cli import main as cli_main
from alphalattice.interface.local_application.cli_contract import refusal_words
from alphalattice.investment.portfolio_strategy_lab.reporting.static import format_book_weight
from alphalattice.kernel.identity import blake3_filename, blake3_hex
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector
from alphalattice.oversight.chief_risk_officer.decision.portfolio_review import (
    PortfolioReviewDossier,
)
from devtools.architecture.answer_continuations import saved_request_line
from tests.alternative_evidence_desk.planted_corpus import _NOW, PLANTED_CLAIMS
from tests.alternative_evidence_desk.portfolio_coverage_support import (
    COVERAGE_BOOK_SIZE,
    COVERAGE_ENTITIES,
    COVERAGE_TOPICS,
    UNIT_COUNT,
    answer_unit,
    build_coverage_workspace,
    coverage_authority,
    coverage_documents,
    coverage_registry,
    http_body,
    run_one,
    start_coverage_service,
)
from tests.alternative_evidence_desk.review_dossiers import (
    _issue,
    _submission,
    answer_from_issues,
)
from tests.alternative_evidence_desk.review_http_support import (
    _service,
    brought,
    build_workspace,
)
from tests.alternative_evidence_desk.sec_fixture_transport import unit_bounded_sec_read
from tests.pytest_environment import upgraded

_http = http_body
SMALL = 18  # the smallest tranche book (top_k 17 or more): units of 8, 8 and 2
SMALL_BOOK = {"top_k": SMALL, "universe": 43}
SMALL_ISSUERS, SMALL_UNITS = COVERAGE_ENTITIES[:SMALL], -(-SMALL // UNIT_LIMIT)


@pytest.fixture(scope="module")
def built_book(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Any:
    """One real Portfolio path over the wide universe, or a test's smaller book; built once on a
    data root of its own, its Portfolio results carried in its folder so each test's copy admits
    them on its own root."""
    with history.own_root(tmp_path_factory.mktemp("b-root")):
        workspace, report = build_coverage_workspace(
            tmp_path_factory.mktemp("b"), **getattr(request, "param", {})
        )
        history.carry_results(workspace, workspace)
    return workspace, report


@pytest.fixture
def book(built_book: Any, tmp_path: Path) -> Any:
    """Each test's own copy of the built workspace: its runtime, registry and
    artifacts start empty and end where the test left them."""

    workspace, report = built_book
    copy = tmp_path / "workspace"
    shutil.copytree(workspace, copy)
    upgraded(copy)
    return copy, report


def _embedding_passes(service: Any) -> int:
    """How many generations this runtime's retrieval built, each once: the store embeds a
    chunk when its revision is published, so a build encodes what the cache lacks or nothing,
    and every build counts here whichever it was."""
    retrieval = service.review.evidence_task_adapter.runtime.retrieval
    return int(
        retrieval.passage_embedding_pass_count
        + retrieval.incremental_build_count
        + retrieval.generation_reuse_count
    )


@pytest.fixture
def single_service(tmp_path: Path) -> Iterator[Any]:
    workspace, report = build_workspace(tmp_path)
    yield from _service(tmp_path, workspace, report, with_runtime=True, with_actor=True)


@pytest.mark.parametrize(
    "top_k,universe,rotation,held_count,unit_count,unreviewed_count",
    [(75, 300, 75, 150, 19, 142), (50, 120, 0, 50, 7, 42)],
    ids=["REV-19-units", "short-inline"],
)
def test_the_cro_cli_bundle_names_every_unreviewed_holding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    top_k: int,
    universe: int,
    rotation: int,
    held_count: int,
    unit_count: int,
    unreviewed_count: int,
) -> None:
    """The CRO CLI bundle names every unreviewed holding."""
    entities = tuple(f"QAY{number:03d}" for number in range(1, held_count + 1))
    topics = tuple(EvidenceTopic)
    for index, entity in enumerate(entities):
        monkeypatch.setitem(COVERAGE_TOPICS, entity, topics[index % len(topics)])
    book_parameters = {
        "top_k": top_k,
        "universe": universe,
        "tranches": 3,
        "exit_rank": top_k * 2,
        "score_rotation": rotation,
    }
    workspace, report = build_coverage_workspace(tmp_path / "fixture", **book_parameters)
    planner = start_coverage_service(
        workspace,
        coverage_authority(workspace, report, entities=entities, documents=()),
        tmp_path / "planner",
        **book_parameters,
    )
    try:
        scope = planner.review.resolve_book(planner.review.default_selector()).scope
        healthy = tuple(
            issuer.entity_id
            for issuer in sorted(scope.selected_issuers, key=lambda value: value.weight_rank)[:8]
        )
    finally:
        planner.session.stop()
    service = start_coverage_service(
        workspace,
        coverage_authority(
            workspace,
            report,
            entities=entities,
            documents=coverage_documents(healthy),
            minimum_entity_coverage=1.0,
        ),
        tmp_path / "service",
        **book_parameters,
    )
    try:
        preview = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
        assert preview["status"] == "EVIDENCE_PREPARATION_READY", preview
        assert len(preview["coverage"]["units"]) == unit_count
        run_one(service, preview["next_requests"]["prepare"])
        service.drain()
        section = run_one(service, {"operation": "EVIDENCE_CRO"})
        packets = [
            value for key, value in section["next_requests"].items() if key.startswith("packet_")
        ]
        assert len(packets) == 1
        answer_unit(service, packets[0])
        service.drain()
        section = run_one(service, {"operation": "EVIDENCE_CRO"})
        dossier = run_one(service, section["next_requests"]["dossier"])["dossier"]
        assert dossier["held_count"] == held_count
        reasons = dossier["coverage"]["unavailable_reasons"]
        assert len(reasons) == unit_count - 1
        unreviewed = {
            entity
            for reason in reasons
            for entity in reason.partition("(")[2].partition(")")[0].split(", ")
        }
        assert len(unreviewed) == unreviewed_count
        assert unreviewed == set(entities) - set(healthy)
        directory = tmp_path / "cro-bundle"
        request_file = tmp_path / "request.json"
        request_file.write_text(
            json.dumps(
                {
                    "operation": "AGENT_BUNDLE_PREPARE",
                    "agent_role": "CRO",
                    "bundle_directory": str(directory),
                }
            ),
            encoding="utf-8",
            newline="\n",
        )
        capsys.readouterr()
        assert (
            cli_main(
                [
                    "--workspace",
                    str(workspace),
                    "--view",
                    "full",
                    *saved_request_line(request_file),
                ],
                serve=lambda _arguments: 99,
            )
            == 0
        )
        bundle = json.loads(capsys.readouterr().out)["data"]
        assert bundle["status"] == "AGENT_BUNDLE_READY", bundle
        assert [entry["name"] for entry in bundle["files"]] == ["README.md"]
        assert {path.name for path in directory.iterdir()} == {"README.md", "workspace.json"}
        marker = json.loads((directory / "workspace.json").read_text("utf-8"))
        assert marker["workspace"] == str(workspace.resolve())
        assert marker["files"].keys() == {"README.md"}
        readme = (directory / "README.md").read_text(encoding="utf-8")
        all_text = " ".join(readme.split())
        assert {entity for entity in unreviewed if entity in all_text} == unreviewed
        for reason in reasons:
            assert " ".join(reason.split()) in all_text
        overview, heading, complete = readme.partition("\n## Unavailable units and issuers (")
        if unit_count > 13:
            assert heading
            assert "6 more unavailable reason(s)" in overview
            assert "complete list, with each unit's issuers and reason" in overview
            assert "the coverage sections below" in overview
            complete = " ".join(complete.split())
            assert all(" ".join(reason.split()) in complete for reason in reasons)
        else:
            assert not heading
            assert "more unavailable" not in readme
            assert "\n".join(f"- {reason}" for reason in reasons) in readme
    finally:
        service.session.stop()


@pytest.mark.parametrize("built_book", [SMALL_BOOK], ids=["18"], indirect=True)
def test_a_fifty_name_book_is_prepared_analysed_and_reviewed_as_one_request(
    book: Any, tmp_path: Path
) -> None:
    """requirement: one review request over a book accounts for every
    listing; the eight-issuer axis cuts execution units, never the scope; the
    packets, analyses and the CRO dossier are one book's, exactly."""

    workspace, report = book
    authority = coverage_authority(workspace, report)
    service = start_coverage_service(workspace, authority, tmp_path)
    try:
        selected = {"result_hash": service.result_hash()}
        section = service.evidence_cro()
        assert section["state"] == "AWAITING_ALTERNATIVE_EVIDENCE"
        progress = section["coverage_progress"]
        assert progress["book_listings"] == SMALL
        assert progress["mapped_issuers"] == SMALL
        assert progress["unmapped_listings"] == 0
        assert progress["units_total"] == SMALL_UNITS
        assert progress["units_prepared"] == 0 and progress["complete"] is False
        assert [unit["state"] for unit in progress["units"]] == ["NOT_STARTED"] * SMALL_UNITS
        assert sum(unit["listing_count"] for unit in progress["units"]) == SMALL
        assert {len(unit["entity_ids"]) for unit in progress["units"]} == {UNIT_LIMIT, 2}

        # The preview describes the whole run, its units and one binding, over HTTP and the CLI.
        preview = run_one(service, section["next_requests"]["preview"])
        assert service.get("/api/evidence/preview?" + urllib.parse.urlencode(selected)) == preview
        assert preview["status"] == "EVIDENCE_PREPARATION_READY", preview
        assert preview["coverage"]["unit_count"] == SMALL_UNITS
        assert preview["coverage"]["units_prepared"] == 0
        assert preview["recorded_candidate_count"] == 2 * SMALL
        # The preview hands out what was approved; the run is the Host's packing.
        run_hash = preview["preparation_binding"]["run_hash"]
        assert (
            preview["next_requests"]["prepare"]["preparation_binding_hash"]
            == (preview["preparation_binding_hash"])
        )
        # The source inventory: two documents per issuer, none deferred -- an
        # issuer's capacity is its own policy budget, never the set divided by
        # the unit's issuers -- no issuer without; the units were packed from
        # each issuer's own count (two), so eight issuers of two fit one unit.
        inventory = preview["source_inventory"]
        assert inventory["issuers_with_source"] == SMALL
        assert inventory["issuers_without_source"] == []
        assert {row["documents"] for row in inventory["issuers"]} == {2}
        assert {unit["capacity_per_issuer"] for unit in inventory["units"]} == {12}
        assert all(unit["deferrals"] == [] for unit in inventory["units"])
        packing = preview["coverage"]["packing"]
        assert packing["rules_id"] == "alternative-evidence.coverage-unit-packing.v2"
        assert set(packing["source_counts"].values()) == {2}
        assert all("recorded library: 2" in v for v in packing["source_count_basis"].values())
        assert preview["preparation_binding"]["packing_rules_id"] == packing["rules_id"]
        assert {
            entity for unit in preview["coverage"]["units"] for entity in unit["ordered_entity_ids"]
        } == set(SMALL_ISSUERS)
        ids = [unit["unit_id"] for unit in preview["coverage"]["units"]]
        assert sorted(ids) == [f"u{index:02d}" for index in range(1, SMALL_UNITS + 1)]

        prepared = service.post("/api/evidence/prepare", _http(preview["next_requests"]["prepare"]))
        assert prepared["disposition"] == "ADMITTED", prepared
        task_id = UUID(prepared["task_id"])
        assert set(prepared["next_requests"]) == {"task"}
        assert service.evidence_cro()["state"] == "EVIDENCE_REFRESH_IN_PROGRESS"
        service.drain()
        assert set(brought(service, prepared)) == {*(f"packet_{unit}" for unit in ids), "book"}
        task = service.registry.task(task_id)
        assert task.lifecycle is TaskLifecycle.SUCCEEDED
        assert task.input.payload["purpose"] == COVERAGE_RUN_PURPOSE
        assert task.input.payload["run_hash"] == run_hash
        adapter = service.review.evidence_task_adapter
        # The run's counts reached the workspace's progress projection (S3); every
        # unit's counted stages ended whole.
        latest = WorkProgressProjection.model_validate_json(
            (workspace / "artifacts" / "run-monitor" / "work-progress.json").read_bytes()
        )
        assert latest.operation_id == str(task_id) and latest.status == "SUCCEEDED"
        reported = adapter.progress.units(task_id)
        assert set(reported) == set(ids)
        assert all(not work.running and work.completed == work.total for work in reported.values())
        states = adapter.unit_states(task)
        assert {value["state"] for value in states.values()} == {"PREPARED"}, states
        assert _embedding_passes(service) == SMALL_UNITS, "one corpus pass per unit"
        # Units run heaviest holding first (the plan's order, which the runner
        # follows strictly); a unit's name is its membership, not its turn.
        first_stage = task.plan.work_items[0].stage_id
        scope = service.review.resolve_book(service.review.default_selector()).scope
        first_unit = adapter.run_of(task).unit(first_stage[:3])
        heaviest = min(scope.selected_issuers, key=lambda issuer: issuer.weight_rank)
        assert heaviest.entity_id in first_unit.ordered_entity_ids

        # Prepared: the section names every unit's packet and hands out the
        # bound read of each; asking to prepare again is the completed run.
        section = service.evidence_cro()
        assert section["state"] == "ANALYST_PACKET_PREPARED"
        progress = section["coverage_progress"]
        assert progress["run_hash"] == run_hash
        assert progress["units_prepared"] == SMALL_UNITS and progress["complete"] is True
        assert progress["issuers_prepared"] == SMALL
        resolved = service.review.resolve_book(service.review.default_selector())
        assert progress["prepared_weight"] == format_book_weight(
            math.fsum(value.ending_weight for value in resolved.projection.positions)
        )
        assert progress["analyzed_weight"] == format_book_weight(0.0)
        assert progress["units_analyzed"] == 0
        packets = {k: v for k, v in section["next_requests"].items() if k.startswith("packet_")}
        assert len(packets) == SMALL_UNITS
        again = run_one(service, preview["next_requests"]["prepare"])
        assert again["disposition"] == "REUSED_EXACT" and again["task_id"] == str(task_id)
        assert _embedding_passes(service) == SMALL_UNITS
        preview_again = run_one(service, section["next_requests"]["preview"])
        assert preview_again["prepared_task_id"] == str(task_id)
        assert preview_again["coverage"]["units_prepared"] == SMALL_UNITS
        # The run is the packing at its cutoff: when the counts the packing
        # is derived from move afterwards -- a run's own acquisition seals
        # plans at its cutoff, a later delta seals more -- its packets, its
        # captured intent and its progress still resolve to the run's own
        # units (the book journey had refused a nine-unit run's packets as
        # another book's once its own plans packed the cutoff into eight).
        review = service.review
        counting = review._source_counts
        review._source_counts = lambda scope, *, evidence_as_of: (
            dict.fromkeys(scope.ordered_entity_ids, 12),
            dict.fromkeys(scope.ordered_entity_ids, "drifted: 12"),
        )
        review._unit_obligation_cache.clear()
        try:
            drifted_units = review._units(
                resolved.scope, evidence_as_of=adapter.run_of(task).evidence_as_of
            )
            assert len(drifted_units) == SMALL_UNITS, "the sealed run, not the drifted counts"
            first_packet = next(iter(sorted(packets)))
            drifted_read = service.get(
                "/api/evidence/packet?"
                + urllib.parse.urlencode(
                    {
                        **selected,
                        "task_id": str(task_id),
                        "evidence_unit_id": packets[first_packet]["evidence_unit_id"],
                    }
                )
            )
            assert drifted_read["coverage_unit"]["unit_count"] == SMALL_UNITS
            still = run_one(service, preview["next_requests"]["prepare"])
            assert still["disposition"] == "REUSED_EXACT" and still["task_id"] == str(task_id)
            assert service.evidence_cro()["coverage_progress"]["units_total"] == SMALL_UNITS
        finally:
            review._source_counts = counting
            review._unit_obligation_cache.clear()

        # Each unit is answered on its own packet; the analyses are published
        # one per unit and the section counts them apart from preparation.
        for answered, key in enumerate(sorted(packets), start=1):
            unit_id = packets[key]["evidence_unit_id"]
            exported = service.get(
                "/api/evidence/packet?"
                + urllib.parse.urlencode(
                    {**selected, "task_id": str(task_id), "evidence_unit_id": unit_id}
                )
            )
            assert exported == run_one(service, packets[key])
            assert exported["coverage_unit"]["unit_id"] == unit_id
            assert exported["coverage_unit"]["unit_count"] == SMALL_UNITS
            assert exported["prepared_unit_id"] == unit_id
            assert exported["submission_template"]["evidence_unit_id"] == unit_id
            submitted = answer_unit(service, packets[key])
            assert submitted["disposition"] == "ADMITTED"
            service.drain()
            if answered == 1:
                partial = service.evidence_cro()
                progress = partial["coverage_progress"]
                assert progress["units_analyzed"] == 1
                assert progress["units_prepared"] == SMALL_UNITS
                waiting = [
                    row["unit_id"] for row in progress["units"] if row["state"] == "PREPARED"
                ]
                assert len(waiting) == SMALL_UNITS - 1
                offers = partial["next_requests"]
                assert "dossier" not in offers
                assert [packet["evidence_unit_id"] for packet in packets.values()] == ids
                assert [key for key in offers if key.startswith("packet_")] == [
                    f"packet_{unit}" for unit in waiting
                ]
                unfinished = service.get("/api/cro/dossier?" + urllib.parse.urlencode(selected))
                assert "cro_bundle" not in unfinished.get("next_requests", {})
                assert unfinished["submission_template"] == {}
                assert any(
                    "still await an accepted Analyst answer" in word
                    and all(unit in word for unit in waiting)
                    for word in unfinished["coverage_words"]
                )
                partial_dossier = unfinished["dossier"]
                finding = partial_dossier["findings"][0]
                package = run_one(
                    service,
                    {
                        "operation": "CRO_REVIEW_FINDING",
                        "finding_handle": finding["finding_handle"],
                        "review_dossier_hash": partial_dossier["dossier_hash"],
                        **selected,
                    },
                )
                assert package.get("status") == "FINDING_EVIDENCE_PACKAGE", package
                assert package["finding"] == finding
                assert (
                    package["producing_publication"]["analysis_publication_hash"]
                    == (partial_dossier["evidence_children"][0]["analysis_publication_hash"])
                )
                refused = run_one(
                    service,
                    {
                        "operation": "AGENT_BUNDLE_PREPARE",
                        "agent_role": "CRO",
                        "bundle_directory": str(tmp_path / "unfinished-cro"),
                        **selected,
                    },
                )
                assert refused["disposition"] == "REFUSED_AWAITING_ALTERNATIVE_EVIDENCE"
        analyses = service.review.artifacts.values(
            "analysis-publications", AlternativeEvidenceAnalysisPublication
        )
        assert len(analyses) == SMALL_UNITS
        assert _embedding_passes(service) == SMALL_UNITS, "answers embed nothing"
        section = service.evidence_cro()
        assert section["state"] == "ALTERNATIVE_EVIDENCE_READY_FOR_REVIEW", section["state"]
        progress = section["coverage_progress"]
        assert progress["units_analyzed"] == SMALL_UNITS
        assert progress["issuers_analyzed"] == SMALL
        assert progress["units_reviewed"] == 0
        assert {unit["state"] for unit in progress["units"]} == {"ANALYZED"}
        assert all(unit["analysis_publication_hash"] for unit in progress["units"])

        # One book's dossier: a child per unit, each finding and span qualified, all listings.
        dossier_body = run_one(service, section["next_requests"]["dossier"])
        assert dossier_body["status"] == "CRO_DOSSIER_READY", dossier_body
        assert (
            service.get("/api/cro/dossier?" + urllib.parse.urlencode(selected))["dossier"]
            == dossier_body["dossier"]
        )
        dossier = PortfolioReviewDossier.model_validate(dossier_body["dossier"])
        assert len(dossier.evidence_children) == SMALL_UNITS
        assert len(dossier.issuers) == SMALL
        assert dossier.coverage.selected_issuer_coverage == 1.0
        assert dossier.coverage.reviewed_ending_weight_coverage == 1.0
        assert dossier.coverage.mapping_coverage == 1.0
        assert dossier.mapping_failure_count == 0
        assert dossier.coverage.unavailable_reasons == ()
        assert {
            entity for finding in dossier.findings for entity in finding.affected_entities
        } == set(SMALL_ISSUERS)
        qualifiers = {
            blake3_hex(child.analysis_publication_hash)[:8].upper()
            for child in dossier.evidence_children
        }
        assert all(
            finding.finding_handle.split("-")[1].removeprefix("P") in qualifiers
            for finding in dossier.findings
        )
        assert all(
            citation.span_handle.split(":")[0][1:] in qualifiers for citation in dossier.citations
        )
        assert len({citation.span_handle for citation in dossier.citations}) == len(
            dossier.citations
        )
        assert dossier.analysis_publication_hash not in {
            child.analysis_publication_hash for child in dossier.evidence_children
        }

        # The CRO answer cites a qualified handle and is published against
        # exactly these analyses; the export replays each of them.
        finding = next(f for f in dossier.findings if SMALL_ISSUERS[0] in f.affected_entities)
        assessment = answer_from_issues(
            dossier, _submission(_issue(finding.finding_handle, SMALL_ISSUERS[0]))
        ).model_dump(mode="json")
        reviewed = service.post(
            "/api/cro/assessment",
            _http({**dossier_body["submission_template"], "review_answer": assessment}),
        )
        assert reviewed["disposition"] == "ADMITTED", reviewed
        service.drain()
        section = service.evidence_cro()
        assert section["state"] == "REVIEW_PUBLISHED", section
        assert section["coverage_progress"]["units_reviewed"] == SMALL_UNITS
        assert {unit["state"] for unit in section["coverage_progress"]["units"]} == {"REVIEWED"}
        publication_hash = section["review_publication_hash"]
        export = service.get(
            "/api/evidence-cro/export?"
            + urllib.parse.urlencode({**selected, "review_publication_hash": publication_hash})
        )
        assert export["review_status"] == "EXACT_HISTORICAL_READBACK"
        assert export["evidence"]["aggregate_publication_hash"] == dossier.analysis_publication_hash
        assert [child["unit_id"] for child in export["evidence"]["children"]] == [
            child.unit_id for child in dossier.evidence_children
        ]
        exported_handles = {span["span_handle"] for span in export["evidence"]["verified_spans"]}
        assert {citation.span_handle for citation in dossier.citations} <= exported_handles
        assert finding.finding_handle in export["html"]
        # The historical review reopens exactly, with no current eligibility.
        historical = service.evidence_cro(review_publication_hash=publication_hash)
        assert historical["state"] == "REVIEW_PUBLISHED"
        assert historical["available_actions"] == []
    finally:
        service.session.stop()


@pytest.mark.parametrize("built_book", [SMALL_BOOK], ids=["18"], indirect=True)
def test_one_unit_failure_is_recorded_and_the_rest_of_the_book_goes_on(
    book: Any,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One unit failure is recorded and the rest of the book goes on."""

    workspace, report = book
    missing = SMALL_ISSUERS[16]
    documents = coverage_documents(tuple(e for e in SMALL_ISSUERS if e != missing))
    authority = coverage_authority(
        workspace, report, documents=documents, minimum_entity_coverage=1.0
    )
    service = start_coverage_service(workspace, authority, tmp_path)
    try:
        preview = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
        assert preview["source_inventory"]["issuers_without_source"] == [missing]
        assert preview["source_inventory"]["issuers_with_source"] == SMALL - 1
        # Said before the run: the one unit short of the floor, with the code it fails and the
        # issuer without a source, and the ways on; the other units are offered.
        units = preview["coverage"]["units"]
        unit = next(value for value in units if missing in value["ordered_entity_ids"])
        issuers = len(unit["ordered_entity_ids"])
        code = (
            "alternative_evidence.minimum_entity_coverage_not_met:"
            f"{issuers - 1} of {issuers} issuers hold a source, {issuers} needed"
        )
        assert preview["coverage"]["units_short_of_sources"] == [
            {"unit_id": unit["unit_id"], "failure_code": code, "issuers_without_source": [missing]}
        ]
        assert f"1 of {SMALL_UNITS} units fall short" in preview["source_limit"]
        # Official acquisition first; a book of several units takes no package, since units under
        # different packages cannot be reviewed together.
        ways = preview["source_ways"]
        assert "package" not in ways and ways["package_rule"] == PACKAGE_RULE
        assert ways["official"]["command"].endswith("evidence-consent set --per-issuer 3")
        assert preview["acquisition_scope"]["units"] == SMALL_UNITS
        assert preview["status"] == "EVIDENCE_PREPARATION_READY" and "failure_code" not in preview
        prepared = run_one(service, preview["next_requests"]["prepare"])
        assert prepared["disposition"] == "ADMITTED"
        service.drain()
        task_id = UUID(prepared["task_id"])
        task = service.registry.task(task_id)
        assert task.lifecycle is TaskLifecycle.SUCCEEDED, task.failure_code
        adapter = service.review.evidence_task_adapter
        states = adapter.unit_states(task)
        failed = [value for value in states.values() if value["state"] == "FAILED"]
        assert len(failed) == 1 and missing in failed[0]["ordered_entity_ids"]
        assert failed[0]["failure_code"] == code
        assert failed[0]["failed_stage"] == "acquire_source_evidence"
        assert failed[0]["uncovered_entity_ids"] == (missing,)
        assert (
            sum(1 for value in states.values() if value["state"] == "PREPARED") == SMALL_UNITS - 1
        )
        assert _embedding_passes(service) == SMALL_UNITS - 1
        failures = service.review.artifacts.values(
            UNIT_FAILURE_CATEGORY, AlternativeEvidenceUnitFailure
        )
        assert len(failures) == 1 and failures[0].unit_id == failed[0]["unit_id"]
        assert failures[0].uncovered_entity_ids == (missing,)
        assert failures[0].exception_type == "UnitSourcesShort"
        assert failures[0].exception_message == code

        reads: list[UUID] = []
        read_states = type(adapter).unit_states
        with monkeypatch.context() as patch:
            patch.setattr(
                type(adapter),
                "unit_states",
                lambda self, of: reads.append(of.task_id) or read_states(self, of),
            )
            completed = run_one(service, {"operation": "STATUS", "task_id": task_id})
        assert reads == [task_id]  # its failures and its packets are told from one reading
        assert completed["lifecycle"] == "SUCCEEDED"
        assert completed["verified_stage_count"] == completed["total_stage_count"]
        assert completed["units_failed"] == 1
        assert completed["detail"].startswith(
            f"Evidence preparation completed with 1 failed unit(s): "
            f"{failed[0]['unit_id']} ({issuers} issuers)."
        )
        assert completed["failed_units"] == [
            {
                "unit_id": failed[0]["unit_id"],
                "issuer_count": issuers,
                "failure_code": code,
                **refusal_words(code),
            }
        ]
        assert completed["next_requests"]["coverage"] == {"operation": "EVIDENCE_CRO"}
        assert completed["next_requests"]["network"] == {"operation": "NETWORK_ACCESS"}
        ready = {f"packet_{unit}" for unit, one in states.items() if one["state"] == "PREPARED"}
        assert {name for name in completed["next_requests"] if name.startswith("packet_")} == ready
        assert "preview" not in completed["next_requests"]
        assert completed["source_ways"] == ways
        listed = run_one(service, {"operation": "TASKS"})
        assert (
            next(row for row in listed["tasks"] if row["task_id"] == str(task_id))["detail"]
            == completed["detail"]
        )
        capsys.readouterr()
        assert (
            cli_main(
                [
                    "--workspace",
                    str(workspace),
                    "--view",
                    "full",
                    "--lang",
                    "zh",
                    "task",
                    "show",
                    str(task_id),
                ],
                serve=lambda _arguments: 99,
            )
            == 0
        )
        said = json.loads(capsys.readouterr().out)
        assert said["data"]["failed_units"] == completed["failed_units"]
        assert said["detail"].startswith("证据准备已完成\uff0c其中 1 个单元失败\uff1a")
        assert f"{failed[0]['unit_id']}\uff08{issuers} 家发行人\uff09" in said["detail"]

        section = run_one(service, completed["next_requests"]["coverage"])
        assert section["state"] == "ANALYST_PACKET_PREPARED"
        progress = section["coverage_progress"]
        assert progress["units_failed"] == 1 and progress["complete"] is False
        assert progress["units_prepared"] == SMALL_UNITS - 1
        assert progress["issuers_failed"] == len(failed[0]["ordered_entity_ids"])
        assert progress["issuers_prepared"] + progress["issuers_failed"] == SMALL
        row = next(unit for unit in progress["units"] if unit["state"] == "FAILED")
        assert row["failure_code"] == failed[0]["failure_code"]
        assert row["packet_task_id"] is None
        # The failed unit says why and what to do, and names the issuer without a source; the
        # book offers the ways to cover it beside the units it can review.
        assert row["issuers_without_source"] == [missing]
        assert row["detail"] == refusal_words(code)["detail"] and "`source_ways`" in row["detail"]
        assert row["next_action"] == "ASK_FOR_OFFICIAL_ACQUISITION_OR_A_COVERING_PACKAGE"
        entities = list(failed[0]["ordered_entity_ids"])
        assert "package" not in section["source_ways"] and entities
        assert all("detail" not in unit for unit in progress["units"] if unit["state"] != "FAILED")
        packets = {k: v for k, v in section["next_requests"].items() if k.startswith("packet_")}
        assert len(packets) == SMALL_UNITS - 1
        assert f"packet_{failed[0]['unit_id']}" not in packets
        # The original review is still this Task: two reruns inspect it, never prepare again.
        count = len(service.registry.tasks())
        preview_again = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
        assert preview_again["next_requests"]["resume"] == {
            "operation": "STATUS",
            "task_id": str(task_id),
        }
        resumed_packets = {
            k: v for k, v in preview_again["next_requests"].items() if k.startswith("packet_")
        }
        assert len(resumed_packets) == SMALL_UNITS - 1
        assert all(v["task_id"] == str(task_id) for v in resumed_packets.values())
        for _ in range(2):
            status = run_one(service, {"operation": "STATUS", "task_id": task_id})
            assert (
                status["units_failed"] == 1 and status["failed_units"] == completed["failed_units"]
            )
            assert len(service.registry.tasks()) == count
        # The failed unit's packet does not read: the answer is a refusal naming the code, with
        # the book's coverage read as the way on.
        refusal = run_one(
            service,
            {
                "operation": "EVIDENCE_PACKET",
                "task_id": str(task_id),
                "evidence_unit_id": failed[0]["unit_id"],
            },
        )
        assert refusal["status"] == "REFUSED", refusal
        assert refusal["failure_code"] == "alternative_evidence.unit_not_prepared:" + code, refusal
        assert refusal_words(code)["detail"] in refusal["detail"], refusal
        assert refusal["next_requests"]["coverage"]["operation"] == "EVIDENCE_CRO", refusal

        # Preparing again is not exact reuse (a unit is missing) and costs no
        # embedding: every completed unit is carried in; the failure recurs.
        again = run_one(service, preview["next_requests"]["prepare"])
        assert again["disposition"] == "ADMITTED", again
        service.drain()
        second = service.registry.task(UUID(again["task_id"]))
        assert second.lifecycle is TaskLifecycle.SUCCEEDED
        retried = run_one(service, {"operation": "STATUS", "task_id": second.task_id})
        assert retried["failed_units"] == completed["failed_units"]
        assert _embedding_passes(service) == SMALL_UNITS - 1
        first_receipts = {
            r.stage_id: r.evidence[0].content_hash for r in service.registry.stage_receipts(task_id)
        }
        second_receipts = {
            r.stage_id: r.evidence[0].content_hash
            for r in service.registry.stage_receipts(second.task_id)
        }
        prepared_stages = {
            key for key, value in first_receipts.items() if not key.startswith(failed[0]["unit_id"])
        }
        assert {key: second_receipts[key] for key in prepared_stages} == {
            key: first_receipts[key] for key in prepared_stages
        }

        # The healthy units are analysed and reviewed; the failed unit is
        # named as not reviewed and its listings stay in the denominator.
        for key in sorted(packets):
            answer_unit(service, packets[key])
            service.drain()
        section = service.evidence_cro()
        assert section["state"] == "ALTERNATIVE_EVIDENCE_READY_FOR_REVIEW"
        assert "of" in section["explanation"]
        dossier_body = run_one(service, section["next_requests"]["dossier"])
        dossier = PortfolioReviewDossier.model_validate(dossier_body["dossier"])
        assert len(dossier.evidence_children) == SMALL_UNITS - 1
        assert len(dossier.issuers) == SMALL - len(failed[0]["ordered_entity_ids"])
        assert dossier.coverage.selected_issuer_coverage < 1.0
        assert dossier.coverage.reviewed_ending_weight_coverage < 1.0
        assert dossier.coverage.mapping_coverage == 1.0
        assert any(
            failed[0]["unit_id"] in reason and "not reviewed" in reason
            for reason in dossier.coverage.unavailable_reasons
        )
        assert missing not in {issuer.entity_id for issuer in dossier.issuers}
    finally:
        service.session.stop()

    service = start_coverage_service(
        workspace,
        coverage_authority(
            workspace, report, documents=coverage_documents(), minimum_entity_coverage=1.0
        ),
        tmp_path,
        clock=lambda: _NOW + timedelta(minutes=1),
    )
    try:
        preview = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
        restored = run_one(service, preview["next_requests"]["prepare"])
        service.drain()
        adapter = service.review.evidence_task_adapter
        newest = service.registry.task(UUID(restored["task_id"]))
        assert newest.lifecycle is TaskLifecycle.SUCCEEDED
        finished = run_one(service, {"operation": "STATUS", "task_id": newest.task_id})
        assert "failed_units" not in finished and "units_failed" not in finished
        assert {value["state"] for value in adapter.unit_states(newest).values()} == {"PREPARED"}
        assert adapter.unit_states(service.registry.task(task_id)) == states
        assert failures[0] in service.review.artifacts.values(
            UNIT_FAILURE_CATEGORY, AlternativeEvidenceUnitFailure
        )
        section = run_one(service, {"operation": "EVIDENCE_CRO"})
        progress = section["coverage_progress"]
        # The units analysed before the failure are carried: only the failed one is read.
        recovered = list(failed[0]["ordered_entity_ids"])
        assert progress["units_failed"] == 0 and progress["units_prepared"] == 1, progress
        assert progress["issuers_carried"] == SMALL - len(recovered), progress
        row = next(unit for unit in progress["units"] if unit["entity_ids"] == recovered)
        assert row["state"] == "PREPARED" and row["packet_task_id"] == restored["task_id"]
        request = section["next_requests"][f"packet_{row['unit_id']}"]
        assert request["task_id"] == restored["task_id"]
        packet = run_one(service, request)
        assert packet["status"] == "EVIDENCE_ANALYST_PACKET_READY"
        assert packet["prepared_task_id"] == restored["task_id"]
        assert packet["submission_template"]["evidence_unit_id"] == row["unit_id"]
    finally:
        service.session.stop()


def test_a_book_its_sources_cannot_cover_says_so_with_its_ways_on(
    book: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A book its sources cannot cover says so with its ways on."""

    workspace, report = book
    held = COVERAGE_ENTITIES[0]
    authority = coverage_authority(
        workspace, report, documents=coverage_documents((held,)), minimum_entity_coverage=0.6
    )
    service = start_coverage_service(workspace, authority, tmp_path)
    try:
        preview = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
        code = "alternative_evidence.book_sources_short"
        assert preview["status"] == "EVIDENCE_PREREQUISITES_MISSING", preview["status"]
        assert preview["failure_code"] == code
        assert preview["detail"] == refusal_words(code)["detail"]
        assert preview["next_action"] == "ASK_FOR_OFFICIAL_ACQUISITION_OR_A_COVERING_PACKAGE"
        assert "prepare" not in preview["next_requests"]
        units = preview["coverage"]["units"]
        short = preview["coverage"]["units_short_of_sources"]
        assert [value["unit_id"] for value in short] == [value["unit_id"] for value in units]
        assert "package" not in preview["source_ways"]
        # Under a first use's delegation, the default budget is the agent's to give (F11).
        with monkeypatch.context() as delegating:
            review = service.session.operations.review
            delegating.setattr(review, "network_delegation", lambda _caller: "first-use")
            delegated = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
        assert delegated["next_action"] == "ACQUIRE_UNDER_THE_FIRST_USE_DELEGATION"
        consent = delegated["source_ways"]["next_requests"]["consent"]
        assert consent["evidence_documents_per_issuer"] == 3
        assert "delegation" in delegated["source_ways"]["official"]["before"]

        captured = {
            "operation": "EVIDENCE_PREPARE",
            "result_hash": service.result_hash(),
            "evidence_as_of": preview["evidence_as_of"],
            "preparation_binding_hash": preview["preparation_binding_hash"],
        }
        with monkeypatch.context() as unconsented:
            unconsented.setattr(
                service.review,
                "official_source",
                lambda: admit_official_source(network_consent=False),
            )
            before = service.registry.tasks()
            no_consent = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
            refusal = run_one(service, captured)
            consent_code = "evidence_review.explicit_sec_network_consent_required"
            assert no_consent.get("failure_code") == refusal.get("failure_code") == consent_code
            assert "prepare" not in no_consent["next_requests"]
            assert "evidence-consent set" in refusal["source_ways"]["official"]["command"]
            assert service.registry.tasks() == before
        service.review.close_source()

        # A run sent anyway, as a preview saved before would send it, fails each unit by name.
        sent = run_one(service, captured)
        assert sent["disposition"] == "ADMITTED", sent
        service.drain()
        section = service.evidence_cro()
        assert section["state"] == "AWAITING_ALTERNATIVE_EVIDENCE"
        assert section["explanation"].startswith(
            "This book cannot be reviewed under the installed sources:"
        ), section["explanation"]
        assert set(section["next_requests"]) == {"preview"}
        rows = section["coverage_progress"]["units"]
        assert [row["state"] for row in rows] == ["FAILED"] * UNIT_COUNT
        for row in rows:
            issuers = len(row["entity_ids"])
            sourced = int(held in row["entity_ids"])
            needed = next(count for count in range(issuers + 1) if count / issuers >= 0.6)
            assert row["failure_code"] == (
                "alternative_evidence.minimum_entity_coverage_not_met:"
                f"{sourced} of {issuers} issuers hold a source, {needed} needed"
            )
            assert row["issuers_without_source"] == [e for e in row["entity_ids"] if e != held]
            assert row["detail"] == refusal_words(row["failure_code"])["detail"]
            assert row["next_action"] == "ASK_FOR_OFFICIAL_ACQUISITION_OR_A_COVERING_PACKAGE"
        assert [row["unit_id"] for row in rows] == [value["unit_id"] for value in short]
        assert "package" not in section["source_ways"]
        assert section["source_ways"]["official"]["command"].endswith("--per-issuer 3")
    finally:
        service.session.stop()


def test_units_prepared_under_two_packages_say_why_they_cannot_be_reviewed_together(
    book: Any, tmp_path: Path
) -> None:
    """Units prepared under two packages say why they cannot be reviewed together."""

    workspace, report = book
    # The book's units, heaviest first, as its preview plans them: each package below covers
    # its own units, as RR5d's did.
    probe = start_coverage_service(workspace, coverage_authority(workspace, report), tmp_path)
    try:
        planned = run_one(probe, {"operation": "EVIDENCE_PREVIEW"})["coverage"]["units"]
    finally:
        probe.session.stop()
    (answered, answered_ids), (pending, pending_ids), (later, later_ids) = (
        (unit["unit_id"], tuple(unit["ordered_entity_ids"])) for unit in planned[:3]
    )
    first = start_coverage_service(
        workspace,
        coverage_authority(
            workspace, report, documents=coverage_documents(answered_ids + pending_ids)
        ),
        tmp_path,
    )
    directory = tmp_path / "analyst"
    try:
        preview = run_one(first, {"operation": "EVIDENCE_PREVIEW"})
        prepared = run_one(first, preview["next_requests"]["prepare"])
        first.drain()
        answer_unit(first, first.evidence_cro()["next_requests"][f"packet_{answered}"])
        first.drain()
        bundle = run_one(
            first,
            {
                "operation": "AGENT_BUNDLE_PREPARE",
                "agent_role": "ANALYST",
                "task_id": prepared["task_id"],
                "evidence_unit_id": pending,
                "bundle_directory": str(directory),
            },
        )
        assert bundle["status"] == "AGENT_BUNDLE_READY", bundle
        adapter = first.review.evidence_task_adapter
        packet = adapter.prepared_packet(
            UUID(prepared["task_id"]), now=first.review.clock(), unit_id=pending
        )
        answer = adapter.resources.analysis_actor(packet=packet).answer.model_dump(mode="json")
    finally:
        first.session.stop()

    # Another package installed for the third unit, its filings available an hour after the
    # first preparation's cutoff, and the Host served again an hour after that.
    available = _NOW + timedelta(hours=1)
    documents = tuple(
        document.model_copy(update={"captured_at": available, "available_at": available})
        for document in coverage_documents(later_ids)
    )
    second = start_coverage_service(
        workspace,
        coverage_authority(workspace, report, documents=documents),
        tmp_path,
        clock=lambda: _NOW + timedelta(hours=2),
    )
    stale = "alternative_evidence.task_resource_authority_mismatch:package"
    try:
        # The packet prepared under the replaced package is said to be stale where it is listed;
        # the unit answered under it keeps its analysis.
        section = second.evidence_cro()
        rows = {row["unit_id"]: row for row in section["coverage_progress"]["units"]}
        assert rows[pending]["state"] == "PREPARED"
        assert rows[pending]["detail"] == refusal_words(stale)["detail"]
        assert rows[pending]["next_action"] == "PREPARE_THE_UNIT_AGAIN"
        assert "detail" not in rows[answered]
        # Neither its packet nor its Analyst's bundle is offered, which the Host would refuse;
        # the preview its row names is offered bound.
        offered = section["next_requests"]
        assert not {f"packet_{pending}", f"analyst_bundle_{pending}"} & set(offered), offered
        assert "dossier" not in offered
        assert offered["preview"] == {
            "operation": "EVIDENCE_PREVIEW",
            "result_hash": second.result_hash(),
        }
        # Its Analyst's answer is refused naming what moved, with its unit and the way on.
        refusal = run_one(
            second,
            {
                "operation": "AGENT_ANSWER_SUBMIT",
                "bundle_directory": str(directory),
                "agent_answer": answer,
            },
        )
        assert (refusal["status"], refusal["failure_code"]) == ("REFUSED", stale), refusal
        assert refusal["detail"] == refusal_words(stale)["detail"]
        assert refusal["evidence_unit_id"] == pending
        assert refusal["next_requests"]["preview"]["operation"] == "EVIDENCE_PREVIEW"

        # The third unit prepared and answered under the new package, at its own cutoff.
        preview = run_one(second, refusal["next_requests"]["preview"])
        assert preview["evidence_as_of"].startswith("2026-08-12T18:00:00"), preview
        run_one(second, preview["next_requests"]["prepare"])
        second.drain()
        answer_unit(second, second.evidence_cro()["next_requests"][f"packet_{later}"])
        second.drain()

        # Two analyses at different cutoffs: no review reads them together, and every read on
        # the route says so in words, with the way on, where the book's read had failed.
        cutoff, earliest = "2026-08-12T16:00:00Z", "2026-08-12T17:00:00Z"
        section = second.evidence_cro()
        assert section["state"] == "AWAITING_ALTERNATIVE_EVIDENCE", section["state"]
        assert set(section["next_requests"]) == {"preview"}
        dossier = run_one(second, {"operation": "CRO_REVIEW_DOSSIER"})
        assert dossier["disposition"] == "REFUSED_EVIDENCE_CUTOFFS_DIFFER", dossier
        late = re.fullmatch(
            r"chief_risk_officer\.dossier_cutoff_invalid:(\d+) citations? of 1 unit after the "
            rf"cutoff {cutoff}, the earliest {earliest}",
            dossier["failure_code"],
        )
        assert late is not None and int(late[1]) >= 1, dossier["failure_code"]
        assert dossier["detail"] == section["explanation"]
        assert f"the earliest, {cutoff} ({answered})" in dossier["detail"]
        assert (
            f"of {later} became available after it, the earliest at {earliest}"
            in (dossier["detail"])
        )
        assert dossier["detail"].endswith(PACKAGE_RULE)
        assert dossier["next_requests"] == section["next_requests"]
        cro = run_one(
            second,
            {
                "operation": "AGENT_BUNDLE_PREPARE",
                "agent_role": "CRO",
                "bundle_directory": str(tmp_path / "cro"),
            },
        )
        assert (cro["failure_code"], cro["detail"]) == (dossier["failure_code"], dossier["detail"])
    finally:
        second.session.stop()


def test_official_acquisition_reviews_a_wide_book_with_quiet_holdings_at_one_cutoff(
    book: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Official acquisition reviews a wide book with quiet holdings at one cutoff."""

    from alphalattice.control.product_host.composition.evidence_review_workspace import (
        live_evidence_policy,
    )
    from alphalattice.evidence.alternative_evidence.sources.sec_edgar import SecEdgarSource
    from tests.alternative_evidence_desk.sec_scenario_transport import (
        ScenarioFiling,
        SecScenarioTransport,
        filing_body,
    )

    workspace, report = book
    # One quiet holding in each of three of the planned units: each filed its two periodic
    # reports a quarter before the cutoff, outside the 30-day window. A fourth filed since, on a
    # form with no reading here, and so did a fifth, beside the two that are read.
    quiet, foreign, beside = ("QA03", "QA20", "QA41"), "QA30", "QA31"
    registry = {item.ticker: (item.cik, item.legal_name) for item in coverage_registry().entries}
    filings: dict[str, list[ScenarioFiling]] = {}
    bodies: dict[str, bytes] = {}
    for entity, (cik, _name) in registry.items():
        months = ("05", "04") if entity in {*quiet, foreign} else ("08", "07")
        filings[cik] = [
            ScenarioFiling(
                f"{cik}-26-{50 + index:06d}",
                form,
                f"2026-{month}-01",
                f"2026-{month}-01T20:00:00.000Z",
                f"{entity.casefold()}-{form.casefold()}.htm",
                period,
            )
            for index, (form, month, period) in enumerate(
                zip(("10-Q", "10-K"), months, ("2026-03-28", "2025-09-27"), strict=True)
            )
        ]
        if entity in {foreign, beside}:
            at = ("2026-08-03", "2026-08-03T20:00:00.000Z", "news.htm")
            filings[cik].insert(0, ScenarioFiling(f"{cik}-26-000060", "6-K", *at))
        claim = PLANTED_CLAIMS[COVERAGE_TOPICS[entity]]
        for filing in filings[cik]:
            narrative = filing_body(filing.accession).decode()
            bodies[SecScenarioTransport.locator(cik, filing)] = narrative.replace(
                "<body>", f"<body><p>{claim}</p>", 1
            ).encode()
    transport = SecScenarioTransport(registry=registry, filings=filings, bodies=bodies)
    transport.retrieved_at = _NOW
    refused = {
        entity: f"https://data.sec.gov/submissions/CIK{registry[entity][0]}.json"
        for entity in ("QA10", "QA11")
    }
    raw = "invalid literal for int() with base 10: 'Content-Length: 9x<raw header>'"
    transport.failures[refused["QA10"]] = lambda: ValueError(raw)  # what a source sent
    code = "alternative_evidence.sec_response_too_large"
    transport.failures[refused["QA11"]] = lambda: ValueError(code)  # a product refusal code
    recorded = coverage_authority(workspace, report, minimum_entity_coverage=1.0)
    assert recorded.evidence_resources is not None
    authority = replace(
        recorded,
        evidence_resources=replace(
            recorded.evidence_resources,
            live_source=SecEdgarSource(transport, read_observations=unit_bounded_sec_read),
        ),
        evidence_policy=live_evidence_policy(recorded.evidence_policy),
    )
    service = start_coverage_service(workspace, authority, tmp_path)
    try:
        preview = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
        assert preview["status"] == "EVIDENCE_PREPARATION_READY", preview
        assert preview.get("source_ways") is None
        with caplog.at_level("WARNING"):
            prepared = run_one(service, preview["next_requests"]["prepare"])
        # Each issuer whose index the inventory could not read is named in the Host log with its
        # reason's class, and its message only when that is a product code: never what the source
        # sent, nor the request. It is packed on its reservation and read with its unit.
        (unread,) = [r.getMessage() for r in caplog.records if "inventory_unread" in r.getMessage()]
        assert "2 of " in unread and f"ValueError: {code} (1): QA11" in unread
        assert "ValueError (1): QA10" in unread
        assert "raw header" not in unread and "Content-Length" not in unread
        assert "data.sec.gov" not in unread
        for url in refused.values():
            transport.failures.pop(url)
        assert prepared["disposition"] == "ADMITTED", prepared
        service.drain()
        task = service.registry.task(UUID(prepared["task_id"]))
        assert task.lifecycle is TaskLifecycle.SUCCEEDED, task.failure_code
        adapter = service.review.evidence_task_adapter
        run = adapter.run_of(task)
        assert run is not None and tuple(sorted(run.nothing_filed)) == quiet
        assert not set(quiet) & set(run.ordered_entity_ids)
        assert [one.entity_id for one in run.unread_alone] == [foreign]
        assert [one.entity_id for one in run.unread_beside] == [beside]
        assert len(run.units) == -(-(COVERAGE_BOOK_SIZE - len(quiet) - 1) // 8)
        assert {unit.request.evidence_as_of for unit in run.units} == {run.evidence_as_of}
        assert {value["state"] for value in adapter.unit_states(task).values()} == {"PREPARED"}

        section = service.evidence_cro()
        packets = {k: v for k, v in section["next_requests"].items() if k.startswith("packet_")}
        assert len(packets) == len(run.units)
        for key in sorted(packets):
            answer_unit(service, packets[key])
            service.drain()
        section = service.evidence_cro()
        assert section["state"] == "ALTERNATIVE_EVIDENCE_READY_FOR_REVIEW", section["explanation"]
        body = run_one(service, section["next_requests"]["dossier"])
        dossier = PortfolioReviewDossier.model_validate(body["dossier"])
        assert dossier.evidence_as_of == run.evidence_as_of
        assert len(dossier.evidence_children) == len(run.units)
        assert {child.evidence_as_of for child in dossier.evidence_children} == {run.evidence_as_of}
        assert dossier.citations
        assert all(value.available_at <= dossier.evidence_as_of for value in dossier.citations)
        states = {issuer.entity_id: issuer.review_state for issuer in dossier.issuers}
        assert {entity: states[entity] for entity in quiet} == dict.fromkeys(quiet, "NOTHING_FILED")
        assert (dossier.coverage.nothing_filed_ending_weight_coverage or 0.0) > 0.0

        def told(entity: str) -> str:
            number = int(registry[entity][0])
            return (
                "reports filed and not read here in the last 30 days: 1, the newest a 6-K of "
                f"2026-08-03, shown at https://www.sec.gov/Archives/edgar/data/{number}/"
                f"{number:010d}26000060/news.htm by the SEC"
            )

        assert dossier.coverage.unavailable_reasons[-2:] == (
            f"{foreign} is not reviewed: {told(foreign)}",
            f"Beside what was read of {beside}: {told(beside)} (not covered by this review)",
        )
        assert foreign not in states and dossier.coverage.unreached_ending_weight_coverage > 0.0

        # The next day one holding filed. The SEC's search names it: its index is read, and the two
        # that could not be read before. With no answer, or the last read too old, every index is.
        cik = registry["QA05"][0]
        late = ScenarioFiling(
            f"{cik}-26-000077", "NT 10-Q", "2026-08-13", "2026-08-12T22:00:00Z", "nt.htm"
        )
        transport.add_filing(cik, late, b"")
        selector = BookSelector(result_hash=service.result_hash())

        def asked(days: int) -> tuple[int, set[str]]:
            transport.reset_calls()
            at = run.evidence_as_of + timedelta(days=days)
            service.review.resolve_coverage(selector, evidence_as_of=at, read_inventory=True)
            return transport.search_calls, {u for u in transport.calls if "/submissions/" in u}

        every = {f"https://data.sec.gov/submissions/CIK{cik}.json" for cik, _ in registry.values()}
        transport.searchable = True
        filed = f"https://data.sec.gov/submissions/CIK{cik}.json"
        assert asked(1) == (1, {filed, *refused.values()})

        # A plan carried on is as old as the index behind it: days later the question still starts
        # before that read, and once it is a week old the index is read, however new the plan.
        def carried(days: float, *read: float, former: str = "") -> tuple[int, set[str]]:
            transport.reset_calls()
            at = run.evidence_as_of + timedelta(days=days)

            def request_for(one: tuple[str, ...]) -> AlternativeEvidenceRequest:
                asked = service.review.evidence_policy.request(
                    ordered_entity_ids=one, evidence_as_of=at
                )
                if not former or one != ("QA05",):
                    return asked
                several = AlternativeEvidenceIssuerNumbers(entity_id="QA05", ciks=(cik, former))
                held = dict(asked) | {"issuer_numbers": (several,)}
                del held["request_hash"]
                return seal_contract(AlternativeEvidenceRequest, "request_hash", **held)

            adapter.read_inventory(
                entities=tuple(sorted(registry)),
                evidence_as_of=at,
                request_for=request_for,
                earlier={run.evidence_as_of + timedelta(days=day) for day in read},
            )
            return transport.search_calls, {u for u in transport.calls if "/submissions/" in u}

        assert carried(3, 0, 1) == (1, set())
        (question,) = [url for url in transport.calls if "efts.sec.gov" in url]
        assert f"startdt={run.evidence_as_of.date() - timedelta(days=1)}" in question
        # A plan of one number does not stand for a company asked for under two.
        both = {filed, filed.replace(cik, "0000999999")}
        assert carried(3.5, 0, 1, 3, former="0000999999") == (1, both)
        assert carried(7.5, 0, 1, 3) == (1, every - {filed, *refused.values()})
        assert asked(8) == (0, every)
        transport.searchable = False
        assert asked(2) == (1, every)
        _assert_an_earlier_versions_run_calls_nobody_quiet(
            service, run, sorted((*quiet, foreign)), monkeypatch
        )
    finally:
        service.session.stop()


def _assert_an_earlier_versions_run_calls_nobody_quiet(service, run, unread, monkeypatch) -> None:
    """Sealed with the indexes it rests on before other forms were counted: it is not taken again
    where the indexes may be read, and its dossier says who read them and when."""
    review, adapter = service.review, service.review.evidence_task_adapter
    artifacts, policy = adapter.runtime.artifacts, run.units[0].request.source_policy
    window, budget = policy.sec_recent_8k_days, policy.maximum_documents_per_issuer
    held = {"evidence_as_of": run.evidence_as_of, "policy_budget": budget}

    def before(sealed, identity, **changed):
        kept = {k: v for k, v in dict(sealed).items() if k not in {identity, "unread"}}
        return seal_contract(type(sealed), identity, **kept | changed)

    for entity in unread:
        now = adapter._inventory_read(entity, window_days=window, **held).plan
        plan = before(now, "plan_hash")
        named = {"entity_id": entity, "event_window_days": window, **held}
        capacity = plan.unit_capacity
        key = inventory_read_key(**named, unit_capacity=capacity, unread_counted=False)
        read = SecFilingInventoryRead(plan=plan, read_hash=key)
        artifacts.publish("sec-inventory-reads", key, read)
    older = before(run, "run_hash", nothing_filed=tuple(unread))
    selector = BookSelector(result_hash=service.result_hash())
    with monkeypatch.context() as earlier:
        earlier.setattr(adapter, "run_of", lambda _task: older)
        assert review.resolve_coverage(selector, evidence_as_of=run.evidence_as_of).run is older
        again = review.resolve_coverage(
            selector, evidence_as_of=run.evidence_as_of, read_inventory=True
        )
        assert again.run.unread == run.unread
        dossier, *_ = review._review_dossier_read(selector, evidence_as_of=run.evidence_as_of)
    assert not dossier.coverage.nothing_filed_ending_weight_coverage
    said = "its list of filings was read on {day} by an earlier version, which did not count the"
    said = said.format(day=run.evidence_as_of.date())
    assert [
        reason.partition(" is not reviewed: ")[0]
        for reason in dossier.coverage.unavailable_reasons
        if said in reason
    ] == unread


def test_every_coverage_floor_is_judged_by_one_rule_that_leaves_quiet_holdings_out() -> None:
    """Every coverage floor is judged by one rule that leaves quiet holdings out."""

    from alphalattice.evidence.alternative_evidence.runtime.coverage import sources_short

    asked: list[tuple[str, ...]] = []

    def quiet(uncovered: tuple[str, ...]) -> frozenset[str]:
        asked.append(uncovered)
        return frozenset({"E", "F"})

    book = ("A", "B", "C", "D", "E", "F", "G", "H")
    assert sources_short(book, {"A", "B", "C", "D", "G"}, floor=0.6, quiet=quiet) is None
    assert asked == [], "the quiet issuers are asked for only when the share falls short"
    assert sources_short(book, {"A", "B", "C", "D"}, floor=0.6, quiet=quiet) is None
    short = sources_short(book, {"A", "B", "C", "D"}, floor=0.7, quiet=quiet)
    assert short is not None and asked[-1] == ("E", "F", "G", "H")
    assert str(short) == (
        "alternative_evidence.minimum_entity_coverage_not_met:"
        "4 of 6 issuers hold a source, 5 needed, 2 filed nothing to read"
    )
    assert (short.held, short.issuers, short.needed, short.quiet) == (4, 6, 5, 2)
    assert short.uncovered == ("G", "H")


def _one_core(service: Any) -> None:
    """The workspace's CPU budget at one core, set through the owner the CLI's
    `cpu-budget --set 1` reaches: one unit prepares at a time (F1)."""

    body = service.session.operations.set_cpu_budget("1", chosen_by="HUMAN")
    assert (body["status"], body["cpu_budget"], body["chosen_by"]) == ("CPU_BUDGET", 1, "HUMAN")
    assert body["machine"]["processors"] >= 1 and body["a_book_now"]["units_at_once_at_most"] == 1


class _Killed(BaseException):
    """The worker's death: raised where a kill lands, it unwinds past every handler."""


def _interrupted_preparation(
    service: Any, monkeypatch: pytest.MonkeyPatch, killed_stage: str
) -> tuple[dict[str, Any], UUID]:
    """Preview and prepare the book with the writer killed at the fourth unit's `killed_stage`,
    after the stage ran and before its receipt: the kill unwinds past every handler and the
    runner's failure record never lands, as when the process dies, so the ledger keeps the
    running Task with that stage unverified. The kill is lifted after the drain."""

    original = AlternativeEvidenceDocumentTaskAdapter.verify_stage
    record = DuckDbTaskControlRegistry.mark_recovery_required
    # The fourth unit: three units have receipts before its first stage, four after it.
    started = 3 if killed_stage == "admit_evidence_request" else 4
    dead: list[str] = []

    def kill_at_fourth_unit(
        self: Any, *, task: Any, execution: Any, work_item: Any, evidence: Any
    ) -> Any:
        if work_item.stage_id.endswith(f"_{killed_stage}") and (
            len({r.stage_id[:3] for r in self.registry.stage_receipts(task.task_id)}) == started
        ):
            dead.append(work_item.stage_id)
            raise _Killed(work_item.stage_id)
        return original(
            self, task=task, execution=execution, work_item=work_item, evidence=evidence
        )

    def nothing_after_the_kill(self: Any, **kwargs: Any) -> Any:
        if dead:
            raise _Killed(dead[0])
        return record(self, **kwargs)

    monkeypatch.setattr(AlternativeEvidenceDocumentTaskAdapter, "verify_stage", kill_at_fourth_unit)
    monkeypatch.setattr(DuckDbTaskControlRegistry, "mark_recovery_required", nothing_after_the_kill)
    try:
        preview = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
        prepared = run_one(service, preview["next_requests"]["prepare"])
        service.drain()
    finally:
        monkeypatch.undo()
    task_id = UUID(prepared["task_id"])
    left = service.registry.task(task_id)
    assert dead and left.lifecycle is TaskLifecycle.RUNNING, "the runner recorded nothing"
    items = {item.stage_id: item for item in service.registry.work_items(task_id)}
    # The stage ran and holds its evidence; it was never verified.
    assert items[dead[0]].lifecycle is WorkItemLifecycle.READY_FOR_VERIFICATION
    return preview, task_id


def _recovers(
    second: Any, task_id: UUID, preview: dict[str, Any], passes_before_restart: int
) -> None:
    """The restarted Host resumes the run and prepares only the units not committed."""
    assert second.session.resumed_task_ids == (task_id,)
    second.drain()
    assert second.registry.task(task_id).lifecycle is TaskLifecycle.SUCCEEDED
    states = second.review.evidence_task_adapter.unit_states(second.registry.task(task_id))
    assert passes_before_restart + _embedding_passes(second) == UNIT_COUNT, (
        "the three committed units were not redone"
    )
    assert {value["state"] for value in states.values()} == {"PREPARED"}
    section = second.evidence_cro()
    assert section["state"] == "ANALYST_PACKET_PREPARED"
    assert section["coverage_progress"]["complete"] is True
    again = run_one(second, preview["next_requests"]["prepare"])
    assert again["disposition"] == "REUSED_EXACT" and again["task_id"] == str(task_id)
    evidence_tasks = [
        task
        for task in second.registry.tasks()
        if task.task_kind == AlternativeEvidenceDocumentTaskAdapter.task_kind
    ]
    assert len(evidence_tasks) == 1, "resumed once, never admitted twice"
    # What the resumed preparation ran with, and why, is its receipt.
    ran = second.session.operations.cpu_budget()["last_preparation"]
    assert ran["task_id"] == str(task_id) and ran["units"] == UNIT_COUNT
    assert (ran["cpu_budget"], ran["units_at_once"], ran["threads_per_session"]) == (1, 1, 1)
    assert ran["reason"].startswith("set to 1 cores")


def _starts_fresh(second: Any, task_id: UUID) -> None:
    """Past its acquisition window the run's recovery stops at its first unit's admission with
    the verifier's refusal named; it is offered a fresh start, never RECOVER again, and a fresh
    request supersedes it instead of joining it."""
    assert second.session.resumed_task_ids == (task_id,)
    second.drain()
    stopped = second.registry.task(task_id)
    assert stopped.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
    assert stopped.failure_code == (
        "TASK_RECOVERY_EVIDENCE_INVALID:u01_admit_evidence_request:"
        "alternative_evidence.acquisition_deadline_exceeded"
    )
    assert second.session.resume_refusal(stopped) == "task_control.recovery_prefix_unverifiable"
    view = second.get(f"/api/tasks/recovery?task_id={task_id}")
    actions = {item["action"]: item for item in view["actions"]}
    assert not actions["RECOVER"]["available"] and actions["CANCEL"]["available"]
    _, resumed = second.request(
        "/api/recover",
        method="POST",
        payload={
            "operation": "RECOVER",
            "task_id": str(task_id),
            "expected_task_hash": stopped.record_hash,
        },
    )
    assert resumed["failure_code"] == "task_control.recovery_prefix_unverifiable"
    assert "Start fresh" in resumed["detail"] and "cancel" in resumed["next_requests"]

    fresh_preview = run_one(second, {"operation": "EVIDENCE_PREVIEW"})
    fresh = run_one(second, fresh_preview["next_requests"]["prepare"])
    assert fresh["disposition"] != "REUSED_IN_FLIGHT" and fresh["task_id"] != str(task_id)
    second.drain()
    assert second.registry.task(UUID(fresh["task_id"])).lifecycle is TaskLifecycle.SUCCEEDED
    assert second.registry.task(task_id).lifecycle is TaskLifecycle.CANCELLED


@pytest.mark.parametrize(
    ("killed_stage", "restarted_after"),
    [
        pytest.param("admit_evidence_request", timedelta(0), id="killed-in-the-first-stage"),
        pytest.param("canonicalize_documents", timedelta(0), id="killed-in-a-middle-stage"),
        pytest.param("select_evidence_spans", timedelta(0), id="killed-in-the-last-stage"),
        pytest.param(
            "admit_evidence_request",
            timedelta(hours=2),
            id="restarted-past-the-acquisition-window",
            marks=pytest.mark.proves("alternative_evidence.a_stopped_preparation_starts_fresh"),
        ),
    ],
)
def test_an_interrupted_run_resumes_after_restart_without_repeating_completed_units(
    book: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    killed_stage: str,
    restarted_after: timedelta,
) -> None:
    """requirement: committed units survive an interruption and a real restart; within the
    acquisition window recovery prepares only what was not committed, whichever stage was hit,
    and past it the run starts fresh."""

    workspace, report = book
    authority = coverage_authority(workspace, report)
    first = start_coverage_service(workspace, authority, tmp_path)
    try:  # every step on a started Host stops it, so a failure leaves no Host holding files
        # The interruption is placed by the order the units run in: one at a time,
        # on a CPU budget of one core.
        _one_core(first)
        preview, task_id = _interrupted_preparation(first, monkeypatch, killed_stage)
        passes_before_restart = _embedding_passes(first)
        # The fourth unit's retrieval is built before its last stage, never before the others.
        assert passes_before_restart == (4 if killed_stage == "select_evidence_spans" else 3)
        section = first.evidence_cro()
        assert section["state"] == "EVIDENCE_REFRESH_IN_PROGRESS"
        progress = section["coverage_progress"]
        assert progress["units_prepared"] == 3 and progress["units_pending"] == UNIT_COUNT - 3
        assert section["task_id"] == str(task_id)
    finally:
        first.session.stop()

    second = start_coverage_service(
        workspace,
        coverage_authority(workspace, report),
        tmp_path,
        clock=lambda: _NOW + restarted_after,
    )
    try:
        _one_core(second)
        if restarted_after:
            _starts_fresh(second, task_id)
        else:
            _recovers(second, task_id, preview, passes_before_restart)
    finally:
        second.session.stop()


@pytest.mark.proves("alternative_evidence.host_stop_preserves_coverage_run")
@pytest.mark.parametrize("boundary", ["build", "search"])
def test_host_stop_leaves_a_coverage_unit_to_resume(
    single_service: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    from threading import Event

    from alphalattice.capabilities.domain_contracts.host_stop import checkpoint
    from alphalattice.evidence.alternative_evidence.retrieval.session import (
        AlternativeEvidenceRetrievalSession,
    )
    from tests.alternative_evidence_desk.review_http_support import start_service

    service = single_service
    stopping, entered, release = Event(), Event(), Event()
    service.session.stop_requested = stopping.is_set
    adapter = service.review.evidence_task_adapter
    runtime = adapter.runtime
    owner, method = (
        (runtime, "build_retrieval")
        if boundary == "build"
        else (AlternativeEvidenceRetrievalSession, "search")
    )
    original = getattr(owner, method)

    def paused(*args, **kwargs):
        entered.set()
        assert release.wait(20)
        if boundary == "build":
            checkpoint()
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, method, paused)
    try:
        preview = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
        prepared = run_one(service, preview["next_requests"]["prepare"])
        task_id = UUID(prepared["task_id"])
        assert entered.wait(20)
        stopping.set()
        service.session.dispatcher._begin_drain()
        release.set()
        assert service.session.dispatcher.close(timeout=20)
        task = service.registry.task(task_id)
        assert task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED
        assert task.failure_code == "HOST_STOP_REQUESTED"
        detail = service.get(f"/api/tasks/recovery?task_id={task_id}")["stop"]["detail"]
        assert "Host" in detail and "resume" in detail
        assert all(
            item.evidence_kind != "alternative_evidence_unit_failure"
            for state in service.registry.work_items(task_id)
            for item in state.evidence
        )
        authority = service.session.review_authority
        workspace = service.session.workspace
        monkeypatch.setattr(owner, method, original)
        service.session.stop()
        again = start_service(workspace, authority, tmp_path)
        try:
            assert task_id in again.session.resumed_task_ids
            again.drain()
            assert again.registry.task(task_id).lifecycle is TaskLifecycle.SUCCEEDED
        finally:
            again.session.stop()
    finally:
        release.set()


def test_a_single_unit_book_is_a_run_of_one_unit(single_service: Any) -> None:
    """Control: Single unit book is run of one unit."""

    service = single_service
    preview = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
    assert preview["coverage"]["unit_count"] == 1
    (planned,) = preview["coverage"]["units"]
    assert (
        preview["next_requests"]["prepare"]["preparation_binding_hash"]
        == (preview["preparation_binding_hash"])
    )
    section = service.evidence_cro()
    assert section["coverage_progress"] is None
    prepared = run_one(service, preview["next_requests"]["prepare"])
    service.drain()
    task = service.registry.task(UUID(prepared["task_id"]))
    assert task.input.payload["purpose"] == COVERAGE_RUN_PURPOSE
    assert task.input.payload["unit_count"] == 1
    (run,) = service.review.artifacts.values(
        "evidence-coverage-runs", AlternativeEvidenceCoverageRun
    )
    (unit,) = run.units
    assert unit.preparation_intent_hash == planned["preparation_intent_hash"]
    ways = brought(service, prepared)
    packets = [value for value in ways.values() if value.get("operation") == "EVIDENCE_PACKET"]
    assert packets == [ways[f"packet_{unit.unit_id}"]]
    assert packets[0]["task_id"] == prepared["task_id"]
    assert packets[0]["evidence_unit_id"] == unit.unit_id
    adapter = service.review.evidence_task_adapter
    assert adapter.completed_unit(unit.preparation_intent_hash) == (task.task_id, unit.unit_id)
    again = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
    assert again["source_check"] == again["coverage"]["units"][0]["source_check"]
    assert again["prepared_task_id"] == prepared["task_id"]


@pytest.mark.proves("alternative_evidence.review_rerun_joins_its_preparation")
def test_a_rerun_joins_a_parked_preparation_and_the_supervisor_hands_it_back(
    single_service: Any,
) -> None:
    """A second review admits nothing, and a parked preparation runs without anyone's RECOVER."""

    service = single_service
    review, registry = service.review, service.registry
    selector = BookSelector(result_hash=service.result_hash())
    coverage = review.resolve_coverage(selector, evidence_as_of=_NOW, read_inventory=True)
    review.evidence_task_adapter.admit_run(coverage.run)
    parked = AlternativeEvidenceRefreshCommand(
        application=review, run=coverage.run, prepare_only=True, subject=selector
    ).admit()  # its command is gone, as a Host's that returned before its turn came
    count = len(registry.tasks())
    for later in (timedelta(minutes=1), timedelta(hours=1)):
        joined = review.refresh_evidence(
            dispatcher=service.session.dispatcher,
            selector=selector,
            evidence_as_of=_NOW + later,
            prepare_only=True,
        )
        assert (joined.disposition, joined.task_id) == ("REUSED_IN_FLIGHT", parked.task_id)
        assert joined.evidence_as_of == _NOW
    assert len(registry.tasks()) == count
    # A request that passed the look before admission beside another: Task Control refuses it.
    later = review.resolve_coverage(selector, evidence_as_of=_NOW + timedelta(hours=2))
    admitted = AlternativeEvidenceRefreshCommand(
        application=review, run=later.run, prepare_only=True
    ).admit()
    assert (admitted.joined, admitted.task_id) == (True, parked.task_id)
    assert len(registry.tasks()) == count
    supervisor = service.session.operations.supervisor
    (incident,) = supervisor.supervise_once()
    assert incident.code == "task_runtime.parked"  # a new Task's command may not be queued yet
    assert not incident.attempts
    supervisor.supervise_once()
    service.drain()
    assert registry.task(parked.task_id).lifecycle is TaskLifecycle.SUCCEEDED
    (kept,) = [record for record in supervisor.store.records() if record.key == incident.key]
    assert [(a.action, a.selected_by) for a in kept.attempts] == [("RECOVER", "HOST_SUPERVISOR")]


@pytest.mark.proves("alternative_evidence.review_stands_on_its_answers")
@pytest.mark.parametrize(
    ("carried", "chosen"), [((), "older"), (("A", "B", "C"), "newest")], ids=["answers", "carried"]
)
def test_a_review_stands_on_the_run_that_accounts_for_most_issuers(
    monkeypatch: pytest.MonkeyPatch, carried: tuple[str, ...], chosen: str
) -> None:
    """A later run nobody answered doesn't take the review from the run its analyses answer."""

    def run(name: str, units: dict[str, tuple[str, ...]], held: tuple[str, ...] = ()) -> Any:
        return SimpleNamespace(
            name=name,
            run_hash=name,
            scope_hash="scope",
            resource_binding_hash="package",
            evidence_as_of=_NOW,
            unpacked={*held},
            units=[
                SimpleNamespace(
                    obligation=SimpleNamespace(obligation_hash=key), ordered_entity_ids=entities
                )
                for key, entities in units.items()
            ],
        )

    runs = [run("newest", {"new": ("A", "B", "C")}, carried), run("older", {"old": ("A", "B")})]
    review = SimpleNamespace(
        clock=lambda: _NOW,
        evidence_task_adapter=SimpleNamespace(run_of=lambda run: run, carried_runs=lambda _: ()),
        _run_tasks=lambda _scope, evidence_as_of=None: iter(runs),
        _briefed_hold=lambda _run: True,  # no run here counts on a briefed read
    )
    monkeypatch.setattr(
        resume_module,
        "current_answers",
        lambda *_a, **_k: [SimpleNamespace(obligation_hash="old")],
    )
    sealed = EvidenceReviewApplication._sealed_run(
        review, SimpleNamespace(scope_hash="scope"), evidence_as_of=None
    )
    assert sealed.name == chosen


def test_a_preparation_admitted_before_every_book_was_a_run_is_carried_into_the_run(
    single_service: Any,
) -> None:
    """Control: Preparation admitted before every book was run is carried into run."""

    from alphalattice.control.product_host.composition.evidence_review_application import (
        AlternativeEvidenceRefreshCommand,
    )

    service = single_service
    review = service.review
    chosen = review.default_selector(None)
    now = review.clock()
    coverage = review.resolve_coverage(chosen, evidence_as_of=now, prepare_only=True)
    (unit,) = coverage.run.units
    # Exactly the Task a build before coverage runs admitted for a one-unit book.
    policy = replace(review.evidence_policy, admit_model_review=False)
    legacy = AlternativeEvidenceRefreshCommand(
        application=review,
        obligation=unit.obligation,
        request=unit.request,
        admission=policy.admission(request=unit.request, admitted_at=now),
        prepare_only=True,
    )
    legacy_task = service.session.dispatcher.submit(legacy).task_id
    service.drain()
    single = service.registry.task(legacy_task)
    assert single.lifecycle is TaskLifecycle.SUCCEEDED
    assert single.input.payload["purpose"] == "PREPARE_PACKET"
    adapter = review.evidence_task_adapter
    assert adapter.completed_unit(unit.preparation_intent_hash) == (legacy_task, None)
    passes = _embedding_passes(service)

    # The run at the single preparation's own cutoff, as a preview captured then.
    template = run_one(service, {"operation": "EVIDENCE_PREVIEW"})["next_requests"]["prepare"]
    prepared = run_one(
        service,
        {
            **template,
            "evidence_as_of": now.isoformat(),
            "preparation_binding_hash": coverage_intent_hash(coverage.run),
        },
    )
    service.drain()
    task = service.registry.task(UUID(prepared["task_id"]))
    assert task.input.payload["purpose"] == COVERAGE_RUN_PURPOSE
    assert task.lifecycle is TaskLifecycle.SUCCEEDED
    assert _embedding_passes(service) == passes, "the single preparation was carried"
    states = adapter.unit_states(task)
    assert {value["state"] for value in states.values()} == {"PREPARED"}
    packet = run_one(service, brought(service, prepared)[f"packet_{unit.unit_id}"])
    assert packet["status"] == "EVIDENCE_ANALYST_PACKET_READY"
    assert packet["prepared_task_id"] == prepared["task_id"]
    # the single Task's own packet still reads by its id
    assert adapter.prepared_packet(legacy_task, now=review.clock()) is not None


def test_the_book_ledger_reads_every_group_of_a_wide_book(book: Any, tmp_path: Path) -> None:
    """The book ledger reads every group of a wide book."""

    from alphalattice.evidence.alternative_evidence.analysis.routing import TOPICS
    from alphalattice.evidence.alternative_evidence.contracts import (
        MATTER_FAMILY_CORPORATE_EVENT,
        MATTER_FAMILY_FINANCING,
        MATTER_FAMILY_LITIGATION,
        MATTER_SELECTION_INTEGRATED,
        MatterSelectionPolicy,
    )
    from alphalattice.evidence.alternative_evidence.runtime.policy import AdmittedEvidencePolicy

    workspace, report = book
    integrated = MatterSelectionPolicy(
        method=MATTER_SELECTION_INTEGRATED,
        families=(MATTER_FAMILY_LITIGATION, MATTER_FAMILY_CORPORATE_EVENT, MATTER_FAMILY_FINANCING),
    )
    authority = replace(
        coverage_authority(workspace, report),
        evidence_policy=AdmittedEvidencePolicy(matter_selection=integrated),
    )
    service = start_coverage_service(workspace, authority, tmp_path)
    try:
        preview = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
        prepared = run_one(service, preview["next_requests"]["prepare"])
        assert prepared["disposition"] == "ADMITTED", prepared
        service.drain()
        task_id = prepared["task_id"]
        adapter = service.review.evidence_task_adapter
        states = adapter.unit_states(service.registry.task(UUID(task_id)))
        unchanged = (len(service.registry.tasks()), service.review.artifacts.write_count)
        ledger = run_one(service, {"operation": "EVIDENCE_LEDGER"})
        assert ledger["status"] == "EVIDENCE_BOOK_LEDGER"
        assert (ledger["total_groups"], ledger["page_count"], ledger["groups_per_page"]) == (
            UNIT_COUNT,
            1,
            20,
        )
        assert ledger["next_request"] is None
        groups = ledger["groups"]
        # In the section's own order (the book's priority), so the Reading
        # map and the progress list the same groups in the same places.
        progress = service.evidence_cro()["coverage_progress"]
        assert [group["group_id"] for group in groups] == [
            unit["unit_id"] for unit in progress["units"]
        ]
        assert sorted(group["group_id"] for group in groups) == sorted(states)
        for group in groups:
            unit = states[group["group_id"]]
            assert group["ordered_entity_ids"] == list(unit["ordered_entity_ids"])
            assert (group["state"], group["packet_task_id"], group["packet_unit_id"]) == (
                "PREPARED",
                task_id,
                group["group_id"],
            )
            assert {(cell["entity_id"], cell["topic"]) for cell in group["cells"]} == {
                (entity, str(topic)) for entity in group["ordered_entity_ids"] for topic in TOPICS
            }
            assert sum(group["cells_by_state"].values()) == len(group["cells"])
        # A group's cells are its unit packet's own coverage cells.
        last = groups[-1]
        detail = run_one(
            service,
            {
                "operation": "EVIDENCE_PACKET",
                "task_id": task_id,
                "evidence_unit_id": last["group_id"],
                "evidence_detail": "topic_coverage",
            },
        )
        # R20: the ledger whole, as the packet read's coverage shows it -- the cells and
        # the topics -- with the continuation scope whole and what else the map read per packet.
        assert last["cells"] == detail["evidence_view"]["coverage"]["cells"]
        assert last["topics"] == detail["evidence_view"]["coverage"]["topics"]
        assert last["continuation"] == detail["continuation_scope"]
        assert {
            key: last[key] for key in ("coverage_unit", "delivery", "continuation_request")
        } == {key: detail[key] for key in ("coverage_unit", "delivery", "continuation_request")}
        assert (len(service.registry.tasks()), service.review.artifacts.write_count) == unchanged
        with pytest.raises(ValueError, match="ledger_page_out_of_range:2 of 1"):
            run_one(service, {"operation": "EVIDENCE_LEDGER", "ledger_page": 2})
    finally:
        service.session.stop()


def test_the_book_ledger_refuses_one_unreadable_receipt_and_keeps_healthy_groups(
    book: Any, tmp_path: Path
) -> None:
    """An unreadable unit receipt refuses in place while other unit ledgers remain readable."""
    workspace, report = book
    service = start_coverage_service(workspace, coverage_authority(workspace, report), tmp_path)
    try:
        preview = run_one(service, {"operation": "EVIDENCE_PREVIEW"})
        prepared = run_one(service, preview["next_requests"]["prepare"])
        assert prepared["disposition"] == "ADMITTED", prepared
        service.drain()
        task_id = prepared["task_id"]
        adapter = service.review.evidence_task_adapter
        states = adapter.unit_states(service.registry.task(UUID(task_id)))
        unit_id = next(iter(states))
        receipt_hash, _span_set_hash = adapter.prepared_receipt_identity(
            UUID(task_id), unit_id=unit_id
        )
        receipt_path = (
            adapter.runtime.artifacts.root
            / "retrieval-access-receipts"
            / f"{blake3_filename(receipt_hash)}.json"
        )
    finally:
        service.session.stop()

    receipt_path.write_text("{", encoding="utf-8")
    reopened = coverage_authority(workspace, report)
    service = start_coverage_service(workspace, reopened, tmp_path)
    try:
        ledger = run_one(service, {"operation": "EVIDENCE_LEDGER"})
        assert ledger["status"] == "EVIDENCE_BOOK_LEDGER"
        assert len(ledger["groups"]) == UNIT_COUNT
        refused = next(group for group in ledger["groups"] if group["group_id"] == unit_id)
        assert refused["status"] == "REFUSED"
        assert refused["refusal"] == refused["failure_code"]
        assert refused["failure_code"].startswith("alternative_evidence.artifact_tampered")
        assert refused["packet_task_id"] == task_id
        assert "cells" not in refused
        requests = refused["next_requests"]
        assert requests["ledger"] == {
            "operation": "EVIDENCE_LEDGER",
            "result_hash": service.result_hash(),
            "ledger_page": 1,
        }
        assert requests["task"] == {"operation": "TASK_RECOVERY", "task_id": task_id}
        assert requests["storage"] == {"operation": "STORAGE_READBACK"}
        assert requests["workspace"] == {"operation": "WORKSPACE_SHOW"}
        assert requests["backups"] == {"operation": "WORKSPACE_BACKUPS"}
        healthy = [group for group in ledger["groups"] if group["group_id"] != unit_id]
        assert len(healthy) == UNIT_COUNT - 1
        assert all(group["cells"] for group in healthy)
    finally:
        service.session.stop()
