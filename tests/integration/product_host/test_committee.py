"""Publication-bound committee: blind stances, bounded debate, rulings and attributed delivery."""

from __future__ import annotations

import base64
import json
import os
import re
import shlex
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Lock, Timer
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

import numpy as np
import pyarrow as pa
import pytest
import yaml

from alphalattice.capabilities.domain_contracts import project_layout, spawn
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.quant.sector_history import SectorHistory
from alphalattice.control.data_platform.data_decision_rule import ADJUSTED_PRECISION
from alphalattice.control.product_host.composition import (
    committee,
    committee_materials,
    committee_words,
    company_name_display,
    portfolio_operations_dispatch,
    research_delivery,
    review_operations,
    tool_calls,
)
from alphalattice.control.product_host.composition import goals as composition
from alphalattice.control.product_host.composition import portfolio_result_context as context
from alphalattice.control.product_host.composition.decision_advancement import SCHEMA
from alphalattice.control.product_host.composition.evidence_review_application import (
    ANSWER_CATEGORY,
)
from alphalattice.control.product_host.composition.evidence_review_bundles import (
    EvidenceReviewBundles,
)
from alphalattice.control.product_host.composition.evidence_review_delivery import (
    EvidenceReviewDelivery,
)
from alphalattice.control.product_host.composition.goals import GoalApplication
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.operation_route_families import (
    WorkspaceOperationCall,
)
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioResearchOperations,
)
from alphalattice.control.product_host.composition.portfolio_result_context import date_risk
from alphalattice.control.product_host.composition.research_delivery import (
    delivery_page,
    export_update_delivery,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceError,
    ResearchWorkspaceManifest,
    publish_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.workspace_activity import WorkspaceActivity
from alphalattice.control.product_host.publication.goals import (
    SCHEDULE,
    GoalStore,
    session_work_declaration,
)
from alphalattice.control.product_host.strategies import strategy_sources
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.control.task_control.registry import TaskNotFoundError
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.control.workspace_runtime.verified_readbacks import VerifiedReadbacks
from alphalattice.evidence.alternative_evidence.publication.artifacts import (
    AlternativeEvidenceArtifactStore,
)
from alphalattice.foundation.causal_outcomes.execution.contracts import CapturedMarketBar
from alphalattice.foundation.data_layer import history as data_history
from alphalattice.foundation.data_layer import private_store
from alphalattice.foundation.feature_engine.runtime import strategy_days
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.storage.market_moments import MarketAt
from alphalattice.interface.local_application import cli_contract, client
from alphalattice.interface.local_application.activity import (
    ExternalActivityEventDocument,
    ExternalActivityReadQuery,
)
from alphalattice.interface.local_application.cli_contract import (
    BROWSER_LANGUAGE,
    REQUEST_LANGUAGE,
    REQUEST_PROVENANCE,
    RequestProvenance,
    worded,
    worded_refusal,
)
from alphalattice.interface.local_application.client import (
    compact_display,
    report_page,
    saved_answer_json,
)
from alphalattice.interface.local_application.portfolio_research import CommitteeMessage
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest as Request,
)
from alphalattice.interface.local_application.report_lines import is_fields_ask, is_line_ask
from alphalattice.interface.local_application.request_offers import join
from alphalattice.interface.local_application.review_page import AGAINST
from alphalattice.interface.local_application.web import (
    SESSION_COOKIE,
    SESSION_HEADER,
    AdmittedRequest,
    LocalWebApplication,
)
from alphalattice.investment.portfolio_strategy_lab.application.advancement_task import (
    ADVANCEMENT_TASK_KIND,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioUpdatePublication,
    portfolio_update_positions,
)
from alphalattice.investment.risk_research.surfaces import decomposition
from alphalattice.investment.risk_research.surfaces.returns import RiskReturnSurfaceError
from alphalattice.kernel.config import AGENT_HOSTS, longest_wait
from alphalattice.kernel.identity import blake3_digest, blake3_filename
from alphalattice.oversight.chief_risk_officer.decision.portfolio_review import (
    IssuerConclusion,
    PortfolioReviewDossierIssuer,
)
from alphalattice.oversight.chief_risk_officer.portfolio_evidence.contracts import ExposureBand
from alphalattice.protocols.actor_execution.answers import (
    AgentAnswerRecord,
    answer_digest,
    answer_slot,
    answer_view,
)
from alphalattice.protocols.actor_execution.bundles import (
    BUNDLE_INDEX,
    compose_bundle,
)
from alphalattice.protocols.research_authoring.contracts import AuthoringError
from devtools.evaluation.committee import _expected_suggestions, fact_findings, thread_findings
from tests._support.committee_fixtures import committee_readback
from tests._support.goal_stores import goal_store
from tests._support.identity_fixtures import fixture_digest
from tests._support.listed_company import BY_LISTING, CHINESE, ENGLISH, ROWS, reviewer
from tests._support.old_goal_folder import OldGoals, on_the_log
from tests._support.person_report import disputes_shown, label
from tests._support.workspace_reporting import assert_tryout_page, report_workspace
from tests.portfolio_strategy_lab.local_web_support import _manifest, _resolved, _Resolver
from tests.portfolio_strategy_lab.node_runner import run_node

pytestmark = pytest.mark.usefixtures("native_host_services")

TASK = str(UUID(int=11))
NOW = datetime(2026, 9, 9, 12, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def readback() -> dict[str, Any]:
    """A date's sealed publication as its update readback carries it."""
    return committee_readback(TASK, NOW)


EVIDENCE = {"state": "EVIDENCE_AUTHORITY_NOT_ADMITTED", "evidence_as_of": None}


def _newest_day(_book: object, body: dict[str, object]) -> dict[str, object]:
    """What the review says of a book that no later day of its update replaced: the answer as is."""
    return body


def _registered(listings: tuple[str, ...]) -> None:
    """The fixture's listings registered in world, as a market admission registers them: the
    catalog keeps Risk only over listings it holds."""
    from alphalattice.foundation.data_layer.chain import canonical
    from alphalattice.foundation.data_layer.store import stage
    from alphalattice.foundation.market_data_ops.storage.world import world_listing

    log, port = data_history.held(), data_history.store()
    key = {"family": "provider", "name": "committee-fixture", "version": 1}
    text = canonical(key | {"text": "The Committee fixture's listings."}).decode()
    log.record("definition.registered", ("definition", "provider/committee"), key, text=text)
    provider = log.require_lineage("provider", "committee-fixture")
    rows = {
        "listing_id": [world_listing(item) for item in listings],
        "market_id": [port.market_id("XNYS", provider)] * len(listings),
    }
    with stage(data_history.data_root(), "listing", provider, pa.table(rows)) as staged:
        port.commit(staged)


@pytest.fixture
def risk_source(
    readback: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Any]:
    """The book's installed Risk surface over real sessions and the market data's later returns,
    dated in a Host's history as the Committee dates it: its factor surfaces live in the catalog."""
    positions = portfolio_update_positions(
        PortfolioUpdatePublication.model_validate(readback["publication"])
    )
    session, listings = positions.schedule.formation_session, tuple(readback["listing_labels"])
    days = [
        p.formation_session
        for p in context.planned_local_qa_schedule(
            session - timedelta(days=950), session + timedelta(days=9)
        )
    ]
    table = np.random.default_rng(5).normal(0.0, 0.01, (len(days), len(listings)))
    rows = {d: i for i, d in enumerate(days)}
    state = SimpleNamespace(positions=positions, k=days.index(session), days=days, table=table)
    state.sessions, state.bars, state.listings = days, set(listings), listings
    state.issued_table, state.market_available = table.copy(), True
    surface_hash = fixture_digest("committee Risk surface")
    manifest_revision = fixture_digest("committee universe")
    authority = SimpleNamespace(
        authority_hash=readback["source_authority_hash"],
        risk_return_surface_hash=surface_hash,
        sector_map_hash=fixture_digest("committee sector map"),
    )
    classification = SimpleNamespace(
        map_hash=authority.sector_map_hash,
        sector_revision=fixture_digest("committee sector revision"),
        manifest_revision=manifest_revision,
        entries=[
            SimpleNamespace(listing_id=v, sector_name=v[-1], sector_key=None) for v in listings
        ],
    )
    surface = SimpleNamespace(
        surface_hash=surface_hash,
        epoch=SimpleNamespace(
            ordered_listing_ids=listings, universe_manifest_revision=manifest_revision
        ),
    )
    state.epoch = surface.epoch

    def carried(_universe: Any, listing: Any, sessions: Any, sources: Any) -> Any:
        state.derived += 1
        values = {
            bar["session_date"]: bar["open"] for bar in sources[listing.listing_id][0].to_pylist()
        }
        if not set(sessions) <= values.keys():
            raise RiskReturnSurfaceError("risk_research.return_bars_missing")
        return tuple(
            {
                "open_total_return_log": values[d],
                "row_hash": canonical_hash((d.isoformat(), values[d])),
            }
            for d in sessions[1:]
        )

    def issued(snapshot_hash: str) -> Any:
        assert snapshot_hash == readback["publication"]["source_snapshot_hash"]
        if not state.market_available:
            raise ValueError("content_store.artifact_missing")
        return SimpleNamespace(
            bars=tuple(
                CapturedMarketBar(listing, "fixture", day, price, price, price, price, 1)
                for day in days[max(0, state.k - 8) : state.k + 1]
                for column, listing in enumerate(listings)
                if listing in state.bars
                for price in (float(state.issued_table[rows[day], column]),)
            ),
            actions=tuple(event for events in state.actions.values() for event in events),
        )

    state.derived, state.actions, state.symbols = 0, {}, {}
    market = SimpleNamespace(
        load_universe_manifest_revision=lambda revision: SimpleNamespace(revision_sha256=revision),
        listing_scope=lambda _u, listing_ids: [
            SimpleNamespace(listing_id=v, symbol=state.symbols.get(v, v)) for v in listing_ids
        ],
    )
    reader = SimpleNamespace(
        available_sessions=lambda _surface: tuple(state.sessions),
        read_sessions=lambda _surface, kept: table[[rows[d] for d in kept]],
    )
    history = SectorHistory(classification.sector_revision, {v: v[-1] for v in listings})
    stores = SimpleNamespace(load_manifest=lambda _hash: surface)
    relative_path = (
        f"artifacts/portfolio-strategy-lab/{strategy_sources.CATEGORY}/"
        f"{blake3_filename(authority.authority_hash)}.json"
    )
    monkeypatch.setattr(
        strategy_sources.PortfolioResearchArtifactStore, "load", lambda *_a, **_k: authority
    )
    monkeypatch.setattr(context, "named_map", lambda *_a, **_k: classification)
    monkeypatch.setattr(
        context, "sector_history", lambda *_a: SimpleNamespace(subset=lambda _v: history)
    )
    monkeypatch.setattr(context, "RiskReturnArtifactStore", lambda _root: stores)
    monkeypatch.setattr(context, "CausalRiskReturnReader", lambda _root: reader)
    monkeypatch.setattr(context, "MarketDataRepository", lambda _workspace: market)
    monkeypatch.setattr(context, "listing_returns", carried)
    manifest = SimpleNamespace(
        strategy_artifacts=(
            SimpleNamespace(
                artifact_key=strategy_sources.ARTIFACT_KEY, relative_path=relative_path
            ),
        ),
        research_strategies=None,
        decision_updates=None,
    )
    updates = SimpleNamespace(
        final_names=lambda _task: (),
        publication_task=lambda _of: None,
        updates=SimpleNamespace(store=SimpleNamespace(load_decision_observation=issued)),
    )
    state.risk = lambda body=readback, held=positions: date_risk(
        tmp_path, manifest, updates, body, held
    )
    host = SimpleNamespace(
        workspace_session=SimpleNamespace(workspace=tmp_path),
        manifests=SimpleNamespace(current=manifest),
        research_updates=updates,
        _advancement_readback=lambda task, **_: state.update[str(task)],
        application=None,
    )
    state.host, state.update = host, {TASK: readback}
    asked = Request(operation="BOOK_RISK", task_id=UUID(TASK))
    state.ask = lambda: tool_calls.route(WorkspaceOperationCall(host, asked, "HUMAN"))
    state.parts = lambda: context.dated_risk(tmp_path, manifest, updates, readback, positions)
    data_history.open_history("committee", "committee", tmp_path)
    try:
        _registered(listings)
        yield state
    finally:
        data_history.close_history()


def test_each_saved_books_listing_axis_keeps_its_own_sector_labels(tmp_path, monkeypatch, request):
    """A wider or differently ordered book never borrows another book's cached label axis."""
    from alphalattice.capabilities.quant.sector_history import SectorHistory
    from alphalattice.control.product_host.research_authoring import execution

    context.configure_projection_memos(capacity=1)
    request.addfinalizer(context.configure_projection_memos)
    body = {
        "portfolio_source": {
            "input_binding_hash": fixture_digest(uuid4().hex),
            "panel_snapshot_hash": fixture_digest("saved book panel"),
            "universe_revision": fixture_digest("saved book universe"),
        },
        "position": {"session": "2024-01-03"},
    }
    history = SectorHistory(
        fixture_digest("saved book sector history"), {"one": "Technology", "two": "Energy"}
    )
    monkeypatch.setattr(context, "factor_input_paths", lambda *_: (tmp_path, tmp_path))
    monkeypatch.setattr(
        context.MarketDataRepository,
        "load_universe_manifest_revision",
        lambda *_: SimpleNamespace(profile=SimpleNamespace(market_profile_id="fixture")),
    )
    monkeypatch.setattr(
        context.ArtifactResolver,
        "load_feature_panel_manifest",
        lambda *_: {
            "safe_summary": {
                "lineage": {"manifest_revision": fixture_digest("saved book universe")}
            }
        },
    )
    monkeypatch.setattr(
        execution,
        "panel_sector_labels",
        lambda _store, _manifest, _panel, listings: (history.subset(listings), None),
    )
    unavailable: set[Path] = set()

    def verify_bundle(workspace, *_args):
        if workspace in unavailable:
            raise OSError("bundle unavailable")

    monkeypatch.setattr(context, "read_factor_bundle", verify_bundle, raising=False)
    for axis in (["one"], ["one", "two"], ["two", "one"], ["one"]):
        body["portfolio_source"]["ordered_listing_ids"] = axis
        labels = context.book_sectors(tmp_path, body)["by_listing"]
        assert labels == {key: history.current[key] for key in axis}
        assert list(labels) == axis
        assert len(context._SECTOR_CACHE) == 1

    # A warm result cannot hide a missing or corrupt bundle, here or in another workspace.
    unavailable.update((tmp_path / "other", tmp_path))
    for workspace in unavailable:
        assert context.book_sectors(workspace, body)["status"] == "UNAVAILABLE"

    # A collision in the index is not a collision in the full canonical key.
    unavailable.clear()
    monkeypatch.setattr(context, "change_xxh3_128_hex", lambda _data: "0" * 32)
    for axis in (["one"], ["two"]):
        body["portfolio_source"]["ordered_listing_ids"] = axis
        assert context.book_sectors(tmp_path, body)["by_listing"] == {
            key: history.current[key] for key in axis
        }
    body["position"]["session"] = 1
    assert context.book_sectors(tmp_path, body)["status"] == "BOOK_EXECUTION"
    body["position"]["session"] = "1"
    with pytest.raises(ValueError, match="Invalid isoformat"):
        context.book_sectors(tmp_path, body)


@pytest.mark.parametrize("last_eligible", (False, True), ids=("all-excluded", "one-scored"))
def test_ineligible_pending_scores_are_excluded_from_materials_and_update_readback(
    readback: dict[str, Any], risk_source: Any, last_eligible: bool
) -> None:
    """Unscored and ineligible names remain readable without entering score arithmetic."""
    value = PortfolioUpdatePublication.model_validate(readback["publication"])
    proposal = value.pending_proposal
    assert proposal is not None
    part = proposal.input
    names = [row["listing_id"] for row in committee.holdings(readback)[:3]]
    scores, eligible, weights = (
        list(part.scores),
        list(part.decision_eligible),
        list(proposal.estimated_weights),
    )
    for listing, score, allowed in zip(
        names, (None, 8.0, -0.25), (False, False, last_eligible), strict=True
    ):
        i = part.ordered_listing_ids.index(listing)
        scores[i], eligible[i], weights[i] = score, allowed, 0.0
    prepared = type(part).create(
        **{k: v for k, v in part if k not in {"content_hash", "scores", "decision_eligible"}},
        scores=tuple(scores),
        decision_eligible=tuple(eligible),
    )
    pending = type(proposal).create(
        **{
            k: v
            for k, v in proposal
            if k not in {"content_hash", "input", "estimated_weights", "estimated_weight_changes"}
        },
        input=prepared,
        estimated_weights=tuple(weights),
        estimated_weight_changes=tuple(
            a - b for a, b in zip(weights, proposal.close_weights, strict=True)
        ),
    )
    published = type(value).create(
        **{k: v for k, v in value if k not in {"content_hash", "pending_proposal"}},
        pending_proposal=pending,
    )
    answer = {**readback, "publication": published.model_dump(mode="json")}
    answer["date_risk"] = risk_source.risk(answer, portfolio_update_positions(published))
    assert answer["date_risk"]["risk_status"] == "EVALUATED"
    held = committee.holdings(answer)  # Component floor alias; its literal output is registered.
    rows = {row["listing_id"]: row for row in held}
    assert [rows[k]["scores"] for k in names] == [{}, {}, {"C1": -0.25} if last_eligible else {}]
    facts = committee.facts(answer, EVIDENCE, held)
    clean = [f["text"] for f in facts if f["question"] == "ALPHA.clean"]
    excluded = clean[0].rsplit(": ", 1)[1].removesuffix(".").split(", ")
    assert {rows[k]["alias"] for k in names[:2]}.issubset(excluded)
    spread = [f for f in facts if f["question"] == "ALPHA.cost"]
    assert len(spread) == 1
    if last_eligible:
        assert spread[0]["source"] == "publication"
        assert float(spread[0]["text"].split("score spread ")[1].split()[0]) == 0.0
    else:
        assert rows[names[2]]["alias"] in excluded
        assert spread[0]["state"] == "UNAVAILABLE"


def test_a_dates_risk_stands_at_its_formation_or_dated_at_the_surfaces_next_session(
    risk_source: Any,
    readback: dict[str, Any],
    request,
) -> None:
    """Dated Risk carries the issued prices and recipe. Without those prices it stands at the
    session after the surface ends."""
    s = risk_source
    context.configure_projection_memos(capacity=1)
    request.addfinalizer(context.configure_projection_memos)
    inside = s.risk()
    assert inside["risk_as_of"] == s.days[s.k].isoformat()
    assert inside["sessions_before_the_positions"] == 1 and inside["covered_weight"] == 1.0
    assert inside["systematic_share"] + inside["specific_share"] == pytest.approx(1.0)
    held = {row["listing_id"]: row for row in committee.holdings(readback)}
    for row in inside["top_contributors"]:
        assert (row["alias"], row["name"]) == (
            held[row["listing_id"]]["alias"],
            held[row["listing_id"]]["name"],
        )
    # Listing names are presentation inputs even when the publication hash is unchanged.
    renamed = {**readback, "listing_labels": dict(readback["listing_labels"])}
    listing = inside["top_contributors"][0]["listing_id"]
    renamed["listing_labels"][listing] = "Renamed listing"
    changed = s.risk(renamed)
    assert next(
        row["name"] for row in changed["top_contributors"] if row["listing_id"] == listing
    ) == ("Renamed listing")
    assert s.risk() == inside
    request.getfixturevalue("monkeypatch").setattr(
        context, "change_xxh3_128_hex", lambda _data: "0" * 32
    )
    assert s.risk(renamed) == changed and s.risk() == inside
    s.sessions = s.days[: s.k - 2]
    carried = s.risk()
    assert {**carried, "source_hash": None} == {**inside, "source_hash": None}
    assert s.risk() == carried
    assert len(context._DATE_RISK) == 1
    s.sessions = s.days
    assert s.risk() == inside
    s.sessions = s.days[: s.k - 2]
    largest = int(np.argmax(np.abs(s.positions.weights)))
    s.table[s.k - 1, largest] += 0.1
    assert s.risk() == carried, "a correction outside the issued snapshot cannot change its Risk"
    s.issued_table[s.k - 1, largest] = s.table[s.k - 1, largest]
    corrected = s.risk()
    assert corrected["source_hash"] != carried["source_hash"]
    assert corrected["volatility_per_session"] != carried["volatility_per_session"]
    recipe = decomposition.INSTALLED_RISK_DECOMPOSITION_RECIPE.model_dump(exclude={"recipe_hash"})
    recipe["conditional_volatility_decay"] = 0.9
    request.getfixturevalue("monkeypatch").setattr(
        decomposition,
        "INSTALLED_RISK_DECOMPOSITION_RECIPE",
        decomposition.RiskDecompositionRecipe(**recipe, recipe_hash=canonical_hash(recipe)),
    )
    revised = s.risk()
    assert revised["source_hash"] == corrected["source_hash"]
    assert revised["volatility_per_session"] != corrected["volatility_per_session"]
    # The report falls back to the earlier surface if its issued observations cannot be read.
    s.market_available = False
    unknown = s.risk()
    assert unknown["risk_as_of"] == s.days[s.k - 2].isoformat()
    s.market_available, s.bars = True, set()
    stale = s.risk()
    assert stale["risk_as_of"] == s.days[s.k - 2].isoformat()
    assert stale["sessions_before_the_positions"] == 3
    # the day the book was chosen on stays its own, with the moment its record gives that day
    chosen, publication = s.days[s.k], readback["publication"]["content_hash"]
    lived = {"publication": publication, "day": chosen.isoformat(), "at": 5}
    patch = request.getfixturevalue("monkeypatch").setattr
    patch(context, "read_forward_record", lambda: {"records": [{"days": [lived]}]})
    patch(context, "lived_days", lambda _own: {chosen: 5})
    plan = {"data_plan": {"binding": {"feature_catalog_hash": "made with"}}}
    made = SimpleNamespace(input=SimpleNamespace(payload={"plan": plan}))
    registry = SimpleNamespace(task={TASK: made}.get)
    s.host.research_updates.publication_task = {publication: TASK}.get
    s.host.research_updates.session = SimpleNamespace(task_control_registry=registry)
    book = context.book_day(s.host, UUID(TASK))
    assert (book.formation, book.decided) == (s.days[s.k - 2], chosen)
    assert (book.known_us, book.factors) == (5, "made with")


@pytest.mark.proves("product_host.a_days_risk_is_derived_once_while_its_market_data_stands")
def test_a_dates_risk_derives_its_returns_only_where_what_they_follow_from_moved(
    risk_source: Any, request: pytest.FixtureRequest
) -> None:
    """An answer once worked out is given again with no return derived, a listing without bars among
    them or not. Whatever its returns follow from derives them anew as it moves, and the answer is
    the one a Host that holds none gives."""
    s, held = risk_source, risk_source.listings
    request.addfinalizer(context.configure_projection_memos)

    def press() -> tuple[dict[str, Any], int]:
        before = s.derived
        return s.risk(), s.derived - before

    s.sessions = s.days[: s.k - 2]
    first, derived = press()
    assert (first["risk_status"], derived) == ("EVALUATED", len(held))
    split = CorporateActionEvent(held[1], "fixture", s.days[s.k - 1], "SPLIT", 2.0)
    moves = {
        "a different issued bar": lambda: s.issued_table.__setitem__((s.k - 1, 0), 0.05),
        "a new action": lambda: s.actions.update({held[1]: (split,)}),
        "a listing without any": lambda: setattr(s, "bars", s.bars - {held[2]}),
        "a new symbol": lambda: s.symbols.update({held[3]: "NEW"}),
        "another day": lambda: setattr(s, "sessions", s.days[: s.k - 3]),
        "another list": lambda: setattr(s.epoch, "ordered_listing_ids", held[:-1]),
        "another universe": lambda: setattr(s.epoch, "universe_manifest_revision", "other"),
    }
    for moved, move in moves.items():
        assert press()[1] == 0, f"before {moved}"
        move()
        answer, derived = press()
        assert derived == len(s.epoch.ordered_listing_ids), moved
        assert press() == (answer, 0), moved
        context.configure_projection_memos()
        assert press() == (answer, derived), moved


@pytest.mark.proves("product_host.a_days_risk_is_derived_once_while_its_market_data_stands")
def test_a_files_day_is_weighed_again_once_its_returns_are_read_on_another_basis(
    risk_source: Any,
    readback: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """The day, its moment, its names and its weights stand while the workspace's prices turn from
    raw to split-adjusted: a split among them is then not undone, so the returns are others, and
    the answer is the one a Host that holds none gives. While the basis stands, no model is made."""
    s, held = risk_source, risk_source.listings
    request.addfinalizer(context.configure_projection_memos)
    day = s.positions.schedule.formation_session
    known = int(datetime(day.year, day.month, day.day, 23, tzinfo=UTC).timestamp()) * 1_000_000
    body = json.loads(json.dumps(readback, default=str))
    body["publication"]["pending_proposal"]["input"] |= {"kind": "FileDayAnswer", "known_us": known}
    body["source_authority_hash"] = None  # a file's book was trained on none
    paths = np.cumprod(1.0 + s.table, axis=0)
    split, largest = s.k - 40, int(np.argmax(s.positions.weights))
    paths[split:, largest] /= 2.0
    rows, columns = (at.ravel() for at in np.indices(paths.shape))
    actions = dict.fromkeys(held, ())
    actions[held[largest]] = (
        CorporateActionEvent(held[largest], "fixture", s.days[split], "SPLIT", 2.0),
    )
    market = MarketAt(
        dict(zip(held, held, strict=True)),
        np.asarray(s.days, dtype="datetime64[D]")[rows],
        columns,
        paths.ravel(),
        actions,
    )
    profile = SimpleNamespace(daily_price_basis="raw")
    listed = SimpleNamespace(profile=profile, revision_sha256=fixture_digest("committee list"))
    holds = SimpleNamespace(
        path=tmp_path, current_quality_filtered_research_manifest=lambda **_: listed
    )
    kept = (context.named_map(), context.sector_history())
    for owner, name, answer in (
        (context, "MarketDataRepository", holds),
        (context, "sessions_held", (s.days[0], s.days[-1])),
        (context, "listed", {day: held}),
        (context, "workspace_manifest", listed),
        (context, "sectors_of", kept),
        (strategy_days, "MarketDataRepository", holds),
        (strategy_days, "workspace_manifest", listed),
        (strategy_days, "markets_at", (market,)),
    ):
        monkeypatch.setattr(owner, name, lambda *_, answer=answer, **__: answer)
    made, day_risks = [], context.risk_desk.day_risks
    monkeypatch.setattr(
        context.risk_desk, "day_risks", lambda *of: made.append(of) or day_risks(*of)
    )
    manifest: Any = SimpleNamespace(
        strategy_artifacts=(), research_strategies=None, decision_updates=None
    )
    monkeypatch.setattr(  # one installed beside the file: its Risk is another book's
        context, "installed_authority", lambda *_: pytest.fail("the file's own list comes first")
    )

    def press() -> tuple[Any, int]:
        before = len(made)
        told = context.dated_risk(tmp_path, manifest, s.host.research_updates, body, s.positions)
        return told, len(made) - before

    raw, models = press()
    assert (len(raw.shares), models) == (np.count_nonzero(s.positions.weights), 1)
    assert press() == (raw, 0)
    profile.daily_price_basis = "split_adjusted"
    adjusted, models = press()
    assert models == 1 and adjusted.volatility > raw.volatility
    weights, *others = ({v: w for v, (w, _) in one.shares.items()} for one in (raw, adjusted))
    assert others == [weights] and adjusted.shares != raw.shares
    assert press() == (adjusted, 0)
    context.configure_projection_memos()
    assert press() == (adjusted, 1)


def test_a_name_without_later_returns_is_uncovered_and_left_out(risk_source: Any) -> None:
    """A held name without later returns is left uncovered, never guessed, and the committee, the
    day's companies and the risk command all answer from that one reading."""
    s = risk_source
    weights = dict(zip(s.listings, s.positions.weights, strict=True))
    largest = max(weights, key=lambda v: abs(weights[v]))
    s.sessions, s.bars = s.days[: s.k - 2], s.bars - {largest}
    risk, asked = s.risk(), s.ask()
    total = sum(abs(w) for w in weights.values())
    assert risk["covered_weight"] == pytest.approx(1 - abs(weights[largest]) / total)
    assert largest not in [row["listing_id"] for row in risk["top_contributors"]]
    same = ("risk_as_of", "volatility_annualized", "covered_weight")
    assert {name: asked[name] for name in same} == {name: risk[name] for name in same}
    assert asked["shared_share"] == risk["systematic_share"]
    told = ("listing_id", "name", "weight", "share")
    assert [[row[k] for k in told] for row in asked["holdings"][:5]] == [
        [row[k] for k in told] for row in risk["top_contributors"]
    ]
    assert sum(row["share"] for row in asked["sectors"]) == pytest.approx(1.0)
    assert [row["part"] for row in asked["not_held"]] == [
        *("beside_index", "groups", "past_falls", "tilts", "model_record")
    ]
    parts, named = s.parts(), {row["listing_id"]: row for row in risk["top_contributors"]}
    figures = ("volatility_per_session", "volatility_annualized", "systematic_share")
    assert [risk[key] for key in figures] == [parts.volatility, parts.annualized, parts.systematic]
    assert (parts.as_of.isoformat(), largest in parts.shares) == (risk["risk_as_of"], False)
    assert {v: parts.shares[v] for v in named} == {
        v: (row["weight"], row["share"]) for v, row in named.items()
    }
    assert sum(share for _, share in parts.shares.values()) == pytest.approx(1.0)
    s.bars = {v for v in weights if not weights[v]}
    assert s.risk() == {
        "risk_status": "NOT_EVALUATED",
        "reason": "risk_research.positions_outside_the_risk_axis",
        "covered_weight": 0.0,
    }
    assert s.parts() == s.risk()["reason"]
    refused = s.ask()
    assert (refused["status"], refused["failure_code"]) == (
        "REFUSED",
        "risk_research.positions_outside_the_risk_axis",
    )
    s.update[TASK] = {"status": "RUNNING"}
    assert s.ask()["failure_code"] == "risk_research.positions_not_published"


def _held(store: GoalStore, roads: Any, workspace: Path, goal: Any, task: str) -> Any:
    """What the goal owner still holds back of this goal's completion."""
    app = GoalApplication(
        store,
        lambda: NOW,
        lambda *_: {},
        lambda _: NOW,
        {}.get,
        workspace=workspace,
        roads=lambda: roads,
    )
    return app._review_completion_hold(goal, task)


def _trial_floor_inputs() -> tuple[dict[str, Any], dict[str, Any]]:
    """A publication and holdings projection for the trial floor."""
    return (
        {
            "task_id": TASK,
            "review_selector": {"tryout_ranking_hash": fixture_digest("rank")},
            "goal_id": str(UUID(int=7)),
            "formation_date": "2026-09-30",
            "holdings": [{"listing_id": "XNAS:A", "label": "A", "weight": 0.2}],
        },
        {
            "analysis_publication_hash": fixture_digest("analysis"),
            "coverage": "Review scope: one holding. Not reviewed: B, C.",
            "read": "This trial read one price.",
            "findings": [],
        },
    )


def _floor(
    tmp_path: Path,
    readback: dict[str, Any],
    *,
    host: str = "claude-code",
    one_pass: bool = False,
    workspace: str = "workspace",
) -> tuple[GoalStore, list[datetime]]:
    """A floor opened in a research goal's ledger, the clock the test moves."""
    now = [NOW]
    app = GoalApplication(
        goal_store(tmp_path, workspace),
        lambda: now[0],
        lambda *_: {},
        lambda _: now[0],
        {}.get,
        workspace=tmp_path,
        tryout=one_pass,
    )
    declaration = {
        "title": "Positions",
        "objective": "Positions for a date, argued.",
        "kind": "TRYOUT" if one_pass else "RESEARCH",
        "criteria": [{"criterion_id": "positions", "text": "The positions stand, argued."}],
    }
    with patch.object(composition, "uuid7", lambda: str(UUID(int=7))):  # the Host's id, read as 7
        app.operate(
            Request(
                operation="GOAL_OPEN",
                goal_declaration=declaration,
                change_reason="The person's sentence",
            ),
            "EXTERNAL_AUTOMATION",
        )
    material = _trial_floor_inputs() if one_pass else (readback, EVIDENCE)
    opened = [
        committee.open_floor(
            app.store,
            UUID(int=7),
            *material,
            session=(host, "s-1"),
            now=NOW,
            one_pass=one_pass,
        )
        for _ in range(2)  # one floor per update
    ]
    assert opened[0] == opened[1]
    if not one_pass:
        assert opened[0].opened["tension_points"][-1]["kind"] == "EVIDENCE_GAP"
    return app.store, now


def _say(
    store: GoalStore, now: list[datetime], role: str, kind: str, key: str = "", **fields: Any
) -> str:
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    text = fields.pop("text", f"{role} on H1.")
    message = CommitteeMessage(kind=kind, text=text, **fields)
    # An objection comes with its reason for the person, as a member's route asks.
    reasons = dict.fromkeys(committee._unexplained(floor, role, message), "Its debt falls due")
    message = message.model_copy(update={"lines": reasons | message.lines})
    return committee.submit(
        store,
        TASK,
        (role, key or floor.key(role)),
        message,
        now[0],
        provenance=RequestProvenance(session="s-1" if role == "PM" else f"child-{role.lower()}"),
    )


@pytest.mark.proves("product_host.a_committee_open_at_the_upgrade_goes_on")
def test_a_floor_open_at_the_upgrade_goes_on_with_its_members_keys(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """An earlier release opened the floor and briefed its members. After the move each speaks with
    the key it has, on the same update, after what was said before."""
    with data_history.own_root(tmp_path / "the data of before"):
        store, now = _floor(tmp_path / "before", readback)
        _say(store, now, "ALPHA", "STANCE")
        floor, head = committee.floor_of(store, TASK), store.head(UUID(int=7))
        assert floor is not None and head is not None
        keys = {role: floor.key(role) for role in ("RISK", "PM")}
        entries, placed = store.attributed(UUID(int=7)), store.committee(TASK)
        assert placed is not None
    workspace = tmp_path / "after"
    goal_store(workspace / "artifacts", "workspace")
    old = OldGoals(workspace / "artifacts")
    old.revise(head)
    old.enter(UUID(int=7), *entries)
    old.place(TASK, placed)

    after = on_the_log(workspace, "workspace")
    for role, key in keys.items():
        _say(after, now, role, "STANCE", key)

    went_on = committee.floor_of(after, TASK)
    assert went_on is not None and went_on.opened == floor.opened
    assert [m["role"] for m in went_on.messages] == ["ALPHA", "RISK", "PM"]


@pytest.mark.proves("product_host.a_committee_restored_without_its_keys_ends_by_name")
def test_a_floor_restored_without_its_keys_is_read_and_takes_no_message(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """No backup has the seed. What was said is still read, a member with its old key is refused by
    name, opening the floor again makes no other seed, and it closes at its own time."""
    store, now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    key = floor.key("RISK")
    _say(store, now, "ALPHA", "STANCE")
    root = data_history.data_root()
    private_store.forget(root, "workspace")
    restored = goal_store(tmp_path, "workspace")

    with pytest.raises(ValueError, match=r"^committee\.restored_without_keys$"):
        _say(restored, now, "RISK", "STANCE", key)
    committee.open_floor(
        restored, UUID(int=7), readback, EVIDENCE, session=("claude-code", "s-1"), now=now[0]
    )

    assert private_store.kept(root, "workspace", private_store.SEED, TASK) is None
    kept = committee.floor_of(restored, TASK)
    assert kept is not None and [m["role"] for m in kept.messages] == ["ALPHA"]
    now[0] = datetime.fromisoformat(kept.opened["closes_at"])
    assert _read(restored, now, None, 0)["stage"] == "CLOSED"


def _operate_as(
    store: GoalStore, now: list[datetime], role: str, kind: str, text: str, **said: Any
) -> dict[str, Any]:
    """What the Host answers a member's own message, sent as its key and session send it."""
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    return committee.operate(
        store,
        Request(
            operation="COMMITTEE_SUBMIT",
            update_task_id=UUID(TASK),
            committee_role=role,
            committee_key=floor.key(role),
            committee_message=CommitteeMessage(kind=kind, text=text, **said),
        ),
        now[0],
        provenance=RequestProvenance(session="s-1" if role == "PM" else f"child-{role.lower()}"),
        dated=lambda: None,
        file_floor=lambda: None,
    )


@pytest.mark.proves("product_host.a_floor_asks_about_each_exception_of_its_book")
@pytest.mark.parametrize(
    ("ranks", "top_k", "turnover", "found"),
    [
        ({"a": 1, "b": 3}, 2, 0.1, {"KEPT_BY_RULE": ["H2"]}),  # past the top, and still held
        ({"a": 1, "b": 2}, 2, 0.1, {"LARGEST_POSITION": ["H1", "H2", "H3", "H4", "H5"]}),
        ({"a": 1, "f": 9}, 2, 0.1, {"LARGEST_POSITION": ["H1", "H2", "H3", "H4", "H5"]}),
        ({"a": 1}, 2, 0.1, {"KEPT_BY_RULE": ["H2"]}),  # it has no score at all
        ({"a": 1, "b": 3}, 0, 0.1, {"LARGEST_POSITION": ["H1", "H2", "H3", "H4", "H5"]}),
        ({"a": 1, "b": 3}, 2, 0.3, {"TURNOVER_ABOVE_MEDIAN": ["H1"], "KEPT_BY_RULE": ["H2"]}),
    ],
    ids=["kept", "in-the-top", "sixth-largest", "no-score", "a-files-book", "turnover-too"],
)
def test_a_floor_asks_about_each_exception_of_its_book(ranks, top_k, turnover, found) -> None:
    """Its large changes and each of the five largest names held past the top of the ranking;
    a book with neither, or a strategy file's own, is asked about its largest."""
    held = [{"alias": f"H{n}", "listing_id": name} for n, name in enumerate("abcdef", 1)]
    mine = {"a", *ranks, *(["b"] if "f" not in ranks else [])}
    book = {
        "settled": [0.1, 0.2, 0.3],
        "turnover": turnover,
        "recipe": SimpleNamespace(top_k=top_k),
        "components": [{"rank": ranks, "mine": mine}],
    }
    points = committee_materials._outliers(held, ["H1"], book)
    assert {kind: names for kind, _, _, names in points} == found


def test_a_populated_floor_bounds_stances_and_discloses_every_other_point(tmp_path, readback):
    """A ranked agenda bounds judgments without hiding any exception or preventing PM discussion."""
    store, now = _floor(tmp_path, readback)
    task = str(UUID(int=12))
    names = list(readback["listing_labels"].values())
    evidence = {
        "evidence_as_of": "2026-09-09",
        "issuer_rows": [
            {"entity_id": name, "tickers": [name], "adverse_issue_count": 1} for name in names
        ],
        # Each holding's HIGH negative: a below-line one still reaches the report (#7).
        "issue_cards": [
            {"issue_handle": f"ISSUE-{n}", "affected_entities": [name], "severity_if_true": "HIGH"}
            | {"cro_inference": f"{name} may default."}
            for n, name in enumerate(names)
        ],
    }
    floor = committee.open_floor(
        store,
        UUID(int=7),
        readback | {"task_id": task},
        evidence,
        session=("claude-code", "s-1"),
        now=now[0],
    )
    assert len(floor.opened["tension_points"]) > 12
    # The PM's open as the CLI prints it (`compact_display`): every point and fact whole, past
    # the eight a list's preview keeps.
    opened = committee.operate(
        store,
        Request(operation="COMMITTEE_OPEN", update_task_id=UUID(task)),
        now[0],
        provenance=RequestProvenance(vendor="claude-code", session="s-1", goal_id=str(UUID(int=7))),
        dated=lambda: (readback | {"task_id": task}, evidence),
        file_floor=lambda: None,
    )
    printed = compact_display(opened)["data"]
    assert len(opened["points"]) == len(floor.opened["tension_points"])
    assert printed["points"] == opened["points"] and printed["facts"] == opened["facts"]
    view = committee.state(floor, "ALPHA", 0, now[0])
    agenda = view["agenda"]
    assert len(agenda["aliases"]) == 12
    assert len(view["tension_points"]) == len(agenda["aliases"]) + agenda["below_count"]
    first, second = next(
        (a, b) for i, a in enumerate(agenda["below"]) for b in agenda["below"][i + 1 :] if a > b
    )
    message = {
        "kind": "STANCE",
        "text": "H1 has a recorded exception.",
        # A holding's own objection is kept beside the agenda (the second fresh-folder run).
        "positions": {a: "OBJECT" for a in [*agenda["aliases"], first, "H1"]},
        "targets": [agenda["aliases"][0], first],
        "lines": {h["alias"]: "Its debt falls due" for h in floor.opened["holdings"]},
    }
    request = Request(
        operation="COMMITTEE_SUBMIT",
        update_task_id=UUID(task),
        committee_role="ALPHA",
        committee_key=floor.key("ALPHA"),
        committee_message=message,
    )

    def send(given):
        return committee.operate(
            store,
            given,
            now[0],
            provenance=RequestProvenance(
                session="s-1" if given.committee_role == "PM" else "child-alpha"
            ),
            dated=lambda: None,
            file_floor=lambda: None,
        )

    for fields in (
        {"targets": [first]},
        {"text": f"Discuss {first}."},
        {"positions": {floor.opened["facts"][0]["alias"]: "OBJECT"}},
    ):
        given = replace(
            request,
            committee_message=CommitteeMessage(
                kind="STANCE",
                text=fields.get("text", "Discuss this exception."),
                **{k: v for k, v in fields.items() if k != "text"},
            ),
        )
        refused = send(given)
        assert refused["failure_code"] == "committee.message_refused:AGENDA"
        if "positions" in fields:
            assert "committee_message.positions" in refused["detail"]
            assert refused["detail"].startswith("Use agenda point aliases"), "a fact is no point"
            assert all(
                example in refused["detail"] for example in ("T<number>", "H<number>", "S<number>")
            )
        if "text" in fields:  # nothing the Host can correct, so it names the points (0.2.1)
            assert refused["author_revision_fields"] == ["committee_message.text"]
            assert set(refused["next_requests"]) == {"floor", "schema"}, refused
            assert refused["agenda_points"] == agenda["aliases"]
            # The refusal names the point off the agenda, so its author changes that key alone.
            assert refused["off_agenda"] == [first] and f"names {first}," in refused["detail"]
            # It says what the agenda holds, so the resend needs no read of the floor.
            assert f"it holds {', '.join(agenda['aliases'])}." in refused["detail"]
        else:  # a target or a fact-keyed position the Host drops: the message, ready to send
            assert refused["next_requests"]["corrected"]["committee_message"]["text"]
    # regression (a fresh-folder first use): a point typed by its kind, or a holding by its name,
    # is offered the same message with their aliases, not a bare TARGET refusal.
    point, holding = floor.opened["tension_points"][0], floor.opened["holdings"][0]
    typed = CommitteeMessage(
        kind="STANCE", text="H1.", positions={point["kind"]: "OBJECT"}, targets=[holding["name"]]
    )
    refused = send(replace(request, committee_message=typed))
    assert refused["failure_code"] == "committee.message_refused:TARGET"
    fixed = refused["next_requests"]["corrected"]["committee_message"]
    kinds = [p["alias"] for p in floor.opened["tension_points"] if p["kind"] == point["kind"]]
    assert fixed["positions"] == dict.fromkeys(kinds, "OBJECT")
    assert fixed["targets"] == [holding["alias"]] and fixed["text"] == typed.text
    roled = CommitteeMessage(kind="STANCE", text="H1.", targets=["CRO"])  # a role is no target
    roled_fix = send(replace(request, committee_message=roled))["next_requests"]["corrected"]
    assert roled_fix["committee_message"]["targets"] == []
    refused = send(request)
    assert refused["failure_code"] == "committee.message_refused:AGENDA"
    assert refused["agenda_size"] == 12
    off = refused["off_agenda"]
    assert off and not set(off) & set(agenda["aliases"]) and ", ".join(off) in refused["detail"]
    corrected = Request(**refused["next_requests"]["corrected"])
    assert set(corrected.committee_message.positions) == {*agenda["aliases"], "H1"}
    assert corrected.committee_message.targets == (agenda["aliases"][0],)
    assert corrected.committee_message.text == message["text"]
    assert send(corrected)["status"] == "COMMITTEE_MESSAGE_ACCEPTED"
    pm = replace(corrected, committee_role="PM", committee_key=floor.key("PM"))
    assert send(pm)["status"] == "COMMITTEE_MESSAGE_ACCEPTED"  # the reveal waits for the PM
    now[0] += timedelta(minutes=11)
    assert send(corrected)["status"] == "COMMITTEE_MESSAGE_ACCEPTED"

    def message_request(role, **fields):
        return replace(
            request,
            committee_role=role,
            committee_key=floor.key(role),
            committee_message=CommitteeMessage(text="Discuss this exception.", **fields),
        )

    for kind, fields in (
        ("CHALLENGE", {}),
        ("REPLY", {"reply_to": "M1"}),
        ("VERDICT", {"outcome": "PROCEED"}),
    ):
        role = "PM" if kind == "VERDICT" else "ALPHA"
        for names in ({"targets": [first]}, {"positions": {first: "OBJECT"}}):
            assert send(message_request(role, kind=kind, **fields, **names))["failure_code"] == (
                "committee.message_refused:AGENDA"
            )
    challenge = message_request("ALPHA", kind="CHALLENGE", targets=[agenda["aliases"][0]])
    assert send(challenge)["status"] == "COMMITTEE_MESSAGE_ACCEPTED"
    for kind, fields in (
        ("RULING", {"reply_to": "M3", "outcome": "FOR_THE_PERSON"}),
        ("PERSON_ANSWER", {"reply_to": "M4"}),
    ):
        refused = send(message_request("PM", kind=kind, targets=[first], **fields))
        assert refused["failure_code"] == "committee.message_refused:AGENDA"
        if kind == "RULING":
            assert send(message_request("PM", kind=kind, **fields))["status"] == (
                "COMMITTEE_MESSAGE_ACCEPTED"
            )
    targets_only = message_request("PM", kind="REPLY", reply_to="M1", targets=[first])
    assert send(targets_only)["failure_code"] == "committee.message_refused:AGENDA"
    multiple = message_request(
        "PM", kind="REPLY", reply_to="M1", positions={second: "OBJECT", first: "SUPPORT"}
    )
    corrected_raise = Request(**send(multiple)["next_requests"]["corrected"])
    assert corrected_raise.committee_message.positions == {first: "SUPPORT"}
    assert send(corrected_raise)["status"] == "COMMITTEE_MESSAGE_ACCEPTED"
    raising = message_request(
        "PM", kind="REPLY", reply_to="M1", positions={second: "OBJECT"}, lines=message["lines"]
    )
    assert send(raising)["status"] == "COMMITTEE_MESSAGE_ACCEPTED"
    floor = committee.floor_of(store, task)
    raised = committee.state(floor, None, 0, now[0])
    assert raised["agenda"]["raised"] == [first, second]
    assert next(p for p in raised["tension_points"] if p["alias"] == first)["state"] == "OPEN"
    now[0] += timedelta(minutes=40)
    rows = committee.commentary(floor, now[0])
    disclosure = next(r for r in rows if "agenda" in r)
    assert disclosure["agenda"] == committee.state(floor, None, 0, now[0])["agenda"]
    assert {r["point"] for r in rows if "point" in r} == {
        p["alias"] for p in view["tension_points"]
    }
    adverse = [p for p in view["tension_points"] if p["kind"] == "HELD_WITH_ADVERSE_EVIDENCE"]
    below = {t for p in adverse if p["alias"] in agenda["below"] for t in p["targets"]}
    found = [r for r in rows if "finding_holdings" in r]
    assert {h for r in found for h in r["finding_holdings"]} == below and found[0]["text"]


def test_a_small_floor_and_its_report_stay_exact_under_the_agenda_rule(
    tmp_path, readback, monkeypatch
):
    """A small floor stays exact while declared agenda changes bind bounded floors."""
    store, now = _floor(tmp_path, readback)
    unchanged = committee.floor_of(store, TASK)
    assert "agenda" not in unchanged.opened
    assert (
        "each tension point" in committee.route("ALPHA", unchanged, now[0], workspace=tmp_path)[0]
    )
    other, _ = _floor(tmp_path / "other", readback)
    task = str(UUID(int=13))
    arguments = {"session": ("claude-code", "s-1"), "now": now[0]}
    first = committee.open_floor(
        store, UUID(int=7), readback | {"task_id": task}, EVIDENCE, agenda_limit=12, **arguments
    )
    second = committee.open_floor(
        other, UUID(int=7), readback | {"task_id": task}, EVIDENCE, agenda_limit=24, **arguments
    )
    assert first.opened == second.opened
    at = now[0] + timedelta(minutes=41)
    assert committee.state(first, None, 0, at) == committee.state(second, None, 0, at)
    assert committee.commentary(first, at) == committee.commentary(second, at)
    monkeypatch.setattr(
        committee,
        "held_adv20",
        lambda formation, listings: (formation, dict.fromkeys(listings, 1.0)),
    )
    funded = committee.open_floor(
        store,
        UUID(int=7),
        readback
        | {
            "task_id": str(UUID(int=14)),
            "declared_capital_usd": 1_000_000.0,
            "schedule": {"formation_session": NOW.date().isoformat()},
        },
        EVIDENCE,
        **arguments,
    )
    assert funded.opened["session"] == ["claude-code", "s-1"]
    assert any(
        point["kind"] == "LIQUIDITY_ABOVE_PARTICIPATION"
        for point in funded.opened["tension_points"]
    )
    manifest = ResearchWorkspaceManifest.research_only("synthetic")
    configured = manifest.with_bindings(committee_agenda_limit=12)
    assert configured.manifest_hash == manifest.manifest_hash
    assert (
        configured.with_bindings(committee_agenda_limit=24).manifest_hash
        != configured.manifest_hash
    )
    for invalid in (0, 25, True, 1.5):
        with pytest.raises(ResearchWorkspaceError) as failure:
            manifest.with_bindings(committee_agenda_limit=invalid)
        assert str(failure.value) == "research_workspace.committee_agenda_limit_invalid"
        words = worded_refusal({"failure_code": str(failure.value), "status": "REFUSED"})
        assert words["next_action"] == "CORRECT_THE_WORKSPACE_DECLARATION"
        assert all(term in words["detail"] for term in ("committee_agenda_limit", "1", "24"))
    policy = {
        "rule_version": 1,
        "limit": 1,
        "rank_keys": (
            ("affected_holding_weight", "desc"),
            ("adverse_count", "desc"),
            ("original_alias_number", "asc"),
        ),
    }
    points, held = first.opened["tension_points"][:2], first.opened["holdings"]
    before = committee_materials.agenda(points, held, 1)["agenda"]
    monkeypatch.setattr(committee_materials, "AGENDA_RANKING", "Same ordering.")
    after = committee_materials.agenda(points, held, 1)["agenda"]
    assert all(before[key] == value for key, value in policy.items())
    assert before["ranking"] != after["ranking"]
    assert before["rule_hash"] == after["rule_hash"] == canonical_hash(policy)
    assert canonical_hash(policy | {"rule_version": 2}) != before["rule_hash"]
    assert (
        canonical_hash(policy | {"rank_keys": tuple(reversed(policy["rank_keys"]))})
        != before["rule_hash"]
    )


def _read(store: GoalStore, now: list[datetime], role: str | None, seen: int) -> dict[str, Any]:
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    return committee.state(floor, role, seen, now[0])


def _operate(
    store: GoalStore,
    now: list[datetime],
    fields: dict[str, Any],
    file_floor: Callable[[], None] = lambda: None,
) -> dict[str, Any]:
    """One committee request through the Host's operation, from its member's own session."""
    role = fields.get("committee_role")
    session = RequestProvenance(session="s-1" if role == "PM" else f"child-{str(role).lower()}")
    return committee.operate(
        store,
        Request(**fields),
        now[0],
        provenance=session,
        dated=lambda: None,
        file_floor=file_floor,
    )


def _ask(store: GoalStore, now: list[datetime], role: str) -> dict[str, Any]:
    """A member's floor read, with its own key."""
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    read = {"operation": "COMMITTEE_READ", "update_task_id": TASK, "committee_role": role}
    return _operate(store, now, read | {"committee_key": floor.key(role)})


def _follow(
    store: GoalStore,
    now: list[datetime],
    offer: dict[str, Any],
    file_floor: Callable[[], None] = lambda: None,
) -> dict[str, Any]:
    """Send an offered request as it stands, writing only the message text it leaves empty."""
    message = offer["committee_message"]
    written = message | {"text": message["text"] or "As offered."}
    sent = _operate(store, now, offer | {"committee_message": written}, file_floor)
    assert sent["status"] == "COMMITTEE_MESSAGE_ACCEPTED", sent
    return sent


def _stances(store: GoalStore, now: list[datetime]) -> None:
    for role in committee.ROLES:
        _say(store, now, role, "STANCE")


@pytest.mark.proves("product_host.a_refused_floor_message_offers_its_repair")
@pytest.mark.parametrize(
    ("vendor", "language"),
    [
        pytest.param("codex", "en", id="codex-en"),
        pytest.param("codex", "zh", id="codex-zh"),
        pytest.param("claude-code", "en", id="claude-en"),
        pytest.param("claude-code", "zh", id="claude-zh"),
    ],
)
def test_a_refused_floor_message_carries_its_repair(tmp_path, readback, vendor, language):
    """Replay the journey's six refusal shapes with the floor and credentials of a test book."""
    from alphalattice.interface.local_application.answers import answer_problem

    store, now = _floor(tmp_path, readback, host=vendor)
    floor = committee.floor_of(store, TASK)
    assert floor is not None

    def request(role, kind, text, **fields):
        return {
            "operation": "COMMITTEE_SUBMIT",
            "update_task_id": TASK,
            "committee_role": role,
            "committee_key": floor.key(role),
            "committee_message": {"kind": kind, "text": text, **fields},
        }

    def send(document):
        role = document["committee_role"]
        provenance = RequestProvenance(
            vendor=vendor, session="s-1" if role == "PM" else f"child-{role.lower()}"
        )
        return committee.operate(
            store,
            Request(**document),
            now[0],
            provenance=provenance,
            dated=lambda: None,
            file_floor=lambda: None,
        )

    exercised: set[str] = set()

    def refused(document, rule):
        exercised.add(rule)
        with patch.object(committee, "floor_of", wraps=committee.floor_of) as read:
            answer = send(document)
        assert answer["failure_code"] == f"committee.message_refused:{rule}", answer
        read.assert_called_once_with(store, TASK)
        assert answer_problem("COMMITTEE_SUBMIT", answer) is None
        token = cli_contract.ANSWER_LANGUAGE.set(language)
        try:
            detail = cli_contract.envelope(
                operation="COMMITTEE_SUBMIT",
                outcome="REFUSED",
                body=answer,
                elapsed_seconds=0,
            )["detail"]
            if rule in {"REPLY_TO", "SHAPE"} and "corrected" in (
                answer.get("next_templates") or {}
            ):
                assert worded("committee.repair.send") in detail
        finally:
            cli_contract.ANSWER_LANGUAGE.reset(token)
        assert detail is not None
        assert any("一" <= c <= "鿿" for c in detail.split(":")[0]) == (language == "zh")
        return answer, detail

    role = next(
        role
        for role in committee.ROLES
        if any(
            fact["question"] in committee.QUESTIONS.get(role, {}) for fact in floor.opened["facts"]
        )
    )
    aliases = [
        fact["alias"]
        for fact in floor.opened["facts"]
        if fact["question"] in committee.QUESTIONS.get(role, {})
    ]
    stance = request(role, "STANCE", "A reservation.", positions={"H1": "RESERVE"})
    answer, detail = refused(stance, "FACTS")
    assert answer["fact_aliases"] == aliases and "committee_message.text" in detail
    assert "stance" in (answer.get("next_templates") or {})
    offered = answer["next_templates"]["stance"]
    original = Request(**stance).committee_message
    assert original is not None
    assert offered["committee_message"] == original.model_dump(mode="json")
    offered["committee_message"]["text"] += f" {aliases[0]}"
    assert send(offered)["status"] == "COMMITTEE_MESSAGE_ACCEPTED"
    for other in committee.ROLES:
        if other != role:
            _say(store, now, other, "STANCE")

    why = {"lines": {"H1": "Its debt falls due"}}
    challenge = request(
        "CRO", "CHALLENGE", "Look again at H1.", reply_to="M1", targets=["H1"], **why
    )
    answer, detail = refused(challenge, "SHAPE")
    assert "`corrected`" in detail  # its name alone, wherever the reader's own answer holds it
    repair = answer["next_templates"]["corrected"]
    assert repair["committee_message"] == challenge["committee_message"] | {
        "reply_to": None,
        "outcome": None,
        "positions": {},
    }
    challenge_id = send(repair)["message_id"]

    ruling = request(
        "PM",
        "RULING",
        "预期降至6.2%。头寸降至4%。",
        reply_to=challenge_id,
        outcome="ADOPT",
    )
    answer, detail = refused(ruling, "NUMBER")
    assert "6.2%, 4%" in detail and "预期降至" not in detail
    assert "next_templates" not in answer

    ruling["committee_message"].update(reply_to="M1", text="Keep the position at H1.")
    answer, _ = refused(ruling, "REPLY_TO")
    repair = answer["next_templates"]["corrected"]
    assert repair["committee_message"]["reply_to"] == challenge_id
    assert repair["committee_message"]["text"] == ruling["committee_message"]["text"]
    assert send(repair)["status"] == "COMMITTEE_MESSAGE_ACCEPTED"

    for rule, fields in (("SHAPE", {}), ("REPLY_TO", {"reply_to": challenge_id})):
        answer, detail = refused(request("PM", "PERSON_ANSWER", "Proceed.", **fields), rule)
        assert "next_templates" not in answer and "next_requests" not in answer
        assert ("未提供更正" if language == "zh" else "no correction is offered") in detail

    # What stays the author's is named: the challenge, the outcome, then the rule its text breaks.
    unruled = [_say(store, now, role, "CHALLENGE", targets=["H1"]) for role in ("CRO", "RISK")]
    answer, detail = refused(request("PM", "RULING", "Keep H1."), "SHAPE")
    assert "next_templates" not in answer
    assert f"reply_to: {', '.join(unruled)} / outcome: ADOPT, FOR_THE_PERSON, REJECT" in detail
    _say(store, now, "PM", "RULING", reply_to=unruled[0], outcome="ADOPT")
    wrong = request("PM", "RULING", "Keep H1.", reply_to="M1", outcome="PROCEED")
    answer, detail = refused(wrong, "SHAPE")
    assert "next_templates" not in answer
    assert f"reply_to: {unruled[1]} / outcome: ADOPT, FOR_THE_PERSON, REJECT" in detail
    typed = request("PM", "RULING", "头寸降至4%。", reply_to="M1", outcome="ADOPT")
    answer, detail = refused(typed, "REPLY_TO")
    assert "next_templates" not in answer and "NUMBER" in detail
    asked = _say(store, now, "PM", "RULING", reply_to=unruled[1], outcome="FOR_THE_PERSON")
    for rule, fields in (("SHAPE", {}), ("REPLY_TO", {"reply_to": challenge_id})):
        answer, _ = refused(request("PM", "PERSON_ANSWER", "Proceed.", **fields), rule)
        repair = answer["next_templates"]["corrected"]
        assert repair["committee_message"]["reply_to"] == asked
        assert repair["committee_message"]["text"] == "Proceed."
    assert send(repair)["status"] == "COMMITTEE_MESSAGE_ACCEPTED"

    assert {
        rule
        for rule in committee.RULE_WORDS
        if f"committee.{rule.lower()}.detail" in cli_contract.message_catalog.id_only_messages()
    } <= exercised


@pytest.mark.proves("product_host.a_short_line_stays_with_its_first_admitted_stance")
def test_the_stances_stay_blind_until_all_four_are_in(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """requirement (the committee): no member reads another's stance, and no row is filed, before
    every stance is in; then each member's wait wakes on all the others' stances. A stance's short
    line for the person is as blind, and stays as first admitted when the stance is sent again."""
    store, now = _floor(tmp_path, readback)
    _say(store, now, "PM", "STANCE")
    target = _read(store, now, None, 0)["tension_points"][0]["alias"]
    prose = "Keep the 5% cap."
    stance = {"text": prose, "positions": [[target, "SUPPORT"], ["H1", "OBJECT"]]}
    # Its objection says why; a line it need not write is kept as written, its alias marked.
    wrote = {"H1": "Its growth may slow", "H2": "H2 may slow"}
    first = _say(store, now, "ALPHA", "STANCE", **stance, lines=wrote)
    for again in ({"H1": "Another line"}, {}):
        assert _say(store, now, "ALPHA", "STANCE", **stance, lines=again) == first
    alpha = _read(store, now, "ALPHA", 0)
    assert alpha["stage"] == "STANCES" and [m["role"] for m in alpha["messages"]] == ["ALPHA"]
    assert (alpha["messages"][0]["positions"], alpha["messages"][0]["text"]) == (
        {target: "SUPPORT", "H1": "OBJECT"},
        prose,
    )
    assert (alpha["seen"], alpha["for_you"]) == (0, [])  # its own M2 never passes the PM's M1
    person = _read(store, now, None, 0)
    assert (person["message_count"], person["member_count"], person["stances_in"]) == (0, 4, 2)
    assert person["messages"] == [] and person["first_message_at"] is None
    assert person["session"] == ["claude-code", "s-1"]
    assert person["review_selector"] == readback["review_selector"]
    floor = committee.floor_of(store, TASK)
    assert floor is not None and committee.unfiled(floor, now[0]) == []
    for role in ("RISK", "CRO"):
        _say(store, now, role, "STANCE")
    revealed = _read(store, now, "ALPHA", alpha["seen"])
    assert revealed["stage"] == "DEBATE" and revealed["for_you"] == ["M1", "M3", "M4"]
    assert _read(store, now, None, 0)["for_you"] == []
    assert "(N" in revealed["messages"][0]["text"]  # the Host renders H1 with its name
    lines = [m.get("lines") for m in _read(store, now, None, 0)["messages"]]
    marked = {"H1": {"text": wrote["H1"], "flags": []}}
    marked |= {"H2": {"text": wrote["H2"], "flags": ["ALIAS"]}}
    assert lines == [None, marked, None, None]
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    rows = [r for r in committee._suggestions(floor) if "lines" in r[3]]
    assert {r[1]["member"] for r in rows} == {"ALPHA"}
    assert {a: line for r in rows for a, line in r[3]["lines"].items()} == wrote


@pytest.mark.proves("product_host.the_person_is_written_to_in_their_own_language")
@pytest.mark.parametrize(
    ("said", "head", "example"),
    [
        ("告诉我12-17的持仓", "in Chinese, the language they write in.", "新的出口限制"),
        ("Dame las posiciones", 'as data: "Dame las posiciones"', "New export limits"),
        ("My positions", "in English, or in the language of their own", "New export limits"),
        (None, None, "New export limits"),
    ],
    ids=["chinese", "another-language", "english", "nothing-known"],
)
def test_every_author_is_told_the_persons_language_at_its_head(
    tmp_path, readback, monkeypatch, said, head, example
):
    """requirement: each bundle's head and the PM's route name one language, in one line, and the
    ask for short lines says the same."""
    store, now = _floor(tmp_path, readback)
    monkeypatch.setattr(GoalStore, "persons_words", lambda _store, _goal: said)
    provenance = RequestProvenance(vendor="codex", session="s-1", goal_id=str(UUID(int=7)))
    token = REQUEST_PROVENANCE.set(provenance)
    heads, asks = [], []
    try:
        dated = (readback, EVIDENCE)
        members = ((role, dated) for role in committee.ROLES[1:])
        for role, subject in (("ANALYST", None), ("CRO", None), *members):
            _, (part,) = committee.bundle_parts(
                role, subject, store, now[0], str(tmp_path / "b"), workspace=tmp_path, held=True
            )
            lines = compose_bundle(("# Bundle", part), ()).text(BUNDLE_INDEX).splitlines()
            told = [line for line in lines if line.startswith("Write every line the person reads")]
            assert told == ([] if head is None else lines[3:4]), "one line, under the reading rule"
            heads += told
            asks += [line for line in part.current if is_line_ask(line)]
            fields = [line for line in part.current if is_fields_ask(line)]
            assert len(fields) == (subject is None and example != "New export limits")
            *carded, unasked, before = (
                compose_bundle(("# Bundle", *lines), ()).text(BUNDLE_INDEX)
                for lines in part.previous
            )
            # A member's bundle says what its card said until 0.3.4; one of before is kept.
            sent = [line for line in part.current if line in committee.ROUTE_SENT.values()]
            assert len(sent) == len(carded) == (subject is not None)
            assert all("resent as it stands" not in was for was in (*carded, unasked, before))
            assert [line for line in unasked.splitlines() if line in told] == told
            assert "The person reads these" not in unasked + before
            assert ("holding you speak of" in unasked) is (subject is not None)
            assert "Write every line" not in before, "an earlier bundle is read as it was written"
            taken = compose_bundle(("# Bundle", part), ()).previous_indexes
            for was in {*carded, unasked, before} - {"\n".join(lines) + "\n"}:
                assert blake3_digest(was.encode("utf-8")) in {digest for digest, _ in taken}
    finally:
        REQUEST_PROVENANCE.reset(token)
    opened = committee.operate(
        store,
        Request(operation="COMMITTEE_OPEN", update_task_id=UUID(TASK)),
        now[0],
        provenance=replace(provenance, vendor="claude-code"),
        dated=lambda: (readback, EVIDENCE),
        file_floor=lambda: None,
        workspace=tmp_path,
    )
    route = opened["pm_route"]
    if head is not None:
        assert len(heads) == 5 and {*heads, route[0]} == {heads[0]} and head in heads[0]
    asks.append(next(line for line in route if is_line_ask(line)))
    assert route.index(asks[-1]) == (head is not None), "the PM meets both before anything else"
    assert len(asks) == 5 and all(example in ask for ask in asks), "the Analyst writes none"


@pytest.mark.proves("product_host.a_floor_wait_answers_on_its_row_or_next_moment")
@pytest.mark.parametrize("news", ["row", "moment", "crossed", "turn"])
def test_a_members_wait_answers_on_its_floors_row_or_next_moment(
    tmp_path: Path, readback: dict[str, Any], news: str
) -> None:
    """requirement: a floor read with wait_seconds answers on the next row filed under its goal
    (the last stance) or at the floor's next moment on the clock (the stance window's close,
    read at once when it passed after the projection), never at its bound."""
    store, now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    window = datetime.fromisoformat(floor.opened["stances_close_at"])
    began = time.monotonic()
    start = {"row": NOW, "turn": NOW, "moment": window - timedelta(seconds=0.3)}.get(news, window)
    projections: list[datetime] = []

    def clock() -> datetime:
        if news == "crossed" and not projections:  # the first projection, a moment before
            return window - timedelta(milliseconds=1)
        return start + timedelta(seconds=time.monotonic() - began)

    member = {"committee_role": "ALPHA", "committee_key": floor.key("ALPHA")}
    request = Request(
        operation="COMMITTEE_READ",
        update_task_id=UUID(TASK),
        committee_seen=4 if news == "turn" else 0,
        **member,
    )

    def read(at: datetime) -> dict[str, object]:
        projections.append(at)
        return committee.operate(
            store, request, at, provenance=None, dated=lambda: None, file_floor=lambda: None
        )

    if news == "turn":
        _stances(store, now)
    else:
        for role in ("PM", "ALPHA", "RISK") if news == "row" else ("PM", "ALPHA"):
            _say(store, now, role, "STANCE")
        assert not committee.addressed(read(window - timedelta(seconds=1)))
    projections.clear()
    timer = Timer(0.2, _say, (store, now, "CRO", "STANCE")) if news == "row" else None
    if timer:
        timer.start()
    body = committee.read_addressed(store, TASK, read, 0.1 if news == "turn" else 10.0, clock)
    if timer:
        timer.join(5)
    assert committee.addressed(body) and body["stage"] == "DEBATE", body.get("stage")
    if news == "turn":
        assert body["next_action"] == "TAKE_YOUR_DISCUSSION_TURN"
        assert not body["for_you"] and len(projections) == 1
    else:
        assert body["for_you"] and time.monotonic() - began < 5


def test_the_committee_windows_name_the_hosts_local_moments(tmp_path, readback, host_local_clock):
    """The answer and member header carry local window readings beside unchanged UTC."""
    store, now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    floor.opened["stances_close_at"] = host_local_clock.isoformat()
    floor.opened["closes_at"] = (host_local_clock + timedelta(minutes=10)).isoformat()
    answer = committee.state(floor, "PM", 0, now[0])
    assert "2026-10-17 22:44" in answer["stances_close_at_reading"]
    assert "2026-10-17 22:54" in answer["closes_at_reading"]
    header = "\n".join(committee.role_lines("ALPHA", readback, {}, floor, now[0]))
    assert answer["closes_at"] in header and "2026-10-17 22:54" in header


def test_a_member_speaks_only_with_its_own_key(tmp_path: Path, readback: dict[str, Any]) -> None:
    """requirement (the committee): the Host mints each member's key from a seed no goal record
    holds, so neither a specialist nor injected text speaks as the PM."""
    store, now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    assert floor is not None and floor.seed not in json.dumps(store.attributed(UUID(int=7)))
    with pytest.raises(ValueError, match=r"message_refused:KEY"):
        _say(store, now, "PM", "STANCE", key=floor.key("CRO"))
    assert len({floor.key(role) for role in committee.ROLES}) == 4
    assert not floor.admits("PM", None) and floor.admits("PM", floor.key("PM"))


@pytest.mark.proves("product_host.a_committees_route_is_its_apps_own")
def test_the_pm_starts_and_waits_for_its_members_as_its_app_does(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """Each app uses its own start and wait; an app without helpers holds every seat."""
    store, _now = _floor(tmp_path, readback)
    opened = committee.floor_of(store, TASK)
    assert opened is not None
    for host, app in AGENT_HOSTS.items():
        floor = replace(opened, opened={**opened.opened, "session": [host, "s-1"]})
        route, opens = " ".join(committee.pm_route(floor)), committee_words.opens_with(host)
        named = host in {"claude-code", "codex"}
        assert (committee_words.HOLD_EVERY_SEAT in route) is (app.start_member is None)
        assert (committee_words.HOLD_EVERY_SEAT in opens) is (app.start_member is None)
        assert named or app.follow[1:] in route
        assert f"--max-wait {longest_wait(host, 540)}" in route
        if app.start_member is not None:
            for text in (route, opens):
                assert app.start_member.partition("(")[0] + "(" in text, host
                assert "<bundle path>" in text, host
                assert "answer file" not in text and "Read Analyst bundle" not in text, host
                if "description=" in app.start_member:
                    assert 'description="<seat title>"' in text, host
                if host == "codex":
                    assert 'task_name="<task name>"' in text


@pytest.mark.parametrize("sender", ["s-1", "child-alpha"])
def test_the_floor_answers_a_member_only_with_its_own_key(
    tmp_path: Path, readback: dict[str, Any], sender: str
) -> None:
    """Keys bind each role; shared or distinct declared sessions keep honest receipt attribution."""
    store, now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    assert floor is not None

    def ask(operation: str, session: str = "s-1", **fields: Any) -> dict[str, Any]:
        sent = RequestProvenance(vendor="claude-code", session=session, goal_id=str(UUID(int=7)))
        return committee.operate(
            store,
            Request(operation=operation, update_task_id=UUID(TASK), **fields),
            now[0],
            provenance=sent,
            dated=lambda: (readback, EVIDENCE),
            file_floor=lambda: None,
        )

    opened = ask("COMMITTEE_OPEN")
    assert opened["pm_key"] == floor.key("PM")  # again, after a lost context
    # The PM's own route rides with its key: its submit, the members started together.
    route = " ".join(opened["pm_route"])
    assert f"--role PM --key {floor.key('PM')}" in route and "VERDICT" in route
    # Each answer offers the PM's next message and step: no schema or whole-floor read.
    assert "together" in route and "--max-wait" in route
    assert "schema show" not in route and "committee show" not in route
    assert committee.ALIAS_RULE in route  # the PM names by alias as its members do (#6)
    # What the PM cites rides with its route, the holdings named: no member's bundle to read.
    held = {h["alias"]: h["name"] for h in floor.opened["holdings"]}
    assert [f["alias"] for f in opened["facts"]] == [f["alias"] for f in floor.opened["facts"]]
    points = {p["alias"]: p["target_text"] for p in opened["points"]}
    assert points.keys() == {p["alias"] for p in floor.opened["tension_points"]}
    named = [p for p in floor.opened["tension_points"] if p["targets"]]
    assert named and all(  # each holding a point targets is written with its name
        f"{h} ({held[h]}," in points[p["alias"]] for p in named for h in p["targets"]
    )
    other = ask("COMMITTEE_OPEN", session="s-2")  # whose route it is, and the floor's read
    assert not {"pm_key", "pm_route", "facts", "points"} & set(other)
    assert other["detail"] == committee.OPENER_WORDS
    assert other["next_requests"]["read"] == {"operation": "COMMITTEE_READ", "update_task_id": TASK}
    plain = CommitteeMessage(kind="STANCE", text="Hold H1.")
    codes = [
        ask(
            "COMMITTEE_SUBMIT",
            committee_role="PM",
            committee_key=floor.key("CRO"),
            committee_message=plain,
        ),
        *(ask("COMMITTEE_READ", committee_role="ALPHA", committee_key=k) for k in (None, "0" * 32)),
    ]
    assert [c["failure_code"].rsplit(":")[-1] for c in codes] == ["KEY", "KEY", "KEY"]
    assert all(c["rule"] in c["failure_code"] and c["next_requests"]["floor"] for c in codes)
    assert "committee_key" not in codes[0]["next_requests"]["floor"]
    stance = ask(
        "COMMITTEE_SUBMIT",
        committee_role="PM",
        committee_key=floor.key("PM"),
        committee_message=plain,
    )
    assert stance["status"] == "COMMITTEE_MESSAGE_ACCEPTED"
    fields = dict(committee_role="ALPHA", committee_key=floor.key("ALPHA"), committee_message=plain)
    refused = ask("COMMITTEE_SUBMIT", session=None, **fields)
    assert refused["rule"] == "MEMBER" and refused["next_requests"]["floor"]
    taken = ask("COMMITTEE_SUBMIT", session=sender, **fields)
    assert taken["status"] == "COMMITTEE_MESSAGE_ACCEPTED"
    assert ask("COMMITTEE_SUBMIT", **fields)["message_id"] == taken["message_id"]
    caller = RequestProvenance(session=sender)
    with pytest.raises(ValueError, match=r"message_refused:MEMBER"):
        committee.submit(store, TASK, ("ALPHA", None), plain, now[0], provenance=caller)
    kept = committee.floor_of(store, TASK)
    assert kept.messages[-1]["author_session"] == sender
    assert committee.floor_row(kept, kept.messages[-1])["subject"]["native_agent_id"] == sender
    for role in ("RISK", "CRO"):  # the round reveals, and a challenge is owed its ruling
        _say(store, now, role, "STANCE")
    challenge = _say(store, now, "RISK", "CHALLENGE", targets=("H1",))
    resumed = ask("COMMITTEE_OPEN")
    assert resumed["stage"] == "DEBATE" and resumed["next_action"] == "RULE_THE_CHALLENGES"
    assert {f"rule:{challenge}:{o}" for o in ("ADOPT", "REJECT", "FOR_THE_PERSON")} == set(
        resumed["next_requests"]
    )
    now[0] += timedelta(minutes=committee.FLOOR_MINUTES)  # closed: the read, with its report
    closed = ask("COMMITTEE_OPEN")
    assert closed["stage"] == "CLOSED" and set(closed["next_requests"]) == {"read"}


def test_a_review_member_answers_its_own_bundle_on_its_thread(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """Keyed review corrections and acceptance preserve the author and keyless receipt reread."""
    store, now = _floor(tmp_path, readback)
    directory = str(tmp_path / "analyst-u01")
    lead = RequestProvenance(vendor="codex", session="s-1", goal_id=str(UUID(int=7)))
    token = REQUEST_PROVENANCE.set(lead)
    filed: list[str] = []

    def file(thread: str, _now: datetime) -> None:
        filed.append(thread)

    try:
        route = committee.review_route(store, "ANALYST", directory, workspace=tmp_path) or ()
        # The CRO alone is asked for its short lines.
        _, (cro,) = committee.bundle_parts(
            "CRO", None, store, now[0], directory, workspace=tmp_path, held=True
        )
        assert [line for line in cro.current if is_line_ask(line)]
        assert len(cro.previous[-1]) == len(cro.current) - 1  # a held bundle was never asked
        assert not any(is_line_ask(line) for line in (*cro.previous[-1], *route))
        reference = committee.bundle_slot(directory)
        ready = {"status": "AGENT_BUNDLE_READY", "agent_role": "ANALYST", "task_id": "T-1"}
        committee.issued(store, {**ready, "bundle_reference": reference}, now[0], file)
        pending = committee.thread_of(store, committee.thread_id(reference))
        assert (
            committee.unfiled(pending, now[0]) == []
        )  # no guessed ISSUE recipient before admission
    finally:
        REQUEST_PROVENANCE.reset(token)
    key = route[1].split("--key ")[1][:32]
    member, other = (("ANALYST", reference, {"findings": f}) for f in ([], [{}]))
    refused = [committee.admit(store, member, k) for k in (None, "0" * 32)]
    assert [isinstance(r, dict) and r["rule"] for r in refused] == ["MEMBER", "KEY"]
    assert "--key" in refused[0]["detail"]  # the flag a keyless submit lacks (fresh-folder run)
    correct = {"status": "CORRECT", "problems": [{}], "rounds_left": 2}
    for sent, body, k in (
        (other, correct, key),
        (member, ACCEPTED_BODY, key),
        (member, ACCEPTED_BODY, None),
    ):
        caller = lead if k is None else replace(lead, session="child-analyst")
        token = REQUEST_PROVENANCE.set(caller)
        try:
            thread = committee.admit(store, sent, k)
            assert isinstance(thread, committee.Floor)  # accepted receipt retains its first author
            committee.answered(store, thread, sent, body, now[0], file)
        finally:
            REQUEST_PROVENANCE.reset(token)
        assert body["conversation"]["author"] == "child-analyst"
        if sent == member and k == key:
            # The accepted reply is lost: the member follows only the offered same-key action.
            from alphalattice.interface.local_application.cli_contract import client_failure

            request = {
                "operation": "AGENT_ANSWER_SUBMIT",
                "bundle_directory": directory,
                "agent_answer": sent[2],
                "committee_key": key,
            }
            refusal, known = client_failure(
                "local_client.connection_lost_task_may_still_run",
                request,
                TimeoutError(),
                120.0,
                False,
            )
            assert refusal.next_action == "RESEND_THE_SAME_KEYED_SUBMISSION"
            assert known["operation_outcome"] == "UNKNOWN"
            token = REQUEST_PROVENANCE.set(replace(lead, session="child-analyst"))
            try:
                retry = committee.admit(store, sent, key)
                assert isinstance(retry, committee.Floor)
                committee.answered(store, retry, sent, body, now[0], file)
            finally:
                REQUEST_PROVENANCE.reset(token)
    closed = [committee.admit(store, other, k) for k in (None, key)]  # a different answer
    assert [isinstance(r, dict) and r["rule"] for r in closed] == ["ENDED", "ENDED"]
    thread = committee.thread_of(store, committee.thread_id(reference))
    assert thread is not None and committee.floor_of(store, committee.thread_id(reference)) is None
    said = [(m["role"], m["kind"], m["reply_to"]) for m in thread.messages]
    assert said == [
        ("PM", "ISSUE", None),
        ("ANALYST", "ANSWER", "M1"),
        ("HOST", "CORRECTION", "M2"),
        ("ANALYST", "ANSWER", "M3"),
        ("HOST", "ACCEPTANCE", "M4"),
    ]
    assert thread.messages[0]["text"] == "Analyst bundle issued."  # words, no code or Task id
    assert thread_findings(thread.messages, "ANALYST") == []
    forged = [{**m, "role": "PM"} if m["kind"] == "ANSWER" else m for m in thread.messages[:3]]
    assert thread_findings(forged, "ANALYST") == ["thread.author:M2", "thread.open"]
    rows = committee.unfiled(thread, now[0])
    assert {r["subject"]["input_channel"] for r in rows} == {"PRODUCT_REVIEW"}
    assert rows[1]["subject"]["native_agent_id"] == "child-analyst"
    assert rows[-1]["subject"]["recipient_id"] == rows[1]["subject"]["native_agent_id"]
    assert rows[0]["subject"]["recipient_id"] == rows[1]["subject"]["native_agent_id"]  # issue
    assert rows[-1]["subject"]["answer_reference"] == "a" * 64 and len(filed) == 3


@pytest.mark.proves("product_host.a_bundles_copied_line_runs_from_a_fresh_shell")
@pytest.mark.parametrize(
    ("mode", "role", "on_floor", "on_goal"),
    [
        ("uvx", "CRO", True, True),
        ("uvx", "ANALYST", False, True),
        ("source", "CRO", False, False),
        ("pinned", "CRO", True, True),
        ("source", "CRO", True, True),
    ],
    ids=["uvx-floor", "uvx-review", "source-no-goal", "pinned-floor", "source-floor"],
)
def test_the_line_a_bundle_gives_runs_from_a_fresh_shell(
    tmp_path: Path,
    readback: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    role: str,
    on_floor: bool,
    on_goal: bool,
) -> None:
    """The copied line names the Host, its workspace and the applicable goal on its own."""
    from alphalattice.interface.local_application import native_setup, request_offers
    from alphalattice.interface.local_application.cli_contract import entry

    data_root, workspace = tmp_path / "machine data", tmp_path / "O\u2019Brien Research"
    with data_history.own_root(data_root):  # the log its Host serves the workspace from
        store, clock = _floor(tmp_path, readback)
    now = clock[0]
    quoting = "powershell" if os.name == "nt" else "posix"
    monkeypatch.setattr(request_offers, "environment", lambda: {"ALPHALATTICE_SHELL": quoting})
    launch_root = tmp_path / "release files"
    launch_root.mkdir()
    monkeypatch.chdir(launch_root)
    paths = (
        Path("Research #1 " + "a" * 180) / "alphalattice-0.2.10-py3-none-any.whl",
        Path("requirements list.txt"),
        Path("overrides list.txt"),
    )
    uvx = (
        "uvx",
        "--isolated",
        "--python",
        "3.14",
        "--from",
        str(paths[0]),
        "--with-requirements",
        str(paths[1]),
        "--overrides",
        str(paths[2]),
        "alphalattice",
    )
    tool = Path(sys.executable).parent / ("alphalattice.exe" if os.name == "nt" else "alphalattice")
    stale = tmp_path / "older editable tool" / tool.name
    stale.parent.mkdir()
    stale.write_text("ModuleNotFoundError: No module named 'alphalattice'\n", encoding="utf-8")
    stale.chmod(0o755)
    bash = "sh"
    if os.name == "nt":
        git = spawn.run(
            ["git", "--exec-path"],
            capture_output=True,
            text=True,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        bash = str(Path(git.stdout.strip()).parents[2] / "bin" / "bash.exe")
        assert Path(bash).is_file()
    project = Path(__file__).resolve().parents[3]
    role_cards = project / ".claude" / "agents"
    elsewhere = tmp_path / "fresh shell"
    workspace.mkdir()
    elsewhere.mkdir()
    default_root = tmp_path / "unused default"
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("ALPHALATTICE_")
        and name not in {"PYTHONPATH", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"}
    }
    environment.update(
        PATH=os.pathsep.join((str(stale.parent), environment.get("PATH", ""))),
        XDG_DATA_HOME=str(default_root),
        LOCALAPPDATA=str(default_root),
        CODEX_THREAD_ID=str(uuid4()),
    )
    received: list[tuple[str, str | None, str | None]] = []
    execute = PortfolioResearchOperations.execute
    analysis = {
        "operation": "EVIDENCE_ANALYSIS_SUBMIT",
        "result_hash": fixture_digest("launcher analysis result"),
        "task_id": TASK,
        "analysis_context_hash": fixture_digest("launcher analysis context"),
    }
    artifacts = AlternativeEvidenceArtifactStore(workspace / "runtime" / "artifacts")

    def fixture_analysis(request, *, accepted_bundle, **_fields):
        """File the synthetic analysis result where the real receipt owner reads it."""
        reference = accepted_bundle.record_hash
        answer = AgentAnswerRecord(
            bundle_key=reference,
            number=1,
            verdict="ACCEPTED",
            corrections_used=0,
            problems=(),
            accepted_items=(),
            answer_digest=answer_digest(request.analysis_answer),
            record_hash=answer_slot(reference, 1),
        )
        artifacts.publish(ANSWER_CATEGORY, answer.record_hash, answer)
        return {"disposition": "ADMITTED", "answer": answer_view(answer)}

    def record(operations, request, **kwargs):
        if request.operation in {"AGENT_ANSWER_SUBMIT", "COMMITTEE_SUBMIT"}:
            caller = REQUEST_PROVENANCE.get()
            received.append(
                (request.operation, getattr(caller, "goal_id", None), request.committee_key)
            )
            if request.bundle_directory and Path(request.bundle_directory) == analyst_directory:
                return review_operations.execute(
                    preparation,
                    request,
                    caller="EXTERNAL_AUTOMATION",
                    read_files=None,
                    agent_run=None,
                    accepted_bundle=None,
                )
            return {"status": "ACCEPTED"}
        return execute(operations, request, **kwargs)

    monkeypatch.setattr(PortfolioResearchOperations, "execute", record)

    legacy_layout = False

    def legacy_command(words):
        if words[-1] in {"<message.yaml>", "<seen>"}:
            return f"{request_offers.shells_own(list(words[:-1]), quoting)} {words[-1]}"
        return request_offers.shells_own(list(words), quoting)

    def prepare_bundle(bundles, *, role, directory, route, **_fields):
        assert route is not None, directory
        if legacy_layout:
            # A bundle written before the short lines were asked for, and before a member's bundle
            # said how a message is sent.
            written = (line for part in route for line in getattr(part, "current", (part,)))
            sent = committee.ROUTE_SENT.values()
            route = tuple(line for line in written if not is_line_ask(line) and line not in sent)
        return bundles.store_bundle(
            role=role,
            directory=directory,
            bundle=compose_bundle(("# Bundle", *route), ()),
            submission=analysis if role == "ANALYST" else {},
        )

    monkeypatch.setattr(EvidenceReviewBundles, "prepare_agent_bundle", prepare_bundle)
    preparation = SimpleNamespace(
        workspace_manifest=SimpleNamespace(purpose="RESEARCH"),
        review=SimpleNamespace(
            workspace=workspace,
            artifacts=artifacts,
            _answer_turns_lock=Lock(),
            _answer_turns={},
            _bundle_turns={},
            said_of_its_day=_newest_day,
        ),
        dispatcher=SimpleNamespace(
            clock=lambda: now,
            admit_reader=lambda *args, **kwargs: None,
            release_reader=lambda _: None,
        ),
        goals=SimpleNamespace(store=store),
        roads=SimpleNamespace(
            holding=lambda _: None,
            prepared_bundle=lambda _: None,
            answer_received_elsewhere=lambda _: False,
        ),
        workspace_session=SimpleNamespace(workspace=workspace),
        _agent_run=lambda: None,
        _dated=lambda _, **_options: (readback, EVIDENCE),
        _file_floor=lambda *_: None,
        _review_operation=fixture_analysis,
    )
    manifest = _manifest(f"qa-bundle-route-{uuid4().hex[:12]}").model_copy(
        update={"data_root": str(data_root.resolve())}
    )
    publish_research_workspace_manifest(workspace, manifest)
    host = LocalPortfolioWebSession(
        workspace=workspace,
        workspace_manifest=manifest,
        resolver=_Resolver(_resolved()),
    )
    goal = str(UUID(int=7))
    analyst_directory = workspace / "uvx ANALYST review bundle"
    task_id, goal_id = UUID(TASK) if on_floor else None, goal if on_goal else None
    operation = "COMMITTEE_SUBMIT" if on_floor else "AGENT_ANSWER_SUBMIT"
    with data_history.own_root(data_root), host:
        installed = (str(tool),) if mode == "pinned" else ("alphalattice",)
        launch = (tool.as_posix(),)
        monkeypatch.setattr(
            project_layout,
            "own_launch",
            lambda captured=mode: uvx if captured == "uvx" else None,
        )
        monkeypatch.setattr(project_layout, "tool_command", lambda: (str(stale),))
        directory = workspace / f"{mode} {role} {'floor' if task_id else 'review'} bundle"
        request = Request(
            operation="AGENT_BUNDLE_PREPARE",
            agent_role=role,
            bundle_directory=str(directory),
            task_id=task_id,
        )
        prepare = partial(
            review_operations.execute,
            preparation,
            request,
            caller="EXTERNAL_AUTOMATION",
            read_files=None,
            agent_run=None,
            accepted_bundle=None,
        )
        output = directory / "README.md"
        scope = REQUEST_PROVENANCE.set(RequestProvenance(goal_id=goal_id))
        try:
            if mode == "uvx":
                legacy_layout = True
                with monkeypatch.context() as legacy:
                    legacy.setattr(committee, "bundle_command", legacy_command)
                    previous = prepare()
                legacy_layout = False
                client._write_bundle(directory, previous, workspace, prefix=entry(workspace))
                held = output.read_bytes()
            current = prepare()
            try:
                client._write_bundle(directory, current, workspace, prefix=entry(workspace))
            except client.LocalResearchClientError as error:
                if str(error) == "local_client.bundle_directory_exists":
                    raise AssertionError("The held README must be reused") from error
                raise
            if mode == "uvx":
                assert current["bundle_reference"] == previous["bundle_reference"]
                assert output.read_bytes() == held
                assert current["files"][0]["text"].encode("utf-8") != held
        finally:
            REQUEST_PROVENANCE.reset(scope)
        (directory / "answer.json").write_text('{"findings":[]}', encoding="utf-8")
        (directory / "message.yaml").write_text("kind: STANCE\ntext: Read.\n", encoding="utf-8")
        readme = current["files"][0]["text"]
        offered = re.search(r"`([^`]+ (?:bundle|committee) submit [^`]+)`", readme)
        assert offered is not None, role
        line = offered[1]
        assert "--data-root" not in line
        if task_id:
            assert current["agent_type"] == "alphalattice_committee_cro"
        else:
            assert "agent_type" not in current
        agent_type = current.get("agent_type", committee.REVIEWERS[role])
        card = role_cards / f"{agent_type}.md"
        relative = card.relative_to(project).as_posix()
        profile = native_setup.claude_profile()
        render = native_setup._installed_command_renderer(installed, profile)
        roles = {relative: render(card.read_bytes(), relative)}
        bundle_launch = native_setup.bundle_tool_command()
        permissions = native_setup._project_role_tools(
            installed, (bundle_launch,), roles, profile.markdown_setup
        )[bundle_launch][relative]
        frontmatter = permissions.decode("utf-8").split("---\n", 2)[1]
        tools = yaml.safe_load(frontmatter)["tools"]
        allowed = re.findall(r"Bash\(([^()]+):\*\)", tools)
        action = ("committee", "submit") if task_id else ("bundle", "submit")
        key = re.search(r"--key ([0-9a-f]{32})", line)
        expected = (operation, goal_id, key[1] if key else None)
        assert shlex.split(line)[: len(launch) + 2] == [*launch, *action], (mode, role)
        commands = [[bash, "-c", line]]
        if os.name == "nt" and mode in {"uvx", "pinned"}:
            script = base64.b64encode((line + "\nexit $LASTEXITCODE").encode("utf-16-le"))
            commands.append(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-EncodedCommand",
                    script.decode("ascii"),
                ]
            )
        checked = []
        for command in commands:
            result = spawn.run(
                command,
                cwd=elsewhere,
                env=environment,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            checked.append((result.returncode, result.stderr))
            if directory == analyst_directory:
                receipt = json.loads(result.stdout)["data"]["receipt"]
                reference = current["bundle_reference"]
                assert (
                    receipt["agent_role"],
                    receipt["verdict"],
                    receipt["answer_reference"],
                ) == ("ANALYST", "ACCEPTED", answer_slot(reference, 1))
        assert all(code == 0 for code, _ in checked), (mode, role, checked)
        if directory == analyst_directory:
            thread = committee.thread_of(store, committee.thread_id(reference))
            assert thread is not None
            accepted = [message for message in thread.messages if message["kind"] == "ACCEPTANCE"]
            assert [message["answer_reference"] for message in accepted] == [
                receipt["answer_reference"]
            ]
            print(f"Keyed Analyst receipt ACCEPTED {receipt['answer_reference']}")
        assert received[-len(commands) :] == [expected] * len(commands)
        assert (key is not None) == (goal_id is not None)
        projected = {
            tuple(shlex.split(value))
            for value in allowed
            if value.endswith((" bundle submit", " committee submit", " committee wait"))
        }
        actions = (
            [("committee", "submit"), ("committee", "wait")] if task_id else [("bundle", "submit")]
        )
        assert projected == {(*launch, *verb) for verb in actions}
        assert (join([*installed, "session", "unbind"], "posix") in allowed) == (not task_id)
        if task_id:
            wait = re.search(r"`([^`]+ committee wait [^`]+)`", readme)
            assert wait is not None
            assert shlex.split(wait[1])[: len(launch) + 2] == [*launch, "committee", "wait"]
    assert len(received) == len(commands)


ACCEPTED_BODY = {"status": "ACCEPTED", "answer_reference": "a" * 64, "task_id": "T-2"}


def test_concurrent_messages_take_distinct_numbers(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """regression (the committee): four members sending at once each get their own number."""
    store, now = _floor(tmp_path, readback)
    with ThreadPoolExecutor(max_workers=4) as pool:
        numbers = list(pool.map(lambda role: _say(store, now, role, "STANCE"), committee.ROLES))
    assert sorted(numbers) == ["M1", "M2", "M3", "M4"]


def test_a_specialist_speaks_three_times_after_its_stance_and_only_the_pm_rules(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """requirement (the committee): a specialist sends three challenges or replies after its
    stance, replies can retain numeric prose, and only the PM rules."""
    store, now = _floor(tmp_path, readback)
    _stances(store, now)
    with pytest.raises(ValueError, match=r"message_refused:ROLE"):
        _say(store, now, "PM", "CHALLENGE", targets=("T1",))
    with pytest.raises(ValueError, match=r"message_refused:TARGET"):
        _say(store, now, "CRO", "CHALLENGE", targets=("T1",), text="H999 is weak.")
    # Chinese stands against an alias with no space: it is still an alias, a typed figure is not.
    with pytest.raises(ValueError, match=r"message_refused:NUMBER"):
        _say(store, now, "CRO", "CHALLENGE", targets=("T1",), text="对H1减持6%。")
    said = "对H1的异议进一步成立、T1维持OBJECT。其余与M1的说明一致。"
    challenge = _say(store, now, "CRO", "CHALLENGE", targets=("T1",), text=said)
    named = _read(store, now, "CRO", 0)["messages"][-1]["text"]
    assert named.startswith("对H1 (") and named.endswith("其余与M1的说明一致。")
    apart = committee.set_apart("T1对H2维持OBJECT。对H1为SUPPORT。", {})
    assert apart == {("T1", "H2"): "OBJECT", ("T1", "H1"): "SUPPORT"}
    assert challenge in _read(store, now, "PM", 4)["for_you"]
    # Resent as it stands, it answers with its first admission and spends none of the three.
    assert _say(store, now, "CRO", "CHALLENGE", targets=("T1",), text=said) == challenge
    reply = "Keep the 5% cap."
    _say(
        store,
        now,
        "CRO",
        "REPLY",
        reply_to=challenge,
        text=reply,
        positions=[{"target": "H1", "position": "OBJECT"}],
    )
    kept = _read(store, now, "CRO", 0)["messages"][-1]
    assert (kept["positions"], kept["text"]) == ({"H1": "OBJECT"}, reply)
    _say(store, now, "CRO", "REPLY", reply_to=challenge, text="Still so.")
    with pytest.raises(ValueError, match=r"message_refused:CAP"):
        _say(store, now, "CRO", "REPLY", reply_to=challenge, text="Once more.")
    with pytest.raises(ValueError, match=r"message_refused:SHAPE"):
        _say(store, now, "PM", "RULING", reply_to=challenge)
    with pytest.raises(ValueError, match=r"message_refused:SHAPE"):
        _say(store, now, "PM", "RULING", reply_to=challenge, outcome="DECLINE")


@pytest.mark.proves("product_host.the_person_is_written_to_in_their_own_language")
@pytest.mark.parametrize(
    ("sentence", "relayed", "said"),
    [
        ("12 月 17 日的持仓", "yes", "12 月 17 日的持仓"),
        ("Positions for December 17, please.", "可以", "Positions for December 17, please."),
        ("Positions for 2026-12-17, reviewed.", "可以。yes", "可以。yes"),
        ("Positions for 2026-12-17, reviewed.", "yes", None),
    ],
    ids=["their-sentence", "their-english", "the-guides-example", "the-example-and-a-yes"],
)
def test_the_persons_words_are_their_sentence_and_a_daily_goes_by_the_first_uses(
    tmp_path: Path, readback: dict[str, Any], sentence: str, relayed: str, said: str | None
) -> None:
    """requirement: one reader finds the words that show the person's language: this goal's own
    sentence, else the first use's, and never the guides' example or the Host's session label."""
    store, now = _floor(tmp_path, readback)
    own, objective = UUID(int=7), "Positions for a date, argued."
    assert store.persons_words(own) == objective
    assert store.persons_words(None) is None, "no first use, and no goal named"
    app = GoalApplication(
        store, lambda: now[0], lambda *_: {}, lambda _: now[0], {}.get, workspace=tmp_path
    )
    criteria = [{"criterion_id": "positions", "text": "The positions stand."}]
    asked = {"title": "First use", "kind": "FIRST_USE", "objective": sentence, "criteria": criteria}
    opened = []
    for declaration in (asked, session_work_declaration("COMMITTEE_SUBMIT", "codex")):
        now[0] += timedelta(minutes=1)
        answer = app.operate(
            Request(operation="GOAL_OPEN", goal_declaration=declaration, change_reason="Said"),
            "EXTERNAL_AUTOMATION",
        )
        opened.append(UUID(answer["goal_id"]))
    first_use, daily = opened
    store.attribute(first_use, {"relayed": {"words": relayed}})
    store.attribute(daily, {"goal_origin": "SESSION_WORK"})
    assert [store.persons_words(goal) for goal in (first_use, daily, None)] == [said] * 3
    assert store.persons_words(own) == objective, "its own sentence stands first"


@pytest.mark.proves("product_host.the_person_is_written_to_in_their_own_language")
def test_a_floor_in_chinese_meets_no_refusal_an_english_one_would_not(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """requirement: each member and the PM is read the first time in Chinese, where a numeral
    inside a word types no figure; one that does type a holding's name is offered its alias."""
    store, now = _floor(tmp_path, readback)
    for role in committee.ROLES:
        lines = {"H1": "旧仓位一直靠后"}
        _say(store, now, role, "STANCE", text="T1维持OBJECT、与事实一致。", lines=lines)
    aimed = {"kind": "CHALLENGE", "targets": ("T1",)}
    typed = CommitteeMessage(text="把N0减持一半、N1不动。", **aimed)
    refused = committee.operate(
        store,
        Request(
            operation="COMMITTEE_SUBMIT",
            update_task_id=UUID(TASK),
            committee_role="CRO",
            committee_key=committee.floor_of(store, TASK).key("CRO"),
            committee_message=typed,
        ),
        now[0],
        provenance=RequestProvenance(session="child-cro"),
        dated=lambda: (readback, EVIDENCE),
        file_floor=lambda: None,
    )
    assert refused["failure_code"] == "committee.message_refused:NUMBER"
    # What the floor corrected for the CRO stands in its words too, whole: it sends by its file.
    assert "corrected" not in refused["next_requests"]
    fixed = json.loads(re.search(r"write (\{.*\}) to your message file", refused["detail"])[1])
    assert fixed["kind"] == aimed["kind"] and tuple(fixed["targets"]) == aimed["targets"]
    assert re.fullmatch(r"把H\d+减持一半、H\d+不动。", fixed["text"]), fixed
    challenge = _say(store, now, "CRO", "CHALLENGE", targets=("T1",), text=fixed["text"])
    _say(store, now, "RISK", "REPLY", reply_to=challenge, text="同意减持三分之一、其余一致。")
    _say(store, now, "ALPHA", "PASS", text="没有进一步意见。")
    ruling = {"reply_to": challenge, "outcome": "ADOPT"}
    _say(store, now, "PM", "RULING", text=f"采纳{challenge}、一并写入结论。", **ruling)
    _say(store, now, "PM", "VERDICT", text="附注通过、十分之一的持仓待查。", outcome="PROCEED")
    assert committee.floor_of(store, TASK).stage(now[0]) == "CLOSED"


@pytest.mark.parametrize("one_pass", [False, True], ids=["research", "tryout"])
def test_the_floor_settles_once_every_member_has_spoken_or_passed_its_turn(
    tmp_path: Path, readback: dict[str, Any], one_pass: bool
) -> None:
    """requirement (PASS): a follower of each read's step goes from the open to the verdict on an
    unmoved clock, every wait naming its mover, each passing member done, the PM ruling."""
    store, now = _floor(tmp_path, readback, one_pass=one_pass)
    opened = committee.operate(
        store,
        Request(operation="COMMITTEE_OPEN", update_task_id=TASK),
        now[0],
        provenance=RequestProvenance(vendor="claude-code", session="s-1", goal_id=str(UUID(int=7))),
        dated=lambda: _trial_floor_inputs() if one_pass else (readback, EVIDENCE),
        file_floor=lambda: None,
        one_pass=one_pass,
    )
    assert opened["next_action"] == "START_THE_MEMBERS_THEN_SEND_YOUR_STANCE"
    if one_pass:
        other = UUID(int=23)
        publication, evidence = _trial_floor_inputs()
        repeated = committee.operate(
            store,
            Request(operation="COMMITTEE_OPEN", update_task_id=other),
            now[0],
            provenance=RequestProvenance("claude-code", "s-1", goal_id=str(UUID(int=7))),
            dated=lambda: ({**publication, "task_id": str(other)}, evidence),
            file_floor=lambda: None,
            one_pass=True,
        )
        assert repeated["next_requests"]["stance"] == opened["next_requests"]["stance"]
        assert store.committee(str(other)) is None
    for rule in ("RESERVE", "fact alias", "digits outside aliases"):
        assert rule in opened["detail"]
    sent = _follow(store, now, opened["next_requests"]["stance"])  # the PM's stance, first
    # Its answer is the PM's next step, so no read follows the PM's own message.
    assert (sent["next_action"], sent["waiting_on"]) == (
        "WAIT_FOR_THE_REVEAL",
        ["ALPHA", "RISK", "CRO"],
    )
    refusal = "ONE_PASS" if one_pass else "STANCES"
    with pytest.raises(ValueError, match=rf"message_refused:{refusal}"):
        _say(store, now, "ALPHA", "PASS", text="Nothing to add.")
    for role in ("ALPHA", "RISK", "CRO"):
        step = _ask(store, now, role)
        assert (step["next_action"], committee.addressed(step)) == ("SEND_YOUR_STANCE", True)
        _follow(store, now, step["next_requests"]["stance"])
        if role == "ALPHA":  # its wait names the stances the reveal waits on
            held = _ask(store, now, role)
            assert (held["next_action"], committee.addressed(held)) == (
                "WAIT_FOR_THE_REVEAL",
                False,
            )
            assert held["waiting_on"] == ["RISK", "CRO"]
    revealed = _ask(store, now, "PM")
    if one_pass:
        assert revealed["next_action"] == "GIVE_THE_VERDICT" and revealed["waiting_on"] == ["PM"]
        assert not _ask(store, now, "CRO")["next_requests"]
        target = revealed["holdings"][0]["alias"]
        stance = revealed["messages"][0]["id"]
        for kind, fields in (
            ("CHALLENGE", {"targets": (target,)}),
            ("REPLY", {"reply_to": stance}),
        ):
            with pytest.raises(ValueError, match="message_refused:ONE_PASS"):
                _say(store, now, "CRO", kind, **fields)
        closed = _follow(store, now, revealed["next_requests"]["verdict:PROCEED"])
        assert "report" in closed["next_requests"]
        floor = committee.floor_of(store, TASK)
        assert floor is not None and floor.stage(now[0]) == "CLOSED"
        assert [record["kind"] for record in floor.messages] == ["STANCE"] * 4 + ["VERDICT"]
        report = _operate(store, now, closed["next_requests"]["report"])
        assert report["coverage"] == "Review scope: one holding. Not reviewed: B, C."
        assert report["tryout_review"]["floor_passes"] == 1
        assert report["tryout_review"]["read"] == "This trial read one price."
        del floor.opened["trial_read"]  # a floor kept from before its report said it
        older = committee.state(floor, None, 0, now[0])["tryout_review"]
        assert older == {k: v for k, v in report["tryout_review"].items() if k != "read"}
        return

    # The research floor still waits for the specialists' discussion turns.
    assert (revealed["waiting_on"], revealed["next_requests"]) == (["ALPHA", "RISK", "CRO"], {})
    assert revealed["next_action"] == "WAIT_FOR_THE_TURNS" and revealed["for_you"]  # the reveal
    turns = {role: _ask(store, now, role) for role in ("ALPHA", "RISK", "CRO")}
    assert {r["next_action"] for r in turns.values()} == {"TAKE_YOUR_DISCUSSION_TURN"}
    with pytest.raises(ValueError, match=r"message_refused:TURN"):  # a pass names nothing
        _say(store, now, "CRO", "PASS", text="Nothing to add.", targets=("T1",))
    # The CRO's card runs its route's submit alone, so its words hold the message, and no offer.
    assert "pass" not in turns["CRO"]["next_requests"]
    said = json.dumps(turns["ALPHA"]["next_requests"]["pass"]["committee_message"])
    assert (
        f"write {said} to your message file, then run your route's submit" in turns["CRO"]["detail"]
    )
    floor = committee.floor_of(store, TASK)
    assert floor is not None and "message file" not in turns["ALPHA"]["detail"]
    by_file = {"committee_role": "CRO", "committee_key": floor.key("CRO")}
    offered = [turns["ALPHA"]["next_requests"]["pass"] | own for own in ({}, by_file)]
    done = [_follow(store, now, offer) for offer in offered]
    assert {d["next_action"] for d in done} == {"YOUR_TURN_IS_IN"}  # it returns: no second wait
    assert committee.addressed(_ask(store, now, "ALPHA"))
    passed = [d["message_id"] for d in done]
    assert _say(store, now, "ALPHA", "PASS", text="Nothing to add.") == passed[0]  # a replay
    for kind, fields in (("PASS", {}), ("CHALLENGE", {"targets": ("T1",)})):
        with pytest.raises(ValueError, match=r"message_refused:TURN"):  # its turn has ended
            _say(store, now, "ALPHA", kind, text="Still nothing.", **fields)
    assert not _read(store, now, "PM", 4)["settled"]  # RISK has not taken its turn
    challenged = _follow(store, now, turns["RISK"]["next_requests"]["challenge"])
    late = challenged["message_id"]  # a challenger may speak again: its part goes on
    assert "next_action" not in challenged and "next_action" not in _ask(store, now, "RISK")
    with pytest.raises(ValueError, match=r"message_refused:TURN"):  # it spoke its turn
        _say(store, now, "RISK", "PASS", text="Nothing to add.")
    assert not _read(store, now, "PM", 4)["settled"]  # its challenge stands unruled
    with pytest.raises(ValueError, match=r"message_refused:ROLE"):
        _say(store, now, "PM", "PASS", text="Nothing to add.")
    owed = _ask(store, now, "PM")  # the PM moves: its ruling is offered, not left to the clock
    assert (owed["waiting_on"], owed["next_action"]) == (["PM"], "RULE_THE_CHALLENGES")
    assert list(owed["next_requests"]) == [
        f"rule:{late}:{o}" for o in sorted(committee.OUTCOMES["RULING"])
    ]
    filed: list[None] = []
    closing = _follow(
        store, now, owed["next_requests"][f"rule:{late}:REJECT"], lambda: filed.append(None)
    )
    assert (closing["waiting_on"], closing["next_action"]) == (["PM"], "GIVE_THE_VERDICT")
    for rule in ("RESERVE", "fact alias", "digits outside aliases"):
        assert rule in closing["detail"]
    assert len(filed) == 1  # one filing attempt, through the read that answers the PM's step
    # What the floor addresses to the PM comes with the cursor past it, so a wait from that
    # cursor returns none of the same messages.
    assert late in closing["for_you"] and closing["seen"] >= int(late[1:])
    assert [m["id"] for m in closing["messages"]] == closing["for_you"]
    assert _ask(store, now, "PM")["floor_status"] == "SETTLED"
    closed = _follow(store, now, closing["next_requests"]["verdict:PROCEED"])
    assert "report" in closed["next_requests"]  # the verdict's answer offers the report
    floor = committee.floor_of(store, TASK)
    assert floor is not None and floor.stage(now[0]) == "CLOSED"
    assert not floor.discussion_over(now[0])  # closed with its clock unread
    rows = committee.commentary(floor, now[0]) or []
    passed = [r for r in rows if r["attribution_word"] == "{member} passed its discussion turn"]
    assert {r["attribution_words"]["member"] for r in passed} == {"ALPHA", "CRO"}


@pytest.mark.proves("product_host.a_committee_ruling_reaches_the_objection_it_answers")
def test_the_report_shows_each_objection_with_the_ruling_on_its_own_message(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """A ruling is shown on the challenge it answers. A stance on the same holding stands when
    the challenge is rejected, and says what became of its point when it is settled, in its
    author's own short line, whose language the page speaks."""
    store, now = _floor(tmp_path, readback)
    stances = {"ALPHA": ("H2", "H3"), "RISK": ("H1",)}
    for role in committee.ROLES:
        lines = dict.fromkeys(stances.get(role, ()), "只有一份文件")
        held = [[h, "OBJECT"] for h in lines]
        _say(store, now, role, "STANCE", positions=held, lines=lines)

    def challenge(role: str, target: str) -> str:
        said = {"text": f"{target} lacks Evidence.", "lines": {target: "没有证据"}}
        return _say(store, now, role, "CHALLENGE", targets=(target,), **said)

    adopted, rejected, referred, _unruled = (
        challenge(role, target)
        for role, target in (("CRO", "H1"), ("CRO", "H2"), ("RISK", "H3"), ("RISK", "H4"))
    )
    _say(store, now, "PM", "RULING", reply_to=adopted, outcome="ADOPT")
    _say(store, now, "PM", "RULING", reply_to=rejected, outcome="REJECT")
    asked = _say(store, now, "PM", "RULING", reply_to=referred, outcome="FOR_THE_PERSON")
    now[0] += timedelta(minutes=40)  # its time box ends with the last challenge unruled

    def shown() -> dict[str, dict[str, str]]:
        floor = committee.floor_of(store, TASK)
        assert floor is not None
        positions = portfolio_update_positions(
            PortfolioUpdatePublication.model_validate(readback["publication"])
        )
        dated = {"schedule": positions.schedule.model_dump(mode="json"), "position_rows": []}
        context = committee.context(floor, now[0])
        delivered = export_update_delivery(
            request=Request(
                operation="EXPERIMENT_DELIVERY_EXPORT",
                update_task_id=UUID(TASK),
                update_publication_hash=readback["review_selector"]["update_publication_hash"],
                position_basis="CONDITIONAL_ESTIMATE",
            ),
            readback={**readback, **dated, "committee_context": context},
            review=None,
            committee=committee.commentary(floor, now[0]),
            floor=floor,
            workspace=report_workspace(tmp_path),
        )
        named = {row["name"]: row["alias"] for row in floor.opened["holdings"]}
        return {named[name]: said for name, said in disputes_shown(str(delivered["html"])).items()}

    def told(**holdings: dict[str, str]) -> dict[str, dict[str, str]]:
        """Each member's ruling as the Chinese page words it, the language of its short line."""
        said = partial(label, '<html lang="zh-CN">')
        return {
            holding: {said(f"member.{m}"): said(f"ruling.{r}") for m, r in rulings.items()}
            for holding, rulings in holdings.items()
        }

    settling = {
        "H1": {"cro": "adopt", "risk": "point_adopt"},
        "H2": {"cro": "reject", "alpha": "none"},
        "H3": {"risk": "for_the_person", "alpha": "point_for_the_person"},
        "H4": {"risk": "none"},
    }
    assert shown() == told(**settling)
    settled = committee.other_objections(committee.floor_of(store, TASK))
    settled_lines = [item["lines"] for item in settled if item["position"] == "OBJECT"]
    assert {"H1": "只有一份文件"} in settled_lines
    _say(store, now, "PM", "PERSON_ANSWER", reply_to=asked, text="Keep it.")
    answered = {"risk": "answered", "alpha": "point_answered"}
    assert shown() == told(**settling | {"H3": answered})


@pytest.mark.parametrize("outcome", ["PROCEED_WITH_NOTES", "DECLINE"])
def test_the_verdict_closes_the_floor_and_the_cros_dissent_stands_in_its_words(
    tmp_path: Path, readback: dict[str, Any], outcome: str
) -> None:
    """The Report keeps rejected CRO dissent and relayed answers in their authors' words."""
    store, now = _floor(tmp_path, readback)
    _stances(store, now)
    dissent = "H1 lacks Evidence."  # a challenge on a holding, not a tension point
    challenge = _say(store, now, "CRO", "CHALLENGE", targets=("H1",), text=dissent)
    untargeted = _say(store, now, "CRO", "CHALLENGE", targets=())
    _say(store, now, "PM", "RULING", reply_to=challenge, outcome="REJECT")
    _say(store, now, "PM", "RULING", reply_to=untargeted, outcome="REJECT")  # a verdict waits
    asked = _say(store, now, "RISK", "CHALLENGE", targets=("T2",))
    handed = _say(store, now, "PM", "RULING", reply_to=asked, outcome="FOR_THE_PERSON")
    _say(store, now, "PM", "PERSON_ANSWER", reply_to=handed, text="Cap at 5%.")  # their digits
    _say(store, now, "PM", "VERDICT", outcome=outcome)
    with pytest.raises(ValueError, match=r"message_refused:CLOSED"):
        _say(store, now, "RISK", "CHALLENGE", targets=("T1",))
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    rows = committee.commentary(floor, now[0]) or []
    held = floor.opened["holdings"]
    holding = committee.render("H1", held)
    assert rows.pop(0)["attribution_word"] == committee.NO_SUGGESTION  # no OBJECT or SUPPORT
    assert rows[0]["attribution_word"] == "Committee verdict: {outcome}"
    assert rows[0]["attribution_words"] == {"outcome": outcome}
    assert rows[1]["attribution_word"] == "CRO dissent stands on {targets}"
    assert rows[1]["attribution_words"] == {"message": challenge, "targets": holding}
    assert rows[1]["text"] == committee.render(dissent, held)
    assert rows[2]["attribution_word"] == "CRO dissent stands"
    assert rows[2]["attribution_words"] == {"message": untargeted, "targets": ""}
    final = [r for r in rows if r["attribution_word"] == "{member}, final view"]
    pm = next(r for r in final if r["attribution_words"]["member"] == "PM")
    assert pm["attribution_words"]["message"] == next(
        m["id"] for m in reversed(floor.messages) if m["kind"] == "RULING"
    )
    views = {r["attribution_words"]["member"]: r["text"] for r in final}
    spoken = [m for m in floor.messages if m["kind"] in {"STANCE", "CHALLENGE", "REPLY", "RULING"}]
    said = {m["role"]: committee.render(m["text"], held) for m in spoken}
    assert views == said
    assert not any(row.get("text_word") for row in rows if row["text"] in said.values())
    person = next(row for row in rows if "answer_present" in row)
    question = next(m["text"] for m in floor.messages if m["id"] == handed)
    expected = (committee.render(question, held), "Cap at 5%.", True)
    assert (person["question"], person["answer"], person["answer_present"]) == expected
    assert person["relay_word"] == committee.RELAY_WORD
    aimed = next(p for p in floor.opened["tension_points"] if p["alias"] == "T2")
    point = committee.render(", ".join(["T2", *aimed["targets"]]), held)
    assert person["attribution_word"] == "Handed to the person: {targets}"
    assert person["attribution_words"] == {"message": handed, "targets": point}
    ruled = [r for r in rows if r["attribution_word"] == "PM ruling on {targets}: {outcome}"]
    rulings = [r["attribution_words"] for r in ruled]
    expected = {challenge: (holding, "REJECT"), asked: (point, "FOR_THE_PERSON")}
    assert {r["message"]: (r["targets"], r["outcome"]) for r in rulings} == expected
    assert not any(m["id"] in row["attribution"] for m in floor.messages for row in rows)
    page = committee.state(floor, None, 0, now[0])
    assert page["standing_dissents"] == [challenge, untargeted]
    assert page["person_items"][0]["answer_at"] == now[0].isoformat()
    assert page["person_items"][0]["answer"] == "Cap at 5%."
    assert page["person_items"][0]["relay_word"] == committee.RELAY_WORD


@pytest.mark.proves("product_host.a_floor_says_what_each_member_holds_of_a_holding")
def test_each_member_holds_its_strictest_position_of_a_holding(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """The holdings objected to are the ones the delivery's own report disputes."""
    store, now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    cited = {"text": f"H1, by {floor.opened['facts'][0]['alias']}."}  # what a reserve must name
    for role, said in {
        "PM": {"positions": {"H1": "RESERVE"}},
        "ALPHA": {"positions": {"H1": "OBJECT"}, "lines": {"H1": "Its growth  may slow"}},
        "RISK": {"positions": {"H1": "RESERVE", "H2": "RESERVE"}},
        "CRO": {"positions": {"H1": "SUPPORT"}},
    }.items():
        _say(store, now, role, "STANCE", **said, **cited)
    turned = {"H1": "Its debt falls due"}  # a member that supported it says why it no longer does
    challenge = _say(store, now, "CRO", "CHALLENGE", targets=("H1",), lines=turned)
    _say(store, now, "ALPHA", "REPLY", reply_to=challenge, positions={"H1": "RESERVE"}, **cited)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    first, second = (h["name"] for h in floor.opened["holdings"][:2])
    held = committee.stances_on_holdings(floor)
    assert [(s.member, s.position, s.line) for s in held[first]] == [
        ("ALPHA", "RESERVE", ""),  # its last word on it; the line it wrote was of its objection
        ("RISK", "RESERVE", ""),
        ("CRO", "CHALLENGE", "Its debt falls due"),  # the stricter of the two it holds
        ("PM", "RESERVE", ""),
    ]
    assert [(s.member, s.position) for s in held[second]] == [("RISK", "RESERVE")]
    disputed = {
        found
        for item in committee.other_objections(floor)
        for found in re.findall(r"\((\w+),", item["attribution_words"]["holdings"])
    }
    against = {n for n, said in held.items() if any(s.position in AGAINST for s in said)}
    assert against == disputed == {first}


@pytest.mark.proves("product_host.a_holdings_record_says_who_answered_whom")
def test_a_holdings_record_says_who_said_what_and_what_it_answers(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """One that speaks of another holding alone is none of it, and a message's words are the
    sentences about the holding, by its name. One that stands on a fact keeps a word for it."""
    store, now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    fact, another = (one["alias"] for one in floor.opened["facts"][:2])
    first, second = (h["name"] for h in floor.opened["holdings"][:2])
    held = {"H1": "SUPPORT", "H2": "SUPPORT"}
    words = f"H1 stays in BALANCED_G2_G6_EQUAL_CAPITAL ({fact}). H2 too."
    stance = _say(store, now, "PM", "STANCE", positions=held, text=words)
    in_chinese = f"H2 保留\uff1a{fact}、{another} 显示分差。"
    other = [
        _say(store, now, role, "STANCE", positions={"H2": "SUPPORT"}, text=text)
        for role, text in (("ALPHA", "H2 stays."), ("RISK", "H2 stays."), ("CRO", in_chinese))
    ]
    now[0] += timedelta(seconds=40)
    due = {"H1": "Its debt falls due"}
    pressed = _say(store, now, "RISK", "CHALLENGE", targets=(stance, "H1"), lines=due)
    now[0] += timedelta(seconds=90)
    by = f"H1 is cut, by {fact}. {fact} and {another} name H1."
    cut = {"positions": {"H1": "RESERVE"}, "text": by}
    answer = _say(store, now, "PM", "REPLY", reply_to=pressed, **cut)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    said = committee.turns_on_holdings(floor)
    assert [(t.id, t.member, t.under, t.seconds, t.position) for t in said[first]] == [
        (stance, "PM", None, None, "SUPPORT"),
        (pressed, "RISK", stance, 40, None),
        (answer, "PM", pressed, 90, "RESERVE"),
    ]
    stays = f"{first} stays in Trend Rebound Book."
    why = f"{first} is cut, by the record. The records name {first}."
    assert [t.words for t in said[first]] == [stays, "Its debt falls due", why]
    assert said[first][0].whole == f"{stays} {second} too."
    assert said[second][-1].whole == f"{second} 保留\uff1a资料显示分差。"
    assert [t.id for t in said[second]] == [stance, *other]


@pytest.mark.proves("product_host.a_floor_says_what_each_member_holds_of_a_holding")
def test_a_stance_is_explained_by_the_message_that_took_it() -> None:
    """A member that objects on one point and supports on another is shown objecting, and why."""

    kinds = {"T5": "KEPT_BY_RULE", "T6": "TOP_RISK_CONTRIBUTORS"}

    def said(name: str, point: str, position: str) -> dict[str, Any]:
        line = {"H1": f"why it would {position}"}
        return {
            **{"id": name, "role": "ALPHA", "kind": "STANCE", "text": "As the points say."},
            **{"positions": {point: position}, "targets": [], "reply_to": None, "lines": line},
        }

    messages = [said("M1", "T5", "OBJECT"), said("M2", "T6", "SUPPORT")]
    points = [{"alias": t, "targets": ["H1"], "kind": kind} for t, kind in kinds.items()]
    held = [{"alias": "H1", "name": "ADI", "weight": 0.04}]
    opened = {"holdings": held, "tension_points": points}
    floor = committee.Floor(UUID(int=7), "seed", opened, messages, frozenset())
    (stance,) = committee.stances_on_holdings(floor)["ADI"]
    assert (stance.position, stance.line) == ("OBJECT", "why it would OBJECT")
    assert stance.on == "KEPT_BY_RULE"
    pressed = {**messages[1], "kind": "CHALLENGE", "positions": {}, "targets": ["M1", "T6"]}
    floor = replace(floor, messages=[{**pressed, "lines": {}}])
    ((challenge,),) = committee.stances_on_holdings(floor).values()
    assert (challenge.position, challenge.line) == ("CHALLENGE", "")
    assert challenge.on == "TOP_RISK_CONTRIBUTORS", "a challenge that wrote nothing of the company"


@pytest.mark.proves("product_host.a_reviewer_says_why_it_would_hold_less")
def test_an_objection_without_its_reason_is_asked_for_by_name(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """An objection to a company needs one line for the person, a challenge that presses it has
    the stance's, and a member with nothing to say of the company says nothing."""
    store, now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    fact = floor.opened["facts"][0]["alias"]

    def send(role: str, kind: str, **said: Any) -> dict[str, Any]:
        return _operate_as(store, now, role, kind, f"H1, by {fact}.", **said)

    refused = send("CRO", "STANCE", positions={"H1": "OBJECT"})
    assert refused["failure_code"] == "committee.message_refused:LINES", refused
    assert refused["detail"].startswith("You object to H1 "), refused["detail"]
    # The answer hands back the same message with the reason left to its author.
    offered = refused["next_requests"]["corrected"]["committee_message"]
    assert refused["next_action"] == "SEND_THE_CORRECTED_MESSAGE"
    assert refused["author_revision_fields"] == ["committee_message.lines.H1"]
    assert offered["positions"] == {"H1": "OBJECT"} and offered["lines"] == {"H1": None}
    reason = "Hold less: its largest customer left"
    sent = send("CRO", "STANCE", positions={"H1": "OBJECT"}, lines={"H1": reason})
    assert sent["status"] == "COMMITTEE_MESSAGE_ACCEPTED", sent
    for role in ("RISK", "ALPHA", "PM"):
        kept = send(role, "STANCE", positions={"H1": "RESERVE"})
        assert kept["status"] == "COMMITTEE_MESSAGE_ACCEPTED", kept
    pressed = send("CRO", "CHALLENGE", targets=("H1",))
    assert pressed["status"] == "COMMITTEE_MESSAGE_ACCEPTED", pressed
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    (said,) = committee.stances_on_holdings(floor).values()
    assert {s.member: (s.position, s.line) for s in said} == {
        "CRO": ("CHALLENGE", reason),
        **dict.fromkeys(("RISK", "ALPHA", "PM"), ("RESERVE", "")),
    }


@pytest.mark.proves("product_host.a_reviewer_says_why_it_would_hold_less")
def test_a_reason_that_names_an_alias_is_told_which_and_the_others_are_kept(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """regression (a quiet first use): a reason that named a score by its alias was told four times
    that it had given none. Each cause is said of its own holdings, and only those are open."""
    store, now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    first, second, third = (h["alias"] for h in floor.opened["holdings"][:3])
    against = dict.fromkeys((first, second, third), "OBJECT")
    named = floor.opened["facts"][0]["alias"]
    fine, coded = "Its debt falls due", f"Near the bottom by {named}"

    def send(**lines: str) -> dict[str, Any]:
        text = f"By {named}."
        return _operate_as(store, now, "ALPHA", "STANCE", text, positions=against, lines=lines)

    refused = send(**{second: coded, third: fine})
    none, alias = refused["detail"].split(" The reason under ")
    assert none.startswith(f"You object to {first} without telling the person why.")
    assert alias.startswith(f"{second} ({named}) holds the alias in brackets")
    offered = refused["next_requests"]["corrected"]["committee_message"]
    assert offered["lines"] == {first: None, second: None, third: fine}
    refused = send(**{first: fine, second: coded, third: fine})
    assert refused["failure_code"] == "committee.message_refused:LINES"
    assert refused["detail"].startswith(f"The reason under {second} ({named}) holds")
    assert refused["author_revision_fields"] == [f"committee_message.lines.{second}"]
    assert send(**dict.fromkeys(against, fine))["status"] == "COMMITTEE_MESSAGE_ACCEPTED"


_APART = {
    **{"kind": "CHALLENGE", "targets": ("T6",), "positions": {"T6": "OBJECT"}},
    "text": "T6 should stand as an objection. H2 is set apart as SUPPORT.",
}
_AGAINST_H1 = {"kind": "STANCE", "positions": {"T5": "OBJECT"}}


@pytest.mark.proves("product_host.a_reviewer_says_why_it_would_hold_less")
@pytest.mark.parametrize(
    ("role", "said", "owed"),
    [
        ("RISK", {"kind": "STANCE", "positions": {"T5": "OBJECT"}}, ["H1"]),
        ("RISK", {"kind": "CHALLENGE", "targets": ("T5", "H2")}, ["H1", "H2"]),
        ("RISK", {"kind": "STANCE", "positions": {"T5": "OBJECT", "H1": "SUPPORT"}}, []),
        ("CRO", {"kind": "CHALLENGE", "targets": ("T5",)}, ["H1"]),
        ("CRO", {"kind": "CHALLENGE", "targets": ("T6",)}, ["H1", "H2"]),
        ("CRO", {"kind": "REPLY", "positions": {"T5": "OBJECT"}, "reply_to": "M1"}, []),
        ("CRO", {"kind": "CHALLENGE", "targets": ("H1",)}, ["H1"]),
        ("RISK", _APART, ["H1"]),
        ("RISK", {**_AGAINST_H1, "lines": {"H1": "No cap breach shown for H1"}}, ["H1"]),
        ("RISK", {**_AGAINST_H1, "lines": {"H1": "Hold less: its debt falls due"}}, []),
        ("RISK", {"kind": "STANCE", "positions": {"T5": "RESERVE"}}, []),
        ("RISK", {"kind": "STANCE", "positions": {"T6": "OBJECT"}}, ["H1", "H2"]),
        ("ALPHA", {"kind": "REPLY", "positions": {"T5": "OBJECT"}, "reply_to": "M1"}, []),
        ("PM", {"kind": "REPLY", "positions": {"T5": "OBJECT"}, "reply_to": "M1"}, ["H1"]),
    ],
    ids=[
        "a-stance",
        "a-challenge",
        "a-company-set-apart",
        "a-challenge-on-a-company-its-stance-set-apart",
        "a-challenge-on-several-companies",
        "a-reply-that-repeats-its-stance",
        "objected-to-by-name-since",
        "a-company-a-challenge-sets-apart",
        "a-line-that-names-an-alias",
        "a-line-that-says-why",
        "a-reserve",
        "a-point-about-no-negative",
        "said-in-its-stance",
        "the-manager",
    ],
)
def test_the_companies_an_objection_must_explain(role, said, owed) -> None:
    """What is asked of a message is what the Review would show of it without a reason."""
    points = [
        {"alias": "T5", "targets": ["H1"], "kind": "HELD_WITH_ADVERSE_EVIDENCE"},
        {"alias": "T6", "targets": ["H1", "H2"], "kind": "KEPT_BY_RULE"},
    ]
    stance = {"id": "M1", "role": "ALPHA", "kind": "STANCE", "text": "T5.", "targets": []}
    stance |= {"positions": {"T5": "OBJECT"}, "lines": {"H1": "Its debt falls due"}}
    held = [{"alias": a, "name": a, "weight": 0.04} for a in ("H1", "H2")]
    opened = {"holdings": held, "tension_points": points}
    apart = {"id": "M2", "role": "CRO", "kind": "STANCE", "text": "T5.", "targets": []}
    apart |= {"positions": {"T5": "OBJECT", "H1": "SUPPORT"}, "lines": {}}
    floor = committee.Floor(UUID(int=7), "seed", opened, [stance, apart], frozenset())
    message = CommitteeMessage(**{"text": "As the points say.", **said})
    assert list(committee._unexplained(floor, role, message)) == owed
    sent = {"id": "M3", "role": role, **message.model_dump(mode="json")}
    shown = committee.stances_on_holdings(replace(floor, messages=[*floor.messages, sent]))
    mine = {h: s for h, held in shown.items() for s in held if s.member == role}
    unsaid = [h for h, s in mine.items() if s.position in AGAINST and (not s.line or h in s.line)]
    assert unsaid == owed


@pytest.mark.proves("composition.the_review_counts_the_objections_the_record_files")
@pytest.mark.parametrize("ruling", ["ADOPT", "REJECT", "FOR_THE_PERSON", None])
@pytest.mark.parametrize("by", ["RISK", "CRO"])
def test_the_review_and_the_report_name_the_same_objections(by: str, ruling: str | None) -> None:
    """RISK objects to a point on two holdings, then it or another member challenges the point and
    sets one of the two apart. Whatever became of the challenge, Review counts an objection on just
    the holdings the filed record names, and a member who set a holding apart is not against it."""
    points = [{"alias": "T6", "targets": ["H1", "H2"], "kind": "KEPT_BY_RULE"}]
    held = [{"alias": a, "name": a, "weight": 0.04} for a in ("H1", "H2")]
    said = {"targets": [], "lines": {}, "positions": {"T6": "OBJECT"}}
    messages = [
        said | {"id": "M1", "role": "RISK", "kind": "STANCE", "text": "T6 is wrong."},
        said | _APART | {"id": "M2", "role": by},
    ]
    if ruling is not None:
        ruled = {"id": "M3", "role": "PM", "kind": "RULING", "text": "Ruled.", "positions": {}}
        messages.append(said | ruled | {"reply_to": "M2", "outcome": ruling})
    opened = {"holdings": held, "tension_points": points}
    floor = committee.Floor(UUID(int=7), "seed", opened, messages, frozenset())

    filed = {
        (words["member"], alias)
        for _word, words, _text, details in committee._suggestions(floor)
        if details.get("position") == "OBJECT"
        for alias in details["holding_aliases"]
    }
    for item in committee.other_objections(floor):
        words = item["attribution_words"]
        filed |= {(words["member"], h) for h in ("H1", "H2") if h in words["holdings"]}
    shown = {
        (stance.member, holding)
        for holding, stances in committee.stances_on_holdings(floor).items()
        for stance in stances
        if stance.position in AGAINST
    }

    assert shown == filed
    assert ("RISK", "H1") in filed
    assert (("RISK", "H2") in filed) is (by == "CRO" or ruling in {"REJECT", None})


def test_the_pm_keeps_its_stance_and_its_verdict_when_a_member_falls_silent(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """requirement (COMMITTEE-PM-ORDER, the person's demo): the reveal waits for the PM's stance;
    a challenge the PM has read stays its to rule; once the discussion window passes, a silent
    member has passed (silent) and the PM's verdict closes the floor, the challenge unruled."""
    store, now = _floor(tmp_path, readback)
    for role in committee.ROLES[1:]:
        _say(store, now, role, "STANCE", positions={"H1": "OBJECT"} if role == "CRO" else {})
    now[0] += timedelta(minutes=committee.STANCE_MINUTES + 1)  # the PM held its stance
    assert _read(store, now, "PM", 0)["stage"] == "STANCES"
    _say(store, now, "PM", "STANCE")
    assert _read(store, now, "PM", 0)["stage"] == "DEBATE"
    _say(store, now, "RISK", "PASS", text="Nothing to add.")
    challenge = _say(store, now, "ALPHA", "CHALLENGE", targets=("T1",))
    seen = int(challenge[1:])
    assert _read(store, now, "PM", seen)["for_you"] == [challenge]  # still the PM's to rule
    with pytest.raises(ValueError, match=r"message_refused"):  # inside the discussion window
        _say(store, now, "PM", "VERDICT", outcome="PROCEED")

    def cro_read() -> dict[str, Any]:
        key = committee.floor_of(store, TASK).key("CRO")  # type: ignore[union-attr]
        read = Request(
            operation="COMMITTEE_READ",
            update_task_id=UUID(TASK),
            committee_role="CRO",
            committee_key=key,
        )
        session = RequestProvenance(session="child-cro")
        return committee.operate(
            store, read, now[0], provenance=session, dated=lambda: None, file_floor=lambda: None
        )

    opened = cro_read()  # a wait leads with where the floor stands and whom it waits on (#5)
    assert (opened["floor_status"], opened["waiting_on"]) == ("OPEN", ["CRO", "PM"]), opened
    turn = opened["next_requests"]  # its turn, inside the window: speak or pass, alike
    assert turn["challenge"]["committee_message"]["targets"] == ["H1"], turn
    a_pass = turn["challenge"] | {"committee_message": {"kind": "PASS", "text": "Nothing to add."}}
    assert json.dumps(a_pass["committee_message"]) in opened["detail"]
    # regression (the first daily, #12): the turn says when its window closes, and reads as a turn
    assert (
        opened["discussion_closes_at"] in opened["detail"]
        and opened["members"]["CRO"] == "TURN_OPEN"
        and opened["members"]["PM"] == "IN"  # the PM has no turn to pass (fresh-folder run)
    )
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    pm = {**a_pass, "committee_role": "PM", "committee_key": floor.key("PM")}
    opener = RequestProvenance(session=floor.opened["session"][1])
    passed = committee.operate(
        store, Request(**pm), now[0], provenance=opener, dated=lambda: None, file_floor=lambda: None
    )
    assert passed["rule"] == "ROLE" and passed["may_send"] == [
        "REPLY",
        "RULING",
        "VERDICT",
        "PERSON_ANSWER",
    ]
    assert all(kind in passed["detail"].rpartition(":")[2] for kind in passed["may_send"])
    now[0] += timedelta(minutes=committee.DISCUSSION_MINUTES + 1)
    assert _read(store, now, "PM", seen)["settled"]
    past = _ask(store, now, "PM")  # the owed ruling stays offered, the verdict beside it
    rulings = [f"rule:{challenge}:{o}" for o in sorted(committee.OUTCOMES["RULING"])]
    verdicts = [f"verdict:{o}" for o in sorted(committee.OUTCOMES["VERDICT"])]
    assert (past["next_action"], list(past["next_requests"])) == (
        "RULE_THE_CHALLENGES",
        rulings + verdicts,
    )
    expired = cro_read()  # regression (pre-release review): no turn offered past its window
    assert (expired["floor_status"], expired["waiting_on"]) == ("WINDOW_PASSED", ["PM"])
    assert "next_action" not in expired and "pass" not in expired["next_requests"], expired
    with pytest.raises(ValueError, match=r"message_refused:LATE"):  # its silence passed its turn
        _say(store, now, "CRO", "CHALLENGE", targets=("T1",))
    late = Request(**a_pass)  # a late turn is refused in its own words, with its way on
    session = RequestProvenance(session="child-cro")
    refused = committee.operate(
        store, late, now[0], provenance=session, dated=lambda: None, file_floor=lambda: None
    )
    assert refused["rule"] == "LATE" and refused["detail"], refused
    _follow(store, now, past["next_requests"]["verdict:PROCEED_WITH_NOTES"])
    closed = _read(store, now, None, 0)
    assert closed["verdict"]["outcome"] == "PROCEED_WITH_NOTES"
    floor = committee.floor_of(store, TASK)
    assert floor is not None and floor.opened["discussion_minutes"] == committee.DISCUSSION_MINUTES
    rows = committee.commentary(floor, now[0]) or []
    words = {r["attribution_word"]: r["attribution_words"] for r in rows}
    assert words[committee.PASSED_SILENT]["member"] == "CRO"
    assert words["Challenge stood unruled on {targets}"]["message"] == challenge


def test_the_report_leads_with_each_members_suggestions_on_holdings(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """requirement (committee calibration): a standing OBJECT or SUPPORT on a point leads the
    report as a suggestion on its holdings, by member and message; the person decides last."""
    store, now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    point = floor.opened["tension_points"][0]
    objection = _say(store, now, "CRO", "STANCE", positions={point["alias"]: "OBJECT"})
    support = _say(store, now, "ALPHA", "STANCE", positions={point["alias"]: "SUPPORT"})
    # regression (fresh-checkout first use): RISK objected to a point while its own words set
    # one of the point's holdings apart; the report gave RISK all three.
    multi = next(p for p in floor.opened["tension_points"] if len(p["targets"]) > 1)
    *reduced, apart = multi["targets"]
    words = (
        f"{multi['alias']}: I OBJECT; reduce {', '.join(reduced)}. {apart} is lighter, so RESERVE."
    )
    risk = _say(store, now, "RISK", "STANCE", positions={multi["alias"]: "OBJECT"}, text=words)
    _say(store, now, "PM", "STANCE")
    _say(store, now, "RISK", "PASS", text="Nothing to add.")  # Alpha keeps its turn
    # regression (the second fresh-folder run): an adopted challenge on a holding is a
    # suggestion to avoid or reduce it, never erased by its adoption.
    held = floor.opened["holdings"][0]["alias"]
    adopted = _say(store, now, "CRO", "CHALLENGE", targets=(held,), text=f"{held} lacks Evidence.")
    _say(store, now, "PM", "RULING", reply_to=adopted, outcome="ADOPT")
    _say(store, now, "PM", "VERDICT", outcome="PROCEED_WITH_NOTES")
    rows = committee.commentary(committee.floor_of(store, TASK), now[0]) or []
    led = [
        (r["position"], r["attribution_words"]["message"], r["holding_aliases"]) for r in rows[:4]
    ]
    assert led == [
        ("OBJECT", objection, point["targets"]),
        ("OBJECT", risk, reduced),
        ("OBJECT", adopted, [held]),
        ("SUPPORT", support, point["targets"]),
    ]
    assert rows[4]["attribution_word"] == "Committee verdict: {outcome}"
    assert rows[-1]["text"] == committee.NO_NUMBER
    later = committee.commentary(committee.floor_of(store, TASK), now[0] + timedelta(days=1))
    assert later == rows  # a closed floor's report never moves with the clock


@pytest.mark.proves("product_host.a_view_on_a_topic_is_no_advice_on_a_holding")
@pytest.mark.parametrize(
    ("kind", "about"),
    [
        ("TURNOVER_ABOVE_MEDIAN", False),
        ("EVIDENCE_GAP", False),
        ("HELD_WITH_ADVERSE_EVIDENCE", True),
        ("KEPT_BY_RULE", True),
        ("LARGEST_POSITION", True),
        ("LIQUIDITY_ABOVE_PARTICIPATION", True),
        ("TOP_RISK_CONTRIBUTORS", True),
    ],
)
def test_a_view_on_a_topic_is_no_advice_on_a_holding(kind: str, about: bool) -> None:
    """A position on a point about the whole book reaches only a holding its member names."""
    held = [  # H2's weight prints as 0.00%, and is held; H3 is sold
        {"alias": a, "name": name, "weight": weight, "change": 0.0}
        for a, name, weight in (("H1", "A", 0.05), ("H2", "B", 0.00003), ("H3", "C (old)", 0.0))
    ]
    names = [] if kind == "EVIDENCE_GAP" else ["H1", "H2", "H3"]
    point = {"alias": "T4", "kind": kind, "text": "A point.", "targets": names}
    every, kept = (["H1", "H2", "H3"], ["H1", "H2"]) if about else ([], [])

    def message(n: int, role: str, kind: str, text: str = "Why.", **said: Any) -> dict[str, Any]:
        typed = {"id": f"M{n}", "role": role, "kind": kind, "text": text}
        return {**typed, "targets": [], "positions": {}, "reply_to": None, **said}

    challenge = message(1, "CRO", "CHALLENGE", targets=["T4"])
    adopted = message(2, "PM", "RULING", reply_to="M1", outcome="ADOPT")
    against = message(3, "RISK", "STANCE", "T4: OBJECT for H2.", positions={"T4": "SUPPORT"})
    for messages, suggested, objected in (
        ([message(1, "PM", "STANCE", positions={"T4": "SUPPORT"})], [("SUPPORT", kept)], []),
        ([message(1, "PM", "STANCE", positions={"T4": "OBJECT"})], [("OBJECT", every)], []),
        ([challenge, adopted], [("OBJECT", every)], []),
        ([challenge], [], every),
        (  # a position of its own, by key or in its words, whatever the point is about
            [message(1, "PM", "STANCE", positions={"T4": "RESERVE", "H3": "SUPPORT"})],
            [("SUPPORT", ["H3"])],
            [],
        ),
        (
            [message(1, "PM", "STANCE", "T4: OBJECT for H2.", positions={"T4": "OBJECT"})],
            [("OBJECT", every or ["H2"])],
            [],
        ),
        ([against], [("OBJECT", ["H2"]), ("SUPPORT", kept[:1])], []),  # against its point's side
        ([challenge, adopted, against], [("OBJECT", every)], ["H2"]),
        ([challenge | {"text": "T4: OBJECT for H2."}], [], every or ["H2"]),
    ):
        opened = {"holdings": held, "tension_points": [point]}
        floor = committee.Floor(UUID(int=7), "seed", opened, messages, frozenset())
        rows = committee._suggestions(floor)
        led = [(d["position"], d["holding_aliases"]) for *_, d in rows if "position" in d]
        assert led == [one for one in suggested if one[1]]
        assert led or [row[0] for row in rows] == [committee.NO_SUGGESTION]
        named = committee.render(", ".join(objected), held)
        others = [o["attribution_words"]["holdings"] for o in committee.other_objections(floor)]
        assert others == ([named] if named else [])
        points = committee._points(floor, "CLOSED", {})
        closed = {"messages": messages, "tension_points": points, "holdings": held}
        typed = {one["id"]: one["text"] for one in messages}
        graded = [(side, list(on)) for side, _, on in _expected_suggestions(closed, typed)]
        assert graded == led  # the grader's own reading of the floor says the same


def test_a_floor_whose_pm_never_takes_its_stance_closes_at_its_time_box(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """A reveal that waits for the PM never hangs: the time box closes it, and its words say so.
    Past the stance window a silent specialist is offered no stance `_late` would refuse, and
    the reveal waits only on the PM's."""
    store, now = _floor(tmp_path, readback)
    for role in ("ALPHA", "RISK"):
        _say(store, now, role, "STANCE")
    cro, pm = _ask(store, now, "CRO"), _ask(store, now, "PM")
    assert cro["waiting_on"] == ["CRO", "PM"] and cro["next_action"] == "SEND_YOUR_STANCE"
    now[0] += timedelta(minutes=committee.STANCE_MINUTES)
    cro, pm = _ask(store, now, "CRO"), _ask(store, now, "PM")
    assert cro["waiting_on"] == pm["waiting_on"] == ["PM"]
    assert cro["next_action"] == "WAIT_FOR_THE_REVEAL" and "stance" not in cro["next_requests"]
    assert pm["next_action"] == "SEND_YOUR_STANCE" and "stance" in pm["next_requests"]
    assert pm["detail"] == committee.SEND_STANCE.format(roles="PM")
    # The PM's reopen after a lost context: its stance alone, no member left to start.
    reopened = committee.operate(
        store,
        Request(operation="COMMITTEE_OPEN", update_task_id=UUID(TASK)),
        now[0],
        provenance=RequestProvenance(vendor="claude-code", session="s-1", goal_id=str(UUID(int=7))),
        dated=lambda: (readback, EVIDENCE),
        file_floor=lambda: None,
    )
    assert (reopened["next_action"], set(reopened["next_requests"])) == (
        "SEND_YOUR_STANCE",
        {"stance"},
    )
    assert reopened["detail"] == pm["detail"]
    now[0] += timedelta(minutes=committee.FLOOR_MINUTES)
    closed = _read(store, now, None, 0)
    assert closed["stage"] == "CLOSED" and closed["verdict"]["outcome"] == "FOR_THE_PERSON"
    assert closed["verdict"]["text"] == committee.NO_PM_STANCE


def test_a_long_message_files_within_its_rows_bound_and_names_the_cut(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """requirement (REPORT-SUMMARY-BOUND): a message at its own bound, its aliases rendered wider,
    still files as a conversation row within the row's bound; the cut is named and points to the
    whole message on the floor, so the report always exports."""
    from alphalattice.interface.local_application.activity import ExternalActivityEventDocument

    store, now = _floor(tmp_path, readback)
    long = _say(store, now, "PM", "STANCE", text=" ".join(["H1"] * 1333))
    for role in committee.ROLES[1:]:
        _say(store, now, role, "STANCE")
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    rows = committee.unfiled(floor, now[0])
    documents = [ExternalActivityEventDocument.model_validate(row) for row in rows]
    cut = next(d for d in documents if d.subject["message_id"] == long).summary
    assert f"the whole message is {long}" in cut and f"committee show --update {TASK}" in cut


_CALLER = "EXTERNAL_AUTOMATION"


@pytest.mark.proves("product_host.a_roads_end_offers_its_goals_completion_whole")
@pytest.mark.parametrize(
    ("operation", "road_state", "inside"),
    [
        pytest.param("readback", "OPEN", False, id="held-readback"),
        pytest.param("readback", None, False, id="unheld-readback"),
        pytest.param("readback", "CANCELLED", False, id="ended-readback"),
        pytest.param("readback", "REVIEW_PUBLISHED", False, id="published-readback"),
        pytest.param("prepare", "OPEN", False, id="held-prepare"),
        pytest.param("prepare", "OPEN", True, id="holders-own-prepare"),
        pytest.param("prepare", None, False, id="unheld-prepare"),
        pytest.param("prepare", "REVIEW_PUBLISHED", False, id="ended-prepare"),
        pytest.param("export", "OPEN", False, id="open-road-export"),
        pytest.param("export", "CANCELLED", False, id="cancelled-road-export"),
        pytest.param("export", "REVIEW_PUBLISHED", False, id="published-road-export"),
        pytest.param("export", None, False, id="no-road-export"),
    ],
)
def test_the_update_follows_the_recorded_road(
    readback: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    road_state: str | None,
    inside: bool,
) -> None:
    """Replay the first-use update, preparation and export against its handoff and end."""
    from alphalattice.control.product_host.composition.evidence_road import EVIDENCE_REVIEW
    from alphalattice.control.product_host.composition.roads import RoadLedger
    from alphalattice.foundation.data_layer import create_data_root
    from alphalattice.foundation.data_layer.log import HostLog

    store, _ = _floor(tmp_path, readback)
    first = store.head(UUID(int=7))
    assert first is not None
    first = first.model_copy(
        update={"declaration": first.declaration.model_copy(update={"kind": "FIRST_USE"})}
    )
    store.attribute(first.goal_id, {"operation": "RESEARCH_UPDATE_RUN", "task_id": TASK})
    root = tmp_path / "road-log"
    create_data_root(root)
    with HostLog.open(root) as log:
        ledger = RoadLedger("workspace", log=lambda: log)
        road = None
        if road_state is not None:
            inputs = {"book_task_id": str(UUID(int=19))}
            road = ledger.approve(EVIDENCE_REVIEW, inputs, caller=_CALLER, wake=None, requester={})
            store.attribute(first.goal_id, {"review_road": road})
            opened = ledger.read(road)
            assert opened is not None
            ledger.amended(opened, {**inputs, "update_task_id": TASK})
            if road_state == "REVIEW_PUBLISHED":
                ledger.ended(road, "ENDED", {"status": "REVIEW_PUBLISHED"})
            elif road_state is not None and road_state != "OPEN":
                ledger.ended(road, road_state)
        run = {"operation": "ROAD_RUN", "road_id": road}
        app = SimpleNamespace(
            workspace_manifest=SimpleNamespace(purpose="RESEARCH"),
            roads=SimpleNamespace(ledger=ledger),
            review=None,
            _packages={},
            workspace_session=SimpleNamespace(workspace=tmp_path),
            dispatcher=SimpleNamespace(clock=lambda: NOW),
            goals=SimpleNamespace(
                store=store,
                first_use=lambda: first,
                attributed_goal=lambda _: None,
            ),
            _date_risk=lambda *_: {},
        )

        def completion_view(goal, caller, *, delivery_task):
            hold = _held(store, ledger, tmp_path, goal, delivery_task)
            return None if hold else {"next_requests": {}}

        app.goals.completion_view = completion_view
        _assert_update_road_answer(operation, road_state, inside, app, readback, run, monkeypatch)


def _assert_update_road_answer(
    operation: str,
    road_state: str | None,
    inside: bool,
    app: Any,
    readback: dict[str, Any],
    run: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Observe the Host's routing and completion at the delivery and acquisition seams."""
    from alphalattice.control.product_host.composition.evidence_review_application import (
        ReviewOutcome,
    )
    from alphalattice.control.product_host.composition.roads import ROAD_STEP, RoadStepContext

    host = PortfolioResearchOperations
    selector = readback["review_selector"]
    if operation == "readback":
        result = host._positions(app, dict(readback), "HUMAN")["next_requests"]
        # A day still worked out shows the one before it: nothing of it is there to review yet.
        before = {**readback, "status": "RUNNING", "publication_is_previous": True}
        assert not host._positions(app, before, "HUMAN").get("next_requests")
        if road_state == "OPEN":
            assert result == {"review": run}
        else:  # an unheld date is reviewed only through a new road on it
            assert result["review"]["road_inputs"] == {
                "update_task_id": selector["update_task_id"],
                "strategy_package_id": readback["strategy_package_id"],
            }
            assert result["evidence_state"] == {"operation": "EVIDENCE_CRO", **selector}
            assert result["evidence_preview"] == {"operation": "EVIDENCE_PREVIEW", **selector}
        return
    if operation == "prepare":
        scope = ROAD_STEP.set(RoadStepContext(run["road_id"], None) if inside else None)
        try:
            if inside:
                requests = host._positions(app, dict(readback), _CALLER)["next_requests"]
                assert requests.get("evidence_preview") == {
                    "operation": "EVIDENCE_PREVIEW",
                    **selector,
                }
                selector = {key: requests["evidence_preview"][key] for key in selector}
            app.review = SimpleNamespace(
                refresh_evidence=lambda **_: ReviewOutcome("ADMITTED", "The source was admitted."),
                review_offer=lambda chosen: {"review": run},
                said_of_its_day=_newest_day,
            )
            result = review_operations.execute(
                app,
                Request(operation="EVIDENCE_PREPARE", **selector),
                caller=_CALLER,
                read_files=None,
                agent_run=None,
                accepted_bundle=None,
            )
        finally:
            ROAD_STEP.reset(scope)
        if road_state == "OPEN" and not inside:
            assert result.get("status") == "REFUSED", result
            assert result["failure_code"] == "road.update_held"
            assert result["next_requests"] == {"review": run}
        else:
            assert result["disposition"] == "ADMITTED"
        return
    app._file_floor = lambda *_: None
    app._read_review_update = lambda *_, **__: dict(readback)
    app._delivery_parts = partial(host._delivery_parts, app)
    app._update_export = partial(host._update_export, app)
    app._export_parts = partial(host._export_parts, app)
    app._positions = lambda body, **_: body
    app.data_issues = SimpleNamespace(rule_decisions=lambda **_: {}, left_out=lambda *_, **__: [])
    app._research_history = lambda: SimpleNamespace(checkpoint=lambda _: None)
    app.data_update = None
    exported = {"status": "EXPORTED"}
    monkeypatch.setattr(research_delivery, "export_update_delivery", lambda **_: exported)
    request = Request(operation="EXPERIMENT_DELIVERY_EXPORT", **selector)
    result = host._delivery_export(app, request, _CALLER)
    if road_state == "REVIEW_PUBLISHED":
        assert result["next_action"] == "COMPLETE_THE_FIRST_USE_GOAL"
        assert "are yours, taken from the recorded evidence, never the person's" in result["detail"]
        assert result["next_requests"]["goal"]["goal_id"] == str(UUID(int=7))
    else:
        assert result == exported


@pytest.mark.proves("product_host.a_roads_end_offers_its_goals_completion_whole")
@pytest.mark.parametrize("enabled", [False, True])
def test_the_daily_committee_is_the_persons_and_the_first_use_asks_it_once(
    tmp_path: Path, readback: dict[str, Any], enabled: bool
) -> None:
    """The first use asks at opening. Daily readback keeps the choice the person relayed."""
    from alphalattice.control.product_host.composition.committee_words import DAILY_ASK
    from alphalattice.control.product_host.composition.roads import UpdateRoad

    store, now = _floor(tmp_path, readback)
    first = store.head(UUID(int=7))
    assert first is not None
    first = first.model_copy(
        update={"declaration": first.declaration.model_copy(update={"kind": "FIRST_USE"})}
    )
    road_id = str(UUID(int=19))
    roads = SimpleNamespace(
        update_road=lambda *_args, **_keywords: UpdateRoad(road_id, "ENDED", "REVIEW_PUBLISHED")
    )
    complete = {"operation": "GOAL_SUBMIT", "goal_id": str(first.goal_id), "goal_submission": {}}
    shown: list[tuple[str, str, str]] = []

    def operate(request: Request, caller: str) -> dict[str, Any]:
        shown.append((request.operation, str(request.goal_id), caller))
        return {"next_requests": {"show": {}, "complete": complete}}

    def completion_view(goal, caller, *, delivery_task):
        hold = _held(store, roads, tmp_path, goal, delivery_task)
        if hold:
            return None
        return goals.operate(Request(operation="GOAL_SHOW", goal_id=goal.goal_id), caller)

    goals = SimpleNamespace(
        store=store,
        first_use=lambda: first,
        attributed_goal=lambda _: None,
        operate=operate,
        completion_view=completion_view,
    )
    assert committee.delivery_completed(goals, TASK, {}, _CALLER) == {}
    store.attribute(first.goal_id, {"operation": "RESEARCH_UPDATE_RUN", "task_id": TASK})
    store.attribute(first.goal_id, {"review_road": road_id})
    asked = committee.delivery_completed(goals, TASK, {"status": "EXPORTED"}, _CALLER)
    assert "ask_now" not in asked and "person_questions" not in asked
    from alphalattice.interface.local_application.goals import relayed_decision
    from alphalattice.interface.local_application.portfolio_research import (
        PersonConfirmation,
        decision_hash,
    )

    choice = {"operation": "COMMITTEE_DAILY_SET", "committee_daily_enabled": enabled}
    confirmation = PersonConfirmation(
        question=DAILY_ASK,
        words="Yes, every day." if enabled else "No, just the PM's view.",
        question_code="committee.daily",
        decision_hash=decision_hash(choice),
    )
    assert relayed_decision(choice, confirmation) == confirmation.decision_hash
    # A lead once relayed its own paraphrase, and the relay could not be graded: the code
    # carries the registered words, and the Host keeps the paraphrase beside them as shown;
    # without a code a retyped question is refused by name
    paraphrase = "Should each daily update also convene the committee and its report?"
    assert relayed_decision(choice, confirmation.model_copy(update={"question": paraphrase})) == (
        confirmation.decision_hash
    )
    with pytest.raises(
        ValueError, match=r"person_confirmation\.question_code_required:committee\.daily"
    ):
        relayed_decision(
            choice, confirmation.model_copy(update={"question": paraphrase, "question_code": None})
        )
    with pytest.raises(
        ValueError, match=r"person_confirmation\.question_code_required:committee\.daily"
    ):
        relayed_decision(choice, confirmation.model_copy(update={"question_code": None}))
    from alphalattice.interface.local_application.questions import relayed_question

    assert relayed_question("COMMITTEE_DAILY_SET", "committee.daily", None) == (
        DAILY_ASK,
        "committee.daily",
    )
    # regression (fresh-folder acceptance): a lead held the goal open for this answer; the
    # question waits for the person, and the goal's completion goes on beside it.
    assert asked["next_action"] == "COMPLETE_THE_FIRST_USE_GOAL", asked
    # The report offers the completion its goal's own read gives, whole, read for its caller.
    read = {"operation": "GOAL_SHOW", "goal_id": str(UUID(int=7))}
    assert asked["next_requests"] == {"complete": complete}, asked  # no goal read beside it
    assert (
        committee.COMPLETE_HERE in asked["detail"] and committee.COMPLETE_HOW not in asked["detail"]
    )
    assert shown == [("GOAL_SHOW", str(UUID(int=7)), _CALLER)]
    goals.operate = lambda *_: {"next_requests": {"show": {}}}  # a goal that offers none
    request = Request(operation="COMMITTEE_DAILY_SET", committee_daily_enabled=enabled)

    def setting(caller: str) -> dict[str, object]:
        relay = RequestProvenance(vendor="claude-code", session="s-1", relayed=True)
        return committee.operate(
            store,
            request,
            now[0],
            provenance=relay,
            dated=lambda: None,
            file_floor=lambda: None,
            caller=caller,
            workspace=tmp_path,
            first_use_ready=lambda: app.first_use_ready_to_complete(),
        )

    assert "human" in str(setting("EXTERNAL_AUTOMATION")["failure_code"])
    assert committee.committee_daily(tmp_path) is None  # unanswered, so off
    # regression (the second fresh-folder run): the road's last answer offers its goal's completion.
    declared = {"title": "First use", "objective": "Positions.", "kind": "FIRST_USE"}
    declared["criteria"] = [{"criterion_id": "positions", "text": "The positions stand."}]
    app = GoalApplication(
        store,
        lambda: now[0],
        lambda *_: {},
        lambda _: now[0],
        {}.get,
        workspace=tmp_path,
        roads=lambda: roads,
    )
    opened = Request(operation="GOAL_OPEN", goal_declaration=declared, change_reason="Said")
    opening = app.operate(opened, "EXTERNAL_AUTOMATION")
    goal_id = opening["goal_id"]
    assert [q["code"] for q in opening["person_questions"]] == ["network.daily_updates"]
    before_review = setting("HUMAN")
    assert "goal" not in before_review["next_requests"]
    store.attribute(UUID(goal_id), {"review_road": road_id})
    answered = setting("HUMAN")
    assert answered["committee_daily"] == ("ON" if enabled else "OFF")
    assert answered["next_action"] == "COMPLETE_THE_FIRST_USE_GOAL"
    assert answered["next_requests"]["goal"] == {
        "operation": "GOAL_SHOW",
        "goal_id": str(goal_id),
    }
    record = json.loads((tmp_path / committee.DAILY_PATH).read_text("utf-8"))
    assert (record["version"], record["enabled"], record["relayed_by"]) == (
        1,
        enabled,
        "claude-code:s-1",
    )
    assert not any(
        q["code"] == "committee.daily"
        for q in app.operate(opened, "EXTERNAL_AUTOMATION").get("person_questions", [])
    )
    answered = committee.delivery_completed(goals, TASK, {"status": "EXPORTED"}, _CALLER)
    assert answered["next_action"] == "COMPLETE_THE_FIRST_USE_GOAL"  # asked, so the road ends
    assert answered["next_requests"] == {"goal": read}, answered  # none offered: its read
    assert committee.COMPLETE_HOW in answered["detail"], answered["detail"]
    # each criterion's text rides with the completion, so no read is needed to learn what it asks
    assert "`positions`: The positions stand, argued." in answered["detail"], answered["detail"]
    goals.attributed_goal = lambda _: SimpleNamespace(
        goal_id=UUID(int=8), state="OPEN", declaration=SimpleNamespace(kind="RESEARCH", criteria=())
    )
    for task in (TASK, "the-next-dates-task"):
        later = committee.delivery_completed(goals, task, {"status": "EXPORTED"}, _CALLER)
        assert later["next_action"] == "COMPLETE_THE_GOAL"
        assert "ask_now" not in later and "person_questions" not in later
        # with no completion offered, the date's words lead to its goal read, never past it
        assert (
            committee.COMPLETE_DATE in later["detail"] and committee.COMPLETE_HOW in later["detail"]
        )
        assert "comes first" not in later["detail"], later["detail"]
    # The review's Analyst reads are the same kind of standing answer: more than one bundle
    # asks the coded question until a relayed answer covers that many.
    from alphalattice.control.product_host.composition import evidence_review_bundles as reads
    from alphalattice.interface.local_application.questions import person_question

    assert "ask_now" not in reads.analyst_reads_answer(tmp_path, 1)  # one: nothing to choose
    first_use = reads.analyst_reads_answer(tmp_path, 1, require_choice=True)
    assert first_use["person_questions"][0]["analyst_reads_bundles"] == 1
    asked = reads.analyst_reads_answer(tmp_path, 14, bundle_bytes=140_000)
    question = person_question("review.analyst_reads")
    assert (asked["analyst_reads"], asked["next_requests"]) == ("UNANSWERED", {})  # no default
    displayed = asked["person_questions"][0]
    assert displayed["catalog_hash"] == question["catalog_hash"]
    assert displayed["words"] in asked["ask_now"]
    assert set(question["choices"]) == {"SUBAGENTS", "IN_SESSION"}
    assert "--bundles 14 " in asked["ask_now"][-1]
    assert asked["ask_now"][-1].endswith("--question-code review.analyst_reads")
    choice = {"operation": "ANALYST_READS_SET", "analyst_reads_mode": "IN_SESSION"}
    choice["analyst_reads_bundles"] = 14
    code, decided = "review.analyst_reads", decision_hash(choice)
    coded = confirmation.model_copy(
        update={"question": displayed["words"], "question_code": code, "decision_hash": decided}
    )
    assert relayed_decision(choice, coded) == coded.decision_hash
    with pytest.raises(ValueError, match=r"question_code_required:review\.analyst_reads"):
        relayed_decision(choice, coded.model_copy(update={"question_code": None}))
    kept = reads.set_analyst_reads(tmp_path, mode="IN_SESSION", bundles=14, relayed_by="c:s-1")
    assert (kept["analyst_reads"], kept["answered_for"]) == ("IN_SESSION", 14)
    assert "ask_now" not in reads.analyst_reads_answer(tmp_path, 14, bundle_bytes=140_000)
    too_large = reads.analyst_reads_answer(tmp_path, 14, bundle_bytes=301_000)
    assert set(too_large["person_questions"][0]["choices"]) == {"SUBAGENTS"}
    again = reads.analyst_reads_answer(tmp_path, 15, bundle_bytes=150_000)
    assert again["analyst_reads"] == "IN_SESSION" and "--bundles 15 " in again["ask_now"][-1]
    (tmp_path / reads.ANALYST_READS_PATH).write_text('{"mode": "SUBAGENTS"}', "utf-8")
    assert reads.analyst_reads_answer(tmp_path, 2)["analyst_reads"] == "UNANSWERED"  # not its own


_FIRST_USE_ANSWER = {"mode": "SUBAGENTS", "answered_for": 4, "estimated_minutes": 2}
_STANDING = "The person's standing choice, given "


@pytest.mark.proves("product_host.analyst_reads_stand_for_the_workspace")
@pytest.mark.parametrize(
    ("before", "bundles", "size", "changes", "reads", "standing"),
    [
        ("first-use", 3, 400_000, None, "SUBAGENTS", "in first use: fresh Analyst subagents"),
        ("first-use", 5, 400_000, ["bundle count"], "SUBAGENTS", "in first use"),
        ("first-use", 3, 800_000, ["estimated reading time"], "SUBAGENTS", "in first use"),
        ("first-use", 3, None, ["estimated reading time"], "SUBAGENTS", "in first use"),
        ("lone-agent", 3, 400_000, ["reading method"], "SUBAGENTS", "in first use"),
        ("renewed", 5, 400_000, None, "SUBAGENTS", "for an earlier review: fresh Analyst"),
        ("withdrawn", 2, 100_000, None, "IN_SESSION", "as the workspace setting: the lead"),
        ("sealed-before", 3, 400_000, ["review"], "SUBAGENTS", None),
        ("sealed-own-review", 3, 400_000, None, "SUBAGENTS", None),
        ("sealed-in-session-before", 3, 100_000, ["review"], "IN_SESSION", None),
        ("sealed-in-session-own-review", 3, 100_000, None, "IN_SESSION", None),
    ],
    ids=[
        "within-limits",
        "past-bundle-count",
        "past-reading-time",
        "unmeasured",
        "an-app-without-helpers",
        "renewed-past-a-limit",
        "withdrawn",
        "sealed-before",
        "sealed-own-review",
        "sealed-in-session-before",
        "sealed-in-session-own-review",
    ],
)
def test_a_later_review_reads_the_standing_analyst_answer_within_its_limits(
    tmp_path: Path,
    before: str,
    bundles: int,
    size: int | None,
    changes: list[str] | None,
    reads: str,
    standing: str | None,
) -> None:
    """A standing Analyst-read answer covers a later review within its measured limits, and
    past one it asks once, naming it. A yes to helpers covers no app that starts none."""
    from alphalattice.control.product_host.composition import evidence_review_bundles as kept
    from alphalattice.interface.local_application.questions import AnalystReadLimit

    opening, daily = f"first-use:{UUID(int=5)}", str(tmp_path / "daily-review")
    own = f"bundles:{committee.bundle_slot(daily)}"
    if before.startswith("sealed"):  # the earlier format: answered for one review, no standing
        sealed = {"schema": "review-analyst-reads", "version": 1, "relayed_by": "c:s-1"}
        earlier = before in {"sealed-before", "sealed-in-session-before"}
        sealed |= _FIRST_USE_ANSWER | {"review": opening if earlier else own}
        if "in-session" in before:
            sealed["mode"] = "IN_SESSION"
        sealed["review_answers"] = {sealed["review"]: dict(sealed)}
        (tmp_path / kept.ANALYST_READS_PATH).parent.mkdir(parents=True)
        (tmp_path / kept.ANALYST_READS_PATH).write_text(json.dumps(sealed), encoding="utf-8")
    else:
        question = {"analyst_review": opening, "analyst_reads_bundles": 4}
        question |= {"analyst_reads_estimated_minutes": 2, "analyst_reads_standing": True}
        limit = AnalystReadLimit.from_question(question)  # as the first-use question issues it
        kept.set_analyst_reads(tmp_path, mode="SUBAGENTS", bundles=4, relayed_by="c", issued=limit)
    if before == "renewed":  # the person says yes to a renewal past the bundle count
        renewal = kept.analyst_reads_answer(
            tmp_path, 5, bundle_bytes=400_000, bundle_directory=str(tmp_path / "earlier")
        )["person_questions"][0]
        assert renewal["analyst_reads_standing"] is True, renewal
        assert "stands for later reviews" in renewal["words"], renewal["words"]
        issued = AnalystReadLimit.from_question(renewal)
        kept.set_analyst_reads(tmp_path, mode="SUBAGENTS", bundles=5, relayed_by="c", issued=issued)
    if before == "withdrawn":  # the person turns it through its setting
        kept.set_analyst_reads(tmp_path, mode="IN_SESSION", bundles=2, relayed_by="c:s-1")
    vendor = "agent" if before == "lone-agent" else "claude-code"
    asking = REQUEST_PROVENANCE.set(RequestProvenance(vendor=vendor, session="s-1"))
    try:
        answer = kept.analyst_reads_answer(
            tmp_path, bundles, bundle_bytes=size, bundle_directory=daily
        )
    finally:
        REQUEST_PROVENANCE.reset(asking)
    assert answer["analyst_reads"] == reads, answer
    if changes is None:
        assert "ask_now" not in answer and "person_questions" not in answer, answer
    else:
        (asked,) = answer["person_questions"]  # once, naming the limit the offer passes
        assert asked["analyst_reads_changes"] == changes, asked
        assert not kept.analyst_question_covered(tmp_path, asked)  # the folder's read asks it
        assert (set(asked["choices"]) == {"IN_SESSION"}) == (before == "lone-agent")
    if standing is None:  # an answer for one review is no standing choice
        assert "standing_choice" not in answer, answer
    else:
        assert answer["standing_choice"].startswith(_STANDING + standing), answer


def test_a_silent_member_reads_not_addressed_when_the_time_boxes_end(
    tmp_path: Path, readback: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Time boxes reveal stances, then leave unruled points for the person."""
    store, now = _floor(tmp_path, readback)
    _say(store, now, "PM", "STANCE")
    now[0] += timedelta(minutes=11)
    state = _read(store, now, None, 0)
    assert state["stage"] == "DEBATE" and state["members"]["ALPHA"] == "NOT_ADDRESSED"
    # Each silent specialist may still challenge or reply, and `settled` waits on its turn, so
    # the floor names it and its read offers that turn, never a pass its missing stance refuses.
    alpha = _ask(store, now, "ALPHA")
    assert alpha["waiting_on"] == ["ALPHA", "RISK", "CRO"]
    assert alpha["next_action"] == "TAKE_YOUR_DISCUSSION_TURN"
    assert set(alpha["next_requests"]) == {"challenge"}
    assert _ask(store, now, "PM")["next_action"] == "WAIT_FOR_THE_TURNS"
    # A research update's published review offers the floor opened on its publication, as it
    # stands: open, then its report; another kind of update has none to open.
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    selector = dict(floor.opened["selector"])

    first: list[Any] = [None]  # the workspace's first-use goal, once one is opened
    has_open_goal = True
    completion = {"operation": "GOAL_SUBMIT", "goal_submission": {"outcome": None}}

    def offered(read: dict[str, Any], kind: str = ADVANCEMENT_TASK_KIND) -> dict[str, Any]:
        review: dict[str, Any] = {"state": "REVIEW_PUBLISHED", "next_requests": {}}
        review["review_publication_hash"] = "r" * 64
        tasks = SimpleNamespace(task=lambda _: SimpleNamespace(task_kind=kind))
        host = SimpleNamespace(
            goals=SimpleNamespace(
                store=store,
                clock=lambda: now[0],
                first_use=lambda: first[0],
                attributed_goal=lambda _: store.head(UUID(int=7)) if has_open_goal else None,
                operate=lambda *_: {"next_requests": {"complete": completion}},
            ),
            workspace_session=SimpleNamespace(task_control_registry=tasks, workspace=tmp_path),
        )
        book = SimpleNamespace(request_fields=lambda: read)
        return committee.offer(host, review, book, "EXTERNAL_AUTOMATION")

    opened = offered(selector)
    assert opened["next_requests"]["committee"]["operation"] == "COMMITTEE_OPEN"
    assert offered(selector, kind="portfolio_update")["next_requests"] == {}
    with pytest.raises(ValueError, match=r"message_refused:TURN"):  # no stance to pass from
        _say(store, now, "ALPHA", "PASS", text="Nothing to add.")
    assert {p["state"] for p in state["tension_points"]} == {"OPEN"}
    now[0] += timedelta(minutes=30)
    closed = _read(store, now, None, 0)
    assert closed["stage"] == "CLOSED" and closed["verdict"]["outcome"] == "FOR_THE_PERSON"
    assert (closed["members"]["PM"], closed["members"]["ALPHA"]) == ("IN", "NOT_ADDRESSED")
    ended, earlier = offered(selector), offered({**selector, "update_publication_hash": "e" * 64})
    assert ended["next_requests"] == {"committee_report": closed["delivery"]}
    # No floor on the earlier publication, a daily date, the setting unanswered: its goal ends.
    assert not {"next_action"} & {*opened, *ended} and earlier["next_action"] == "COMPLETE_THE_GOAL"
    assert committee.CONVENES["FLOOR"] in opened["detail"]
    # requirement (COMMITTEE-DAILY-SETTING): unanswered, the PM's view with the committee offered;
    # the person's no, the PM's view with none offered; the person's yes, or the first use's own
    # date, convenes it.
    assert earlier["next_requests"]["committee"] == opened["next_requests"]["committee"]
    other = {**selector, "update_publication_hash": "e" * 64}
    committee.set_daily(tmp_path, enabled=True, relayed_by="claude-code:s-1")
    assert committee.CONVENES["DAILY"] in offered(other)["detail"]
    committee.set_daily(tmp_path, enabled=False, relayed_by="claude-code:s-1")
    viewed = offered(other)
    assert viewed["next_action"] == "COMPLETE_THE_GOAL"
    assert "PM's view" in viewed["detail"] and "final message" in viewed["detail"]
    # regression (r15's Daily): an offer relayed to the person took a yes to the date as a yes to
    # the committee, so the person's no offers none.
    assert "committee" not in viewed["next_requests"]
    assert committee.DAILY_VIEW[True] in viewed["detail"]
    # regression (the first daily): a date's road ends at the PM's view or the committee's report,
    # and each offers the Session's open goal's completion, as the first use's last answer does.
    read = {"operation": "GOAL_SHOW", "goal_id": str(UUID(int=7))}
    # regression (a lead's Daily): the PM's view offers the goal's completion whole, and no goal
    # read beside it, so the lead fills it through a file instead of reading the goal first.
    assert "goal" not in viewed["next_requests"]
    assert viewed["next_requests"]["complete"] == completion
    assert committee.COMPLETE_HERE in viewed["detail"]
    assert "ACHIEVED, PARTLY_ACHIEVED or NOT_ACHIEVED" in viewed["detail"]
    assert "MET, NOT_MET or NOT_ASSESSED" in viewed["detail"]
    has_open_goal = False
    without_goal = offered(other)
    assert "next_action" not in without_goal
    # regression (12-23): a date with no committee ended with no report offered, so the person got
    # its positions as JSON.
    report = {"operation": "EXPERIMENT_DELIVERY_EXPORT", "review_publication_hash": "r" * 64}
    assert without_goal["next_requests"] == {"report": report | other}
    assert viewed["next_requests"]["report"] == earlier["next_requests"]["report"] == report | other
    assert committee.DAILY_VIEW[True] in without_goal["detail"]
    assert committee.DAILY_REPORT in without_goal["detail"] and "report" in viewed["detail"]
    committee.set_daily(tmp_path, enabled=True, relayed_by="claude-code:s-1")  # turned on again
    assert offered(other)["next_requests"]["committee"] == opened["next_requests"]["committee"]
    committee.set_daily(tmp_path, enabled=False, relayed_by="claude-code:s-1")
    has_open_goal = True
    goals = SimpleNamespace(
        store=store,
        first_use=lambda: None,
        attributed_goal=lambda _: store.head(UUID(int=7)),
        operate=lambda *_: {"next_requests": {}},
    )
    reported = committee.delivery_completed(goals, TASK, {"status": "EXPORTED"}, _CALLER)
    assert (
        reported["next_action"] == "COMPLETE_THE_GOAL" and reported["next_requests"]["goal"] == read
    )
    first[0] = SimpleNamespace(goal_id=UUID(int=7))
    store.attribute(UUID(int=7), {"operation": "RESEARCH_UPDATE_RUN", "task_id": TASK})
    assert committee.CONVENES["FIRST_USE"] in offered(other)["detail"]

    def unreadable(*_: Any) -> None:
        raise ValueError("goal.attribution_invalid")

    with monkeypatch.context() as patched:  # a corrupt goal record
        patched.setattr(committee, "thread_of", unreadable)
        named = offered(selector)
    assert named["next_requests"] == {} and named["committee_unreadable"]
    assert {p["state"] for p in closed["tension_points"]} == {"NOT_ADDRESSED"}
    with pytest.raises(ValueError, match=r"message_refused:CLOSED"):
        _say(store, now, "ALPHA", "STANCE")
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    rows = committee.commentary(floor, now[0])
    assert rows and [r["text_word"] for r in rows if "text_word" in r] == [
        committee.NO_SUGGESTION + ".",
        closed["verdict"]["text"],
        *["Not addressed."] * 3,
        committee.NO_NUMBER,
    ]


def test_only_the_leads_superseded_refusal_is_offered_its_published_committee(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lead's stale or ambiguous refusal on its Task's reviewed publication offers the
    committee, its code kept; a member's, a transient, another publication's do not."""
    from alphalattice.control.product_host.composition.evidence_review_delivery import (
        EvidenceReviewDelivery,
    )

    book = {"update_task_id": TASK, "update_publication_hash": "p" * 64}
    book["position_basis"] = "CONDITIONAL_ESTIMATE"
    standing: list[Any] = [{"status": "REVIEWED", "review_publication_hash": "r" * 64}]
    report = {"operation": "EXPERIMENT_DELIVERY_EXPORT", **standing[0], **book}
    del report["status"]

    def read(_delivery: Any, _selector: Any) -> Any:
        if isinstance(standing[0], Exception):
            raise standing[0]
        return standing[0]

    monkeypatch.setattr(EvidenceReviewDelivery, "review_standing", read)
    tasks = SimpleNamespace(task=lambda _: SimpleNamespace(task_kind=ADVANCEMENT_TASK_KIND))
    host = SimpleNamespace(
        review=None,
        research_updates=SimpleNamespace(
            produced=lambda task, name: (task, name) == (UUID(TASK), "p" * 64)
        ),
        goals=SimpleNamespace(
            store=goal_store(tmp_path, "workspace"),
            clock=lambda: NOW,
            first_use=lambda: None,
            attributed_goal=lambda _: open_goal[0],
            operate=lambda *_: {"next_requests": {}},  # the goal's read, offering no completion
        ),
        workspace_session=SimpleNamespace(task_control_registry=tasks, workspace=tmp_path),
    )
    open_goal: list[Any] = [None]
    committee.set_daily(tmp_path, enabled=True, relayed_by=None)  # the person's daily yes

    def way(code: str, lead: bool = True, **fields: Any) -> dict[str, Any]:
        refused = {"status": "REFUSED", "failure_code": code, "message": "Tell your lead."}
        refused["next_action"] = "TELL_YOUR_LEAD"
        return committee.lead_way(host, {**book, **fields}, lead, "EXTERNAL_AUTOMATION", refused)

    offered = way("agent_bundle.preparation_stale")
    assert (offered["failure_code"], offered["message"], offered["next_action"]) == (
        "agent_bundle.preparation_stale",
        committee.LEAD_PUBLISHED,
        "SEND_THE_OFFERED_REQUEST",
    )
    assert offered["next_requests"]["committee"]["update_task_id"] == TASK
    # The person's daily no: the PM's view goes on in the review's words, the committee unnamed,
    # with no request to attach, or with the Session goal's completion.
    committee.set_daily(tmp_path, enabled=False, relayed_by=None)
    viewed = way("agent_bundle.preparation_stale")
    assert (viewed["failure_code"], viewed["next_action"], viewed["next_requests"]) == (
        "agent_bundle.preparation_stale",
        "SEND_THE_OFFERED_REQUEST",
        {"report": report},
    )
    assert committee.DAILY_VIEW[True] in viewed["message"]
    assert committee.LEAD_PUBLISHED not in viewed["message"]
    open_goal[0] = SimpleNamespace(
        goal_id=UUID(int=7), state="OPEN", declaration=SimpleNamespace(kind="RESEARCH", criteria=())
    )
    completing = way("agent_bundle.preparation_stale")
    assert completing["next_action"] == "COMPLETE_THE_GOAL"
    assert list(completing["next_requests"]) == ["report", "goal"]
    assert committee.DAILY_VIEW[True] in completing["message"]
    open_goal[0] = None
    committee.set_daily(tmp_path, enabled=True, relayed_by=None)
    kept = [
        way("EVIDENCE_REFRESH_IN_PROGRESS"),  # transient: its own words and way
        way("REFUSED_EVIDENCE_SELECTION_AMBIGUOUS", lead=False),  # a member, or no thread
        way("agent_bundle.preparation_stale", update_publication_hash="q" * 64),
    ]
    standing[0] = {"status": "NOT_REVIEWED"}
    kept.append(way("REFUSED_EVIDENCE_SELECTION_AMBIGUOUS"))
    standing[0] = OSError("store unreadable")
    kept.append(way("agent_bundle.preparation_stale"))
    assert [k["next_action"] for k in kept] == ["TELL_YOUR_LEAD"] * 5
    previous = {"review_selector": book, "review_standing": {"status": "REVIEWED"}}
    previous |= {"publication_is_previous": True, "next_requests": {}}
    assert committee.update_offer(host, dict(previous), "EXTERNAL_AUTOMATION") == previous


def test_a_members_request_counts_toward_its_floors_open_goal_and_never_overrides_a_named_one(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """requirement (the second member review, 2026-10-15): only while the floor's goal is open."""
    store, now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    fields = ("committee_key", "committee_role", "agent_role", "task_id", "update_task_id")
    risk = {"operation": "COMMITTEE_SUBMIT", "update_task_id": TASK, "committee_role": "RISK"}
    prepare = {"operation": "AGENT_BUNDLE_PREPARE", "agent_role": "RISK", "task_id": TASK}

    def join(request: dict[str, Any], held: Any = None, named: str | None = None) -> tuple:
        asked = SimpleNamespace(**{**dict.fromkeys(fields), "bundle_directory": None, **request})
        member, goal = committee.member_goal(
            store, asked, held, SimpleNamespace(goal_id=named), now[0]
        )
        return member, getattr(goal, "goal_id", goal)

    seven = UUID(int=7)
    assert join(risk | {"committee_key": floor.key("RISK")}, "mine") == (True, seven)
    assert join(risk | {"committee_key": floor.key("PM")}, "mine") == (True, "mine")
    assert join(risk | {"committee_role": "PM", "committee_key": floor.key("PM")}, "mine") == (
        False,
        "mine",
    )
    assert join(risk | {"committee_key": floor.key("RISK")}, "named", "x") == (False, "named")
    assert join(prepare) == (True, seven) and join(prepare, "mine") == (False, "mine")
    now[0] += timedelta(days=30)  # the floor's time box has closed it
    assert join(prepare) == (False, None)
    head = store.head(seven)
    assert head is not None
    store.head = lambda _goal: head.model_copy(update={"state": "COMPLETE"})  # type: ignore[method-assign]
    assert join(risk | {"committee_key": floor.key("RISK")}, "mine") == (False, "mine")


def test_a_floor_message_is_a_goal_conversation_row_for_its_member(
    tmp_path: Path, readback: dict[str, Any], recording_history: str
) -> None:
    """Floor rows retain member, session and reply-recipient identities for Team."""
    store, now = _floor(tmp_path, readback)
    opened = committee.floor_of(store, TASK)
    assert opened is not None
    blind = committee.context(opened, now[0])
    assert (blind["stage"], blind["verdict"]) == ("STANCES", None)
    _stances(store, now)
    challenge = _say(store, now, "RISK", "CHALLENGE", targets=("H1",))
    _say(store, now, "PM", "RULING", reply_to=challenge, outcome="ADOPT")
    other = {"input_channel": committee.CHANNEL, "message_id": "M6", "reference": str(UUID(int=12))}
    store.attribute(UUID(int=7), other)  # another update's floor filed its own M6
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    ruling = committee.unfiled(floor, now[0])[-1]["subject"]
    expected = ("M6", "research_lead", "s-1")
    assert (ruling["message_id"], ruling["role"], ruling["native_agent_id"]) == expected
    assert ruling["recipient_id"] == "child-risk"
    legacy = replace(
        floor, opened={k: v for k, v in floor.opened.items() if k != "member_sessions"}
    )
    old = {k: v for k, v in floor.messages[2].items() if k != "author_session"}
    assert committee.floor_row(legacy, old)["subject"]["native_agent_id"] == "s-1:alphalattice_risk"
    assert ruling["input_channel"] == "PRODUCT_COMMITTEE"
    dissent = _say(store, now, "CRO", "CHALLENGE", targets=("H1",), text="H1 lacks Evidence.")
    _say(store, now, "PM", "RULING", reply_to=dissent, outcome="REJECT")
    asked = _say(store, now, "RISK", "CHALLENGE", targets=("T2",))
    handed = _say(store, now, "PM", "RULING", reply_to=asked, outcome="FOR_THE_PERSON")
    _say(store, now, "PM", "PERSON_ANSWER", reply_to=handed, text="Cap at 5%.")
    _say(store, now, "PM", "VERDICT", outcome="PROCEED_WITH_NOTES")
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    observer = WorkspaceActivity(
        workspace=tmp_path,
        workspace_id=recording_history,
        gate=WorkspaceMutationGate(),
        instance="committee-fixture",
        clock=lambda: now[0],
    )
    for row in committee.unfiled(floor, now[0]):
        row["subject"]["goal_id"] = str(floor.goal_id)
        observer.admit_external_event(ExternalActivityEventDocument.model_validate(row))
    page = observer.read_external(ExternalActivityReadQuery())
    observer.close()
    body = committee.state(floor, None, 0, now[0])
    assert [m["row"] for m in body["messages"]] == committee.unfiled(floor, now[0])
    assert committee.context(floor, now[0]) == {
        "goal_id": str(floor.goal_id),
        "update_task_id": TASK,
        "review_selector": readback["review_selector"],
        "native_host": "claude-code",
        "native_session_id": "s-1",
        "stage": "CLOSED",
        "verdict": body["verdict"],
        "specialists": ["alphalattice_alpha", "alphalattice_risk", "alphalattice_committee_cro"],
    }
    assert set(blind) == set(committee.context(floor, now[0]))
    fixture = tmp_path / "committee-reader.json"
    payload = {"pages": [page], "reads": {"/api/committee": body}, "committee": body}
    fixture.write_text(json.dumps(payload), encoding="utf-8")
    modules = (
        Path(__file__).resolve().parents[3]
        / "src/alphalattice/interface/local_application/assets/workbench-source/js/app"
    )
    script = (
        Path(__file__).resolve().parents[3]
        / "tests/portfolio_strategy_lab"
        / "workbench_team_readback.cjs"
    )
    args = [str(script), str(modules), str(fixture), "s-1"]
    result = run_node(args, capture_output=True, text=True, timeout=30)
    assert result is not None and result.returncode == 0, result.stderr if result else ""


def test_a_roles_bundle_carries_its_view_of_a_dates_positions(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """requirement (the bundles): a specialist bundle on a date's update holds the role's view of
    the positions, and while a floor is open, its route with its key as the one final action."""
    alpha = committee.role_lines("ALPHA", readback, EVIDENCE, None, NOW) or []
    assert any("scores at formation" in line for line in alpha)
    assert any(
        "Observed through" in line
        for line in committee.role_lines("DATA", readback, EVIDENCE, None, NOW) or []
    )
    assert committee.role_lines("CRO", readback, EVIDENCE, None, NOW) is None  # review bundle
    store, _now = _floor(tmp_path, readback)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    cro = committee.role_lines("CRO", readback, EVIDENCE, floor, NOW) or []
    assert any("No Evidence stands" in line for line in cro)
    absent = [f for f in floor.opened["facts"] if f["source"] == "absence"]  # words; code apart
    assert absent and all(f["state"] in {"PENDING", "UNAVAILABLE"} for f in absent)
    assert not any(f["state"] in f["text"] for f in absent)
    at, route = "2026-09-10T23:56:21.531000+00:00", "ACCEPT_WITH_LIMITS"
    standing = {"status": "REVIEWED", "published_at": at, "cro": {"route": route}}
    reviewed = committee.role_lines(
        "CRO", {**readback, "review_standing": standing}, {}, floor, NOW
    )
    said = next(line for line in reviewed or [] if "now: reviewed" in line)
    assert at in said and f"CRO route {committee.status_word(route)}" in said
    way = committee.route("CRO", floor, NOW, workspace=tmp_path) or ()
    assert f"--role CRO --key {floor.key('CRO')}" in way[1] and "only final action" in way[-1]
    for action, option, value in (
        ("submit", "--file", "<message.yaml>"),
        ("wait", "--seen", "<seen>"),
    ):
        offered_command = re.search(rf"`([^`]+ committee {action} [^`]+)`", way[1])
        assert offered_command is not None, way
        lexer = shlex.shlex(offered_command[1], posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        assert list(lexer)[-2:] == [option, value]
    assert "general subagent" not in way[-1].lower()
    assert committee.route("CRO", None, NOW, workspace=tmp_path) is None
    directory = Path("bundle with spaces 文")
    from alphalattice.interface.local_application import native_setup

    project = Path(__file__).resolve().parents[3]
    agents = {
        "ALPHA": "alphalattice_alpha",
        "RISK": "alphalattice_risk",
        "CRO": "alphalattice_committee_cro",
    }
    assert committee.context(floor, NOW)["specialists"] == list(agents.values())
    for role, agent in agents.items():
        for host in ("codex", "claude-code"):
            assert committee.bundle_agent_type(role) == agent in native_setup._roles(host, project)
        offered = committee.route(role, floor, NOW, str(directory), workspace=tmp_path)
        assert offered is not None
        command = re.search(r"`([^`]+ committee submit [^`]+)`", offered[1])
        assert command is not None
        assert shlex.split(command[1])[-2:] == [
            "--file",
            (directory.absolute() / "message.yaml").as_posix(),
        ]
        assert "<message.yaml>" not in offered[1]
    with pytest.raises(ValueError, match=r"^agent_bundle.role_unknown:UNREGISTERED$"):
        committee.bundle_agent_type("UNREGISTERED")
    with pytest.raises(ValueError, match=r"^agent_bundle.role_unknown$"):
        Request(operation="AGENT_BUNDLE_PREPARE", agent_role="UNREGISTERED", task_id=UUID(TASK))

    exited = [{**h, "weight": 0.0} for h in floor.opened["holdings"]]
    emptied = replace(floor, opened={**floor.opened, "holdings": exited})
    assert any(
        "no name" in line for line in committee.role_lines("RISK", readback, {}, emptied, NOW) or []
    )

    first, later = UUID(TASK), UUID(int=12)
    publication = PortfolioUpdatePublication.model_validate(readback["publication"])
    later_publication = PortfolioUpdatePublication.create(
        **(dict(publication) | {"plan_hash": "c" * 64})
    )
    later_book = {
        **readback,
        "task_id": str(later),
        "publication": later_publication.model_dump(mode="json"),
        "review_selector": {
            **readback["review_selector"],
            "update_task_id": str(later),
            "update_publication_hash": later_publication.review_name,
        },
    }
    later_store, _ = _floor(tmp_path / "advanced", later_book)
    books = {first: readback, later: later_book}
    verified = []

    def verify(task_id, *, publication_hash=None):
        verified.append((task_id, publication_hash))
        return books[task_id]

    def final_names(task_id):
        value = PortfolioUpdatePublication.model_validate(books[task_id]["publication"])
        return value.content_hash, value.review_name

    app = SimpleNamespace(
        readbacks=VerifiedReadbacks(),
        review=SimpleNamespace(said_of_its_day=_newest_day),
        workspace_manifest=SimpleNamespace(purpose="RESEARCH"),
        research_updates=SimpleNamespace(readback=verify, final_names=final_names),
        updates=object(),
        dispatcher=SimpleNamespace(clock=lambda: NOW),
        goals=SimpleNamespace(store=store),
        roads=SimpleNamespace(prepared_bundle=lambda _: None),
        _date_risk=lambda *_: {},
        _file_floor=lambda *_: None,
        workspace_session=SimpleNamespace(
            workspace=tmp_path,
            task_control_registry=SimpleNamespace(
                task=lambda task_id: SimpleNamespace(
                    task_kind=ADVANCEMENT_TASK_KIND,
                    lifecycle=TaskLifecycle.SUCCEEDED,
                    record_hash=canonical_hash(str(task_id)),
                    input=SimpleNamespace(input_schema_id=SCHEMA, payload={"plan": {}}),
                ),
                work_items=lambda _: (),
                daily_health=lambda _: None,
            ),
        ),
    )
    host = PortfolioResearchOperations
    app._dated = partial(host._dated, app)
    app._entry_night = partial(pytest.fail, "a bundle prepare reads no entered night")
    app._advancement_readback = partial(host._advancement_readback, app)
    app._research_update_way = partial(host._research_update_way, app)
    app._read_review_update = partial(host._read_review_update, app)

    def read(request):
        if request.operation == "RESEARCH_UPDATE_READBACK":
            answer = host._research_update_readback(app, request.task_id)
            assert answer["daily_health"]["task_id"] == str(request.task_id)
            assert "daily_health" not in books[request.task_id]
            return host._positions(app, answer)
        assert request.operation == "EVIDENCE_CRO"
        return review_operations.execute(app, request, **caller)

    def current_standing(_, selector, *, read_update, day):
        assert day is None, label  # no page asks
        exact = selector.update_publication_hash
        origin = read_update(selector.update_task_id, exact)
        assert PortfolioUpdatePublication.model_validate(origin["publication"]).names(exact), label
        standing_reads.append((selector.update_task_id, status))
        return status

    def current_generation(selector, *_args, **_kwargs):
        assert selector.update_task_id == task_id, label
        generation_reads.append(generation)
        return generations[generation]

    app.execute = read
    app.evidence_cro = current_generation
    caller = {"caller": "HUMAN", "read_files": None, "agent_run": None, "accepted_bundle": None}
    rebuilt = {**EVIDENCE, "explanation": "Read the rebuilt generation's Evidence gaps."}
    generations = {"original": EVIDENCE, "rebuilt": rebuilt}
    generation_reads, standing_reads, binding_reads = [], [], []
    app._session_binding = lambda *session: binding_reads.append(session)
    specialist = copy_context()
    specialist.run(REQUEST_PROVENANCE.set, RequestProvenance(vendor="codex", session="child-risk"))
    readings = {}
    with (
        patch.object(EvidenceReviewDelivery, "review_standing", current_standing),
        patch.object(EvidenceReviewBundles, "agent_bundle", return_value=None),
        patch.object(
            EvidenceReviewBundles,
            "prepare_agent_bundle",
            lambda _, **given: {
                "view": given["view"],
                "directory": given["directory"],
                "selector": given["selector"],
            },
        ),
    ):
        for index, (told, task_id, role, generation, status, read_count) in enumerate(
            (
                ("same sealed book ALPHA", first, "ALPHA", "original", {}, 1),
                ("same sealed book RISK", first, "RISK", "original", {}, 1),
                ("advanced book", later, "ALPHA", "original", {}, 2),
                ("review re-ask", later, "CRO", "original", standing, 2),
                ("new generation", later, "CRO", "rebuilt", standing, 2),
            ),
            1,
        ):
            app.goals.store = store if task_id == first else later_store
            explicit = str(directory) if told == "advanced book" else None
            request = Request(
                operation="AGENT_BUNDLE_PREPARE",
                task_id=task_id,
                agent_role=role,
                bundle_directory=explicit,
            )
            actual = specialist.run(review_operations.execute, app, request, **caller)
            chosen = app.workspace_session.workspace / "output" / "review" / str(task_id)
            expected = explicit or str((chosen / role.lower()).resolve())
            assert actual["directory"] == expected, told
            assert len(verified) == read_count, told
            assert len(standing_reads) == len(generation_reads) == index, told
            assert standing_reads[-1] == (task_id, status) and generation_reads[-1] == generation
            assert "review_standing" not in books[task_id], told
            readings[told] = actual["view"]

        book_directories = []
        for result_hash in (fixture_digest("a"), fixture_digest("b"), fixture_digest("a")):
            selected = Request(
                operation="AGENT_BUNDLE_PREPARE",
                task_id=later,
                agent_role="ALPHA",
                result_hash=result_hash,
            )
            ready = specialist.run(review_operations.execute, app, selected, **caller)
            book_directories.append(Path(ready["directory"]))
        one, another, again = book_directories
        assert one.parent == another.parent == (chosen / "alpha").resolve()
        assert one != another and one == again

        from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector

        books_by_default = [BookSelector(result_hash=fixture_digest(name)) for name in ("a", "b")]
        defaults = iter([*books_by_default, books_by_default[0]])
        app.review._review_selector = lambda _: next(defaults)
        implicit = Request(
            operation="AGENT_BUNDLE_PREPARE",
            task_id=later,
            agent_role="ANALYST",
            evidence_unit_id="u01",
        )
        first_default, second_default, repeated = [
            specialist.run(review_operations.execute, app, implicit, **caller) for _ in range(3)
        ]
        assert [first_default["selector"], second_default["selector"]] == books_by_default
        assert first_default["directory"] != second_default["directory"]
        assert repeated["directory"] == first_default["directory"]

        absent = UUID(int=123)
        unknown = Request(
            operation="AGENT_BUNDLE_PREPARE",
            task_id=absent,
            agent_role="RISK",
            bundle_directory=str(directory),
        )
        app.goals.attributed_goal = lambda _: None
        app.goals.clock = lambda: NOW
        app.goals.relayed = lambda *_: None
        app.goals.identify_relay = lambda request, *_: (request, None)
        app.roads = SimpleNamespace(asks=None)
        app._autobind = app._name_goal = lambda *_: None
        app._network = lambda: {}
        app._execute_observed = lambda request, **_: review_operations.execute(
            app, request, **caller
        )
        registry = app.workspace_session.task_control_registry
        with (
            patch.object(registry, "task", side_effect=TaskNotFoundError(absent)) as missing,
            patch.object(cli_contract, "refusal_words", wraps=cli_contract.refusal_words) as words,
        ):
            refused = host._execute_request(app, unknown, caller="HUMAN", agent_execution=None)
        missing.assert_called_once_with(absent)
        words.assert_called_once_with("committee.update_task_unknown", workspace=None, now=None)
        assert refused.get("failure_code") == "committee.update_task_unknown"
        assert refused["next_action"] == "NAME_AN_EXISTING_UPDATE_TASK"
        assert "`alphalattice task list`" in refused["detail"]
    assert any(at in line for line in readings["review re-ask"] or ())
    assert readings["new generation"] != readings["review re-ask"]
    assert not binding_reads
    held = len(verified)  # the held book answers a review's name and its store's alike
    for name in (later_publication.review_name, later_publication.content_hash):
        app._advancement_readback(later, publication_hash=name)
    assert len(verified) == held


def test_the_risk_member_reads_the_dates_predicted_risk(tmp_path: Path, readback: dict) -> None:
    """requirement: the RISK view and a tension point carry the date's predicted risk, dated, and
    its largest contributors, or why none stands."""
    held = committee.holdings(readback)
    top = {"listing_id": held[0]["listing_id"], "weight": held[0]["weight"], "share": 0.21}
    risk = {
        "risk_status": "EVALUATED",
        "risk_as_of": "2026-09-09",
        "sessions_before_the_positions": 0,
        "volatility_per_session": 0.011,
        "volatility_annualized": 0.1746,
        "systematic_share": 0.6,
        "top_contributors": [top],
        "covered_weight": 1.0,
    }
    record = {
        **readback,
        "publication": {
            **readback["publication"],
            "risk_status": "NOT_EVALUATED_FOR_THIS_PROPOSAL",
        },
        "date_risk": risk,
    }
    view = committee.role_lines("RISK", record, EVIDENCE, None, NOW)
    assert view is not None and all(f in view[1] for f in ("1.10%", "17.5%", "H1 21%"))
    assert "Dated" in view[1] and "evaluated." in view[1].split("Historical")[0]
    linked = committee.status_word("NOT_EVALUATED_FOR_THIS_PROPOSAL")
    assert linked in view[1].split("Historical")[1] and linked.islower()  # words, not its code
    kinds = [(p["kind"], p["targets"]) for p in committee.tension_points(held, EVIDENCE, risk)]
    assert ("TOP_RISK_CONTRIBUTORS", ["H1"]) in kinds
    manifest = ResearchWorkspaceManifest.create(
        workspace_id="w",
        default_strategy_package_id="BALANCED",
        default_score_source_mode="HISTORICAL_ARRAY_REPLAY",
        strategy_artifacts=(),
    )
    positions = portfolio_update_positions(
        PortfolioUpdatePublication.model_validate(readback["publication"])
    )
    absent = date_risk(tmp_path, manifest, None, readback, positions)
    assert absent["reason"] == "risk_research.installed_risk_surface_absent"
    gap = committee.tension_points(held, EVIDENCE, absent)
    assert any(p["kind"] == "RISK_GAP" and absent["reason"] in p["text"] for p in gap)


@pytest.mark.proves("product_host.a_chinese_viewer_reads_company_names_beside_the_record")
def test_a_chinese_viewer_reads_company_names_beside_the_same_records(
    tmp_path: Path, readback: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The viewer's language names companies beside a delivery or a book, never in its record."""
    positions = portfolio_update_positions(
        PortfolioUpdatePublication.model_validate(readback["publication"])
    )
    share = {"basis": "estimate", "weight": "50%", "change": "1"}
    told: list[Any] = []  # the names a data fault's sentences are given
    parts = {
        "request": Request(
            operation="EXPERIMENT_DELIVERY_EXPORT",
            update_task_id=UUID(TASK),
            update_publication_hash=readback["review_selector"]["update_publication_hash"],
            position_basis="CONDITIONAL_ESTIMATE",
        ),
        "readback": {
            **readback,
            "html": readback["html"].replace("<body>", "<title>Positions</title><body>", 1),
            "schedule": positions.schedule.model_dump(mode="json"),
            "position_rows": [row | share for row in ROWS],
            "date_risk": {"state": "NOT_EVALUATED", "reason": "risk.not_recorded"},
        },
        "committee": None,
        "companies": ENGLISH,
        "read_left_out": lambda *, names, **_: told.append(names) or [],
        "workspace": report_workspace(tmp_path),
    }
    recorded = export_update_delivery(**parts, review=None)
    assert told == [ENGLISH], "one page gives a company one name"
    monkeypatch.setattr(company_name_display, "company_names", lambda *_: ENGLISH)
    held = [{"listing_id": row["listing_id"], "ticker": row["name"], "name": None} for row in ROWS]
    host = "127.0.0.1:9000"
    web = LocalWebApplication(allowed_hosts=frozenset({host}))

    @web.route("POST", "/api/research/delivery", mutates=True)
    def _delivery(_query: Any, _payload: Any) -> object:
        # Its review only maps a listing to its issuer here: the delivery names no publication.
        return export_update_delivery(**parts, review=reviewer())

    @web.route("GET", "/api/workbench/portfolio")
    def _book(_query: Any, _payload: Any) -> object:
        return company_name_display.show_portfolio_holdings(
            {"holdings": held}, lambda: tmp_path, reviewer
        )

    def browser(method: str, path: str, language: str) -> dict[str, Any]:
        sent = b"{}" if method == "POST" else b""
        headers = {
            "Host": host,
            "Origin": f"http://{host}",
            "Content-Type": "application/json",
            "Content-Length": str(len(sent)),
            cli_contract.LANGUAGE_HEADER: language,
            SESSION_HEADER: web.session_token,
            "Cookie": f"{SESSION_COOKIE}={web.session_token}",
        }
        admitted = web.preflight(method=method, target=path, headers=headers)
        assert isinstance(admitted, AdmittedRequest)
        received = web.dispatch(admitted, sent)
        assert received.status == 200, received.body
        answer: dict[str, Any] = json.loads(received.body)
        return answer

    english, chinese = (browser("POST", "/api/research/delivery", at) for at in ("en", "zh"))
    kept = json.loads(saved_answer_json(chinese))
    shown = chinese.pop("presentation")
    assert english == chinese == kept == json.loads(json.dumps(recorded, default=str))
    assert shown["companies"] == BY_LISTING
    assert CHINESE["AAPL"] in shown["html"] and ENGLISH["AAPL"] not in shown["html"]
    assert ENGLISH["TWO"] in shown["html"], "a company with no Chinese name keeps its own"
    # The page speaks its reader's language too, alone in the Workbench as in the file it saves.
    assert 'lang="en"' in recorded["html"][:60] and 'lang="zh-CN"' in shown["html"][:60]
    token = cli_contract.BROWSER_LANGUAGE.set("zh")
    try:
        assert delivery_page(**parts, review=reviewer()) == shown["html"]
    finally:
        cli_contract.BROWSER_LANGUAGE.reset(token)
    asked = {"operation": "EXPERIMENT_DELIVERY_EXPORT", "update_publication_hash": "named"}
    page = report_page(tmp_path, asked, {**chinese, "presentation": shown})
    assert Path(page["report_page"]["file"]).read_text("utf-8") == shown["html"]

    english, chinese = (browser("GET", "/api/workbench/portfolio", at) for at in ("en", "zh"))
    assert chinese.pop("presentation") == {"companies": BY_LISTING}
    assert english.pop("presentation") == {
        "companies": {row["listing_id"]: ENGLISH[row["name"]] for row in ROWS}
    }
    assert chinese == english == {"holdings": held}


@pytest.mark.proves("product_host.a_chinese_viewer_reads_company_names_beside_the_record")
def test_an_ordinary_read_opens_no_review_to_name_a_company() -> None:
    """A command that asks in Chinese keeps the book's and the preview's records as they are."""
    book, preview = {"holdings": ROWS}, {"market": {"listings": ROWS}}
    token = REQUEST_LANGUAGE.set("zh")
    try:
        cold = partial(pytest.fail, "the ordinary read opened the review")
        assert company_name_display.show_portfolio_holdings(book, cold, cold) is book
        company_name_display.show_preparation(preview, "HUMAN", cold)
    finally:
        REQUEST_LANGUAGE.reset(token)
    assert preview == {"market": {"listings": ROWS}}


def test_a_dates_delivery_carries_the_closed_floor_as_its_commentary(
    tmp_path: Path, readback: dict[str, Any]
) -> None:
    """The date's delivery retains its positions and attributed floor commentary."""
    from alphalattice.control.data_platform.data_decision_rule import OBSERVATIONS_KEPT
    from alphalattice.control.product_host.data_preparation.remediation import (
        kept_observation_rows,
    )

    request = Request(
        operation="EXPERIMENT_DELIVERY_EXPORT",
        update_task_id=UUID(TASK),
        update_publication_hash=readback["review_selector"]["update_publication_hash"],
        position_basis="CONDITIONAL_ESTIMATE",
    )
    positions = portfolio_update_positions(
        PortfolioUpdatePublication.model_validate(readback["publication"])
    )
    facts = {
        "html": readback["html"].replace("<body>", "<title>Positions</title><body>", 1),
        "schedule": positions.schedule.model_dump(mode="json"),
        "position_rows": [],
        "date_risk": {"state": "NOT_EVALUATED", "reason": "risk.not_recorded"},
    }
    store, now = _floor(tmp_path, readback)
    _stances(store, now)
    _say(store, now, "PM", "VERDICT", outcome="PROCEED")
    # Closes the rule's precision kept are disclosed from the floor as from the goal.
    kept = {"operation": ADJUSTED_PRECISION, "decided_by": "RULE", "task_id": TASK}
    kept |= {"listing_ids": ["L1"], "largest_relative_differences": [5e-7], "rule_hash": "r"}
    kept |= {"adjustment_segments": [[["2026-07-27", "2026-07-29", 0.99]]]}
    split = ["2026-07-30", "2016-01-04", "2026-07-29", 0.5, 2.0, "h"]  # ex-date, span, factors
    kept |= {"raw_rebases": [[split]]}
    store.attribute(UUID(int=7), kept)
    # ...and the rows and blocks the update's observations kept as stored, by its snapshot.
    snapshot = "5" * 64
    retained = {"operation": OBSERVATIONS_KEPT, "decided_by": "RULE", "task_id": TASK}
    retained |= {"observation_snapshot_hash": snapshot, "kept_rows": [["L1", "h", 3, 4e-7]]}
    retained |= {"kept_blocks": [0, 2], "rebase_agreement": [1e-6, 1e-12]}
    store.attribute(UUID(int=7), retained)
    floor = committee.floor_of(store, TASK)
    assert floor is not None
    context = committee.context(floor, now[0])
    said = committee.commentary(floor, now[0])
    assert said is not None
    decided: dict[str, Any] = {}
    row = {"listing_id": "L1", "symbol": "ONE", "option_id": ADJUSTED_PRECISION}
    row |= {"raw_rebases": split, "caveat": "Its bars were scaled by the split's factor."}
    shown = {"words": "The rule decided.", "decided": [row]}

    published_list, later_list = "a" * 64, "b" * 64
    active_list = [published_list]
    populations = {published_list: (470, 469), later_list: (472, 471)}

    def read(*, manifest_revision: str | None = None, **seen: Any) -> dict[str, Any]:
        decided.update(seen)
        source, effective = populations[manifest_revision or active_list[0]]
        return {
            **shown,
            **kept_observation_rows(seen["retained"], {}),
            "source_population": source,
            "effective_population": effective,
        }

    delivered = export_update_delivery(
        request=request,
        readback={**readback, **facts, "committee_context": context},
        review=None,
        committee=said,
        read_data_decisions=read,
        floor=floor,
        companies={name: f"{name} Company" for name in readback["listing_labels"].values()},
        workspace=report_workspace(tmp_path, "TRYOUT"),
    )
    assert '<html lang="en"' in delivered["html"]
    # With no sentence of the person's own, the page speaks the language their command named.
    token = REQUEST_LANGUAGE.set("zh")
    try:
        chinese = export_update_delivery(
            request=request,
            readback={**readback, **facts, "committee_context": context},
            review=None,
            committee=said,
            workspace=report_workspace(tmp_path, "TRYOUT"),
        )
    finally:
        REQUEST_LANGUAGE.reset(token)
    assert '<html lang="zh' in chinese["html"]
    # The person's own sentence decides, whatever language the short lines were written in; the
    # line on a holding a member objects to stays as it was written.
    against = {"holdings": "H1 (ONE, 1%)", "member": "ALPHA", "message": "M1"}
    objection = {**said[0], "position": "OBJECT", "attribution_words": against}
    for sentence, line, language in (("持仓", "Old", "zh"), ("Positions", "旧仓位", "en")):
        spoken = export_update_delivery(
            request=request,
            readback={**readback, **facts, "committee_context": context},
            review=None,
            committee=[{**objection, "lines": {"H1": line}}, *said[1:]],
            goal_store=SimpleNamespace(
                persons_words={UUID(int=7): sentence}.get, attributed=lambda _: ()
            ),
            workspace=report_workspace(tmp_path),
        )
        assert f'<html lang="{language}' in spoken["html"] and line in spoken["html"]
    # With none, the short lines are nearer the person than the command: it speaks as they do.
    lined = export_update_delivery(
        request=request,
        readback={**readback, **facts, "committee_context": context},
        review=None,
        committee=[{**said[0], "lines": {"H1": "旧仓位排名靠后"}}, *said[1:]],
        workspace=report_workspace(tmp_path, "TRYOUT"),
    )
    assert '<html lang="zh' in lined["html"]
    # In the Workbench its reader's language decides, beside the delivery as it is sealed: our own
    # words change with it, and the author's line stays as it was written.
    for reader, ours, theirs in (("zh", "zh", "Old"), ("en", "en", "旧仓位")):
        token = BROWSER_LANGUAGE.set(reader)
        try:
            seen = export_update_delivery(
                request=request,
                readback={**readback, **facts, "committee_context": context},
                review=None,
                committee=[{**objection, "lines": {"H1": theirs}}, *said[1:]],
                workspace=report_workspace(tmp_path),
            )
        finally:
            BROWSER_LANGUAGE.reset(token)
        page = seen["presentation"]["html"]
        assert f'<html lang="{ours}' in page and theirs in page
        assert f'<html lang="{ours}' not in seen["html"]
    assert decided["kept"] == (
        ("L1", "r", 5e-7, (("2026-07-27", "2026-07-29", 0.99),), (tuple(split),)),
    )
    assert decided["retained"] == ((snapshot, (("L1", "h", 3, 4e-7),), (0, 2), (1e-6, 1e-12)),)
    page = delivered["html"]  # the person's page names the kept rows and blocks
    assert_tryout_page(page)
    assert delivered["sections"]["positions"]["value"]["html"] == facts["html"]
    assert all(text in page for text in ("Observations kept as stored", snapshot, "2016-01-04"))
    assert delivered["committee_context"] == context
    # Through the Host's read path, a closed floor: either name exports the same sealed report.
    host, publication = PortfolioResearchOperations, readback["publication"]
    registry = SimpleNamespace(
        task=lambda task_id: SimpleNamespace(
            task_kind=ADVANCEMENT_TASK_KIND,
            lifecycle=TaskLifecycle.SUCCEEDED,
            record_hash=canonical_hash(str(task_id)),
            input=SimpleNamespace(input_schema_id=SCHEMA, payload={"plan": {}}),
        ),
        work_items=lambda _: (),
    )
    scores = [SimpleNamespace(component_id=c) for c in ("G2_R0_TREND", "G6_R0_FAST_REBOUND")]
    app = SimpleNamespace(
        readbacks=VerifiedReadbacks(),
        review=None,
        updates=SimpleNamespace(publication_manifest_revision=lambda _: published_list),
        research_updates=SimpleNamespace(
            readback=lambda *_, **__: {**readback, **facts},
            final_names=lambda _: (publication["content_hash"], publication["publication_hash"]),
        ),
        dispatcher=SimpleNamespace(clock=lambda: now[0]),
        goals=SimpleNamespace(store=store),
        data_issues=SimpleNamespace(rule_decisions=read, left_out=lambda *_, **__: []),
        _research_history=lambda: SimpleNamespace(checkpoint=lambda _: None),
        data_update=None,
        _date_risk=lambda *_: facts["date_risk"],
        _file_floor=lambda *_: None,
        workspace_session=SimpleNamespace(workspace=tmp_path, task_control_registry=registry),
        _packages={readback["strategy_package_id"]: SimpleNamespace(component_plan=scores)},
    )
    for name in (
        "_read_review_update",
        "_advancement_readback",
        "_positions",
        "_delivery_parts",
        "_update_export",
        "_export_parts",
    ):
        setattr(app, name, partial(getattr(host, name), app))
    names = (publication.get("publication_hash"), publication["content_hash"])
    assert names[0] == request.update_publication_hash and names[1] != names[0]
    app.roads = SimpleNamespace(ledger=None)
    with patch.object(committee, "delivery_completed", lambda _g, _t, answer, _c, **_: answer):
        exports = [
            host._delivery_export(app, replace(request, update_publication_hash=name), "HUMAN")
            for name in names
        ]
        original_clock = now[0]
        opened = positions.schedule.entry_open_at
        now[0] = opened - timedelta(minutes=1)
        before_entry = host._delivery_export(app, request, "HUMAN")
        active_list[0] = later_list
        now[0] = opened + timedelta(days=1)
        reopened = host._delivery_export(app, request, "HUMAN")
        active_list[0], now[0] = published_list, original_clock
        assert (
            before_entry["data_decisions"]["effective_population"],
            reopened["data_decisions"]["effective_population"],
            reopened["export_hash"] == before_entry["export_hash"],
        ) == (469, 469, True)
        # What the schedule said of itself as it admitted a day is in that session's report alone.
        admitted = {"authority": SCHEDULE, "operation": "RESEARCH_UPDATE_RUN"}
        told = {"notices": {"schedule_decides": {"cases": 10, "share": "2%"}}}
        store.attribute(UUID(TASK), {**admitted, **told, "session": "2026-01-02"})
        assert host._delivery_export(app, request, "HUMAN") == exports[0]
        store.attribute(
            UUID(TASK), {**admitted, **told, "session": publication["observed_through"]}
        )
        scheduled = [
            host._delivery_export(app, replace(request, update_publication_hash=name), "HUMAN")
            for name in names
        ]
    entry = positions.schedule.entry_session
    reviewed = entry + timedelta(days=1)
    replaced = {
        "entry_session": reviewed.isoformat(),
        "replaced": [
            {"entry_session": entry.isoformat(), "review_selector": readback["review_selector"]}
        ],
    }
    app.research_updates.readback = lambda *_, **__: {**readback, **facts, "update": replaced}
    app.readbacks = VerifiedReadbacks()
    with patch.object(
        committee,
        "delivery_completed",
        side_effect=lambda _goals, _task, answer, _caller: {
            **answer,
            "detail": committee.COMPLETE_DATE,
            "next_action": "COMPLETE_THE_GOAL",
        },
    ) as complete:
        earlier = host._delivery_export(app, request, "HUMAN")
    assert earlier["detail"] == str(worded("evidence_review.day_was_replaced")).format(
        asked=entry.isoformat(), newest=reviewed.isoformat()
    )
    assert earlier["sections"]["evidence_cro"]["status"] == "NOT_SELECTED"
    complete.assert_not_called()

    assert scheduled[0] == scheduled[1] and scheduled[0]["export_hash"] != exports[0]["export_hash"]
    assert scheduled[0]["schedule_notices"]["schedule_decides"]["cases"] == 10
    assert exports[0] == exports[1] and exports[0]["commentary"] == said
    # Its summary carries the person's digest, read from the export's own positions and verdict.
    value, verdict = exports[0]["sections"]["positions"]["value"], context["verdict"]
    held, exits = value["position_rows"], [row["name"] for row in value["exit_rows"]]
    summary = dict(exports[0]["summary"])
    top = summary.pop("top_holdings")  # ranked by exact weight, its own rows: ties stay exact
    weights = sorted((float(row["weight"][:-1]) for row in held), reverse=True)[:5]
    assert all(row in held for row in top) and [float(r["weight"][:-1]) for r in top] == weights
    assert summary == {
        "section_status": {"positions": "PRESENT", "evidence_cro": "NOT_SELECTED"},
        "position_basis": value["basis"],
        "positions_count": len(held),
        "held_weight": "100.00%",
        "exits_count": len(exits),
        "exits": exits,
        "entry_session": value["schedule"]["entry_session"],
        "holding_end_session": value["schedule"]["holding_end_session"],
        "committee_verdict": {"outcome": "PROCEED", "notes": verdict["text"]},
    }
    with pytest.raises(AuthoringError, match=r"^research_delivery\.update_subject_mismatch$"):
        export_update_delivery(
            request=replace(request, position_basis="OBSERVED_RESEARCH_ENTRY"),
            readback={**readback, **facts, "committee_context": context},
            review=None,
            committee=said,
            workspace=report_workspace(tmp_path),
        )
    assert delivered["commentary_provenance"]["attribution"] == "COMMITTEE_FLOOR"
    # A floor opened on a published review offers the report that carries it.
    reviewed = {**readback, "review_standing": {"status": "REVIEWED"}}
    reviewed["review_standing"]["review_publication_hash"] = "c" * 64
    store, now = _floor(tmp_path / "reviewed", reviewed, workspace="reviewed")
    assert _read(store, now, None, 0)["delivery"]["review_publication_hash"] == "c" * 64
    assert delivered["commentary"] == said
    assert delivered["sections"]["positions"]["value"] == {
        "html": readback["html"],
        "basis": request.position_basis,
        **facts,
    }

    # The four figures in Luna's delivered review, with the read weight smaller
    # than the weight read or checked. Only the chosen publication is replayed.
    coverage = {
        "reviewed_ending_weight_coverage": 0.60860,
        "nothing_filed_ending_weight_coverage": 0.38266,
        "unreached_ending_weight_coverage": 0.00874,
        "nothing_filed_window_days": 30,
    }
    review_hash = "c" * 64
    analysis_hash = "b" * 64
    finding = {"finding_handle": "F", "summary": "A rule ended contracts.", "direction": "ADVERSE"}
    finding |= {"affected_entities": ["ORCL"], "supporting_span_handles": ["SPAN-C01-R01"]}
    finding |= {"topic": "LEGAL", "structure": "SUPPORTED"}
    span = {
        "span_handle": "SPAN-C01-R01",
        "revision_label": "0001341439-26-000001",
        "excerpt": "Ended.",
    }
    span |= {"document_type": "10-Q", "published_at": "2026-09-01T00:00:00Z"}
    review_export = {
        "claim": "An exact historical review.",
        "review": {
            "publication": {
                "publication_hash": review_hash,
                "published_at": (now[0] - timedelta(days=2)).isoformat(),
            },
            "dossier": {
                "coverage": coverage,
                "findings": [finding],
                "evidence_as_of": (now[0] - timedelta(days=2)).isoformat(),
                "issuers": [
                    PortfolioReviewDossierIssuer(
                        entity_id="UNQUOTED",
                        tickers=("UNQUOTED",),
                        ending_weight=0.1,
                        signed_change=0.0,
                        transition="HELD",
                        weight_rank=2,
                        exposure_band=ExposureBand.HIGH,
                        selection_reason="ending weight",
                        review_state="EXECUTED_NO_FINDINGS",
                    ).model_dump(mode="json")
                ],
            },
            "recommendation": {
                "route": "ACCEPT_WITH_LIMITS",
                "review_state": "PARTIAL",
                "issuer_conclusions": [
                    IssuerConclusion(
                        entity_id="UNQUOTED",
                        exposure_band=ExposureBand.HIGH,
                        finding_count=0,
                        adverse_issue_count=0,
                        conclusion="NO_FINDING_IN_SCOPE",
                    ).model_dump(mode="json")
                ],
                "evidence_expires_at": (now[0] - timedelta(days=1)).isoformat(),
            },
            "receipt": {"actor_submission": {}, "submission": {"material_issues": []}},
        },
        "evidence": {"publication": {"source_snapshot_hash": "s"}, "verified_spans": [span]},
    }
    # Its one cited filing, as the review's own acquisition recorded it.
    filing = SimpleNamespace(cik="0001341439", accession="0001341439-26-000001")
    filing.document_name = "orcl-10q.htm"
    acquired = SimpleNamespace(acquisition=SimpleNamespace(documents=(filing,)))
    documents = tuple(
        SimpleNamespace(entity_id=entity, semantic_handle=f"DOC-{entity}", character_count=100)
        for entity in ("ORCL", "UNQUOTED")
    )
    delivered_spans = tuple(
        SimpleNamespace(
            entity_id=entity,
            document_handle=f"DOC-{entity}",
            span_handle=handle,
            character_start=start,
            character_end=stop,
            table_view=None,
        )
        for entity, handle, start, stop in (
            ("ORCL", "SPAN-C01-R01", 0, 20),
            ("ORCL", "SPAN-C01-R02", 15, 60),
            ("UNQUOTED", "SPAN-C01-R03", 0, 100),
        )
    )
    access = SimpleNamespace(
        span_set_hash="a" * 64,
        request_hash="request",
        retrieval_generation_hash="generation",
        query_program_hash="program",
        delivered_span_handles=("SPAN-C01-R01", "SPAN-C01-R02", "SPAN-C01-R03"),
    )
    span_set = SimpleNamespace(
        request_hash=access.request_hash,
        retrieval_generation_hash=access.retrieval_generation_hash,
        spans=delivered_spans,
    )
    analysis = SimpleNamespace(
        publication=SimpleNamespace(publication_hash=analysis_hash, analysis_policy_hash="policy"),
        lineage=SimpleNamespace(
            snapshot=acquired,
            document_set=SimpleNamespace(documents=documents),
            access_receipt=access,
            analyst_receipt=SimpleNamespace(dropped=()),
            cro_package=SimpleNamespace(verified_spans=delivered_spans[:1]),
        ),
    )
    artifacts = AlternativeEvidenceArtifactStore(tmp_path)
    issuers = SimpleNamespace(entries=(), registry_hash="issuers")
    app.review = SimpleNamespace(clock=lambda: now[0], artifacts=artifacts, registry=issuers)
    read_view = (review_export, None, (analysis,))
    with (
        patch.object(artifacts, "load", return_value=span_set) as load_spans,
        patch.object(
            EvidenceReviewDelivery, "verified_read_view", return_value=read_view
        ) as replay,
        patch.object(
            EvidenceReviewDelivery,
            "review_standing",
            return_value={"status": "REVIEWED", "review_publication_hash": review_hash},
        ),
        patch.object(committee, "delivery_completed", lambda _g, _t, answer, _c, **_: answer),
    ):
        report = host._delivery_export(
            app, replace(request, review_publication_hash=review_hash), "HUMAN"
        )
    assert replay.call_args.args[1] == review_hash
    # A caller that has read the committee hands it to every part, the review's own book too.
    subject = (request.update_task_id, str(request.update_publication_hash))
    stood = committee.published_floor(app.goals.store, str(subject[0]), subject[1])
    with (
        patch.object(committee, "thread_of", side_effect=AssertionError("read again")),
        patch.object(portfolio_operations_dispatch, "company_names", lambda *stored: stored),
    ):
        parts = host._delivery_parts(
            app, request, now[0], positions=lambda body, **_: body, floor=lambda *_: stood
        )
        assert parts["read_update"](*subject)["committee_context"]["goal_id"] == str(stood.goal_id)
    assert parts["floor"] is stood and parts["committee"] == said
    # Its names come from what is stored, and its scores are named as the strategy orders them.
    assert parts["companies"] == (tmp_path, issuers)
    assert list(parts["scores"].values()) == ["trend", "rebound"]
    page = report["html"]
    assert label(page, "reading_partial").format(share=60) in page
    assert f"{label(page, 'clean')}</b> UNQUOTED" in page
    assert load_spans.call_args.args[:2] == ("resolved-span-sets", access.span_set_hash)
    assert "review_coverage" in report["summary"]
    reported = report["summary"]["review_coverage"]
    assert {name: (part["label"], part["value"]) for name, part in reported.items()} == {
        "reviewed_ending_weight": ("Filings reviewed (ending weight)", "60.860%"),
        "accounted_ending_weight": ("Read or checked (ending weight)", "99.126%"),
    }
    address = "https://www.sec.gov/Archives/edgar/data/1341439/000134143926000001/orcl-10q.htm"
    assert f'href="{address}"' in report["html"]
    # Its Evidence ran out a day ago, a day after it was published: the review still stands.
    assert "Review expired" not in report["html"]
    for part in reported.values():
        assert f"<dt>{part['label']}</dt><dd>{part['value']}</dd>" in report["html"]
    assert delivered["selection"] == {
        "operation": "EXPERIMENT_DELIVERY_EXPORT",
        **readback["review_selector"],
    }
    assert (
        worded(said[0]["attribution_word"]).format(outcome=worded("Proceed")) in delivered["html"]
    )


_NIGHT_HELD = [
    {"alias": "H1", "name": "ONE", "listing_id": "a", "weight": 0.5, "change": 0.0},
    {"alias": "H2", "name": "TWO", "listing_id": "b", "weight": 0.3, "change": 0.0},
    {"alias": "H3", "name": "OUT", "listing_id": "c", "weight": 0.0, "change": 0.0},
]


_BOTH_FLAT = "H1 ONE +0.000% (+0.00%), H2 TWO +0.000% (+0.00%); not measured: none."
_DELAY_CASES = {
    "a-gap": (
        {"a": (100.0, 80.0), "b": (100.0, 101.0)},
        (),
        "moved the entered book -9.700% over 2 names; largest H1 ONE -10.000% (-20.00%), "
        "H2 TWO +0.300% (+1.00%); not measured: none.",
    ),
    "no-gap": ({"a": (100.0, 100.0), "b": (50.0, 50.0)}, (), "+0.000% over 2 names; largest "),
    "a-name-without-an-outcome": (
        {"a": (100.0, 102.0), "b": (100.0, None)},
        (),
        "moved the entered book +1.000% over 1 names; largest H1 ONE +1.000% (+2.00%); "
        "not measured: H2.",
    ),
    "a-dividend-in-the-night": (
        {"a": (100.0, 98.0), "b": (100.0, 100.0)},
        (("a", "CASH_DIVIDEND", None, 2.0),),
        _BOTH_FLAT,
    ),
    "a-split-in-the-night": (
        {"a": (100.0, 50.0), "b": (100.0, 100.0)},
        (("a", "SPLIT", 2.0, None),),
        _BOTH_FLAT,
    ),
    "another-action-in-the-night": (
        {"a": (100.0, 100.0), "b": (100.0, 60.0)},
        (("b", "SPIN_OFF", None, None),),
        "not measured: H2.",
    ),
    "no-name-measured": (
        {"a": (100.0, None), "b": (100.0, None)},
        (),
        "is measured for no entered name; not measured: H1, H2.",
    ),
    "no-snapshot": (None, (), "is measured for no entered name; not measured: H1, H2."),
}


def _sealed_night(prices, actions):
    """A stand-in for the update's sealed observations: a formation close and an entry open."""
    formation, entry = date(2026, 12, 4), date(2026, 12, 7)
    bars = [
        SimpleNamespace(session_date=day, listing_id=listing, open=price, close=price)
        for listing, (close, opened) in prices.items()
        for day, price in ((formation, close), (entry, opened))
        if price is not None
    ]
    events = [
        SimpleNamespace(
            listing_id=listing,
            effective_date=entry,
            action_kind=kind,
            new_shares_per_old_share=ratio,
            cash_amount=cash,
        )
        for listing, kind, ratio, cash in actions
    ]
    return SimpleNamespace(ordered_listing_ids=tuple(prices), bars=bars, actions=events)


@pytest.mark.proves("product_host.the_pm_reads_the_books_delay_from_close_to_open")
@pytest.mark.parametrize("case", tuple(_DELAY_CASES), ids=tuple(_DELAY_CASES))
def test_the_pm_reads_the_books_delay_from_close_to_open(case: str) -> None:
    """The PM reads the entered book's delay from its sealed observations, naming each unmeasured
    name, never a zero."""
    prices, actions, expected = _DELAY_CASES[case]
    schedule = {"formation_session": "2026-12-04", "entry_session": "2026-12-07"}
    weights = {"a": 0.5, "b": 0.3, "c": 0.0}
    sealed = None if prices is None else _sealed_night(prices, actions)
    night = committee_materials.entry_night(sealed, schedule, weights)
    ((key, values),) = committee_materials._delay(night, _NIGHT_HELD)
    text = committee_materials._FACTS[key][2].format(**values)
    assert committee_materials._FACTS[key][0] == "PM.change"
    assert key == ("delay_unmeasured" if "measured for no" in expected else "delay")
    assert expected in text, text
    assert text.startswith("Delay, one part of implementation shortfall: the 2026-12-04 close")
    other = "Its other parts, trading cost and the value of missed trades, are not measured."
    assert text.endswith(other)
    ((absent, words),) = committee_materials._delay(None, _NIGHT_HELD)
    assert committee_materials._FACTS[absent][2].format(**words).endswith(other)
    assert fact_findings([{"alias": key, "text": text}]) == []


def test_each_committee_fact_holds_to_its_own_data() -> None:
    """regression (the final confirmation's Run A and the demo, 2026-10-16): the held fact listed
    tranche-held ranks as kept by the exit line, the moves read today's scores as the session
    before, and the coverage total was not its named parts."""
    rank = {"a": 36, "b": 70, "c": 71, "d": 90}
    c = {"alias": "C3", "mine": set(rank), "score": {}, "was": {}, "rank": rank, "curve": []}
    alias = {k: f"H{i}" for i, k in enumerate(rank, 1)}
    said = dict(committee_materials._component_values(c, alias, 35, 70, [], 0.0))
    assert (said["rule"]["kept"], said["rule"]["tranche"]) == ("H1 36, H2 70", "H3 71, H4 90")
    today, before = (
        SimpleNamespace(schedule=SimpleNamespace(formation_session=d))
        for d in ("2026-09-10", "2026-09-09")
    )
    history = [SimpleNamespace(pending_proposal=p) for p in (before, today)]
    assert committee_materials._previous_proposal(today, history) is before
    split = {"nothing_filed_window_days": 30} | {
        f"{part}_ending_weight": value
        for part, value in (("reviewed", "10.861%"), ("nothing_filed", "88.628%"))
    }
    split["unreached_ending_weight"] = "0.511%"
    scope = {"whole_book_reviewed_weight": "100.000%", "minimum_required_weight": "50.000%"}
    coverage = dict(committee_materials._coverage(scope, split))
    assert coverage["scope"]["together"] == "99.489%"
    shown = [(k, v) for k, v in [*said.items(), *coverage.items()] if v]
    facts = [{"alias": k, "text": committee_materials._FACTS[k][2].format(**v)} for k, v in shown]
    assert fact_findings(facts) == []

    from alphalattice.investment.portfolio_strategy_lab.reporting.liquidity import liquidity_read

    view = liquidity_read(100.0, date(2026, 12, 3), {"a": 100.0}, _NIGHT_HELD)
    aired = committee_materials.facts({"liquidity": view}, {}, _NIGHT_HELD)
    original = committee_materials.facts({}, {}, _NIGHT_HELD)
    for seen, absent in zip(aired, original, strict=True):
        if absent["question"] == "RISK.liquidity":
            assert absent["text"] == "Not available: position against ADV needs a declared capital."
            assert "H1 ONE 2.5" in seen["text"] and "ADV20 unavailable: H2 TWO." in seen["text"]
        else:
            assert seen == absent


@pytest.mark.proves("product_host.the_alpha_strength_reads_its_books_study")
@pytest.mark.parametrize(
    ("folds", "says"),
    [
        ((0.05, 0.02, 0.03), ["mean rank IC +0.040, ICIR +0.500", "positive in 3: +0.050, +0.020"]),
        ((0.09, -0.02, 0.05), ["positive in 2", "Weak evidence: walk-forward folds 2 reverse"]),
        (None, []),  # an installed book: no study, the strength facts unchanged
        ((), ["Not available: the book's study cannot be read: study 00000000"]),
    ],
    ids=["agreeing", "reversing", "no-study", "unreadable"],
)
def test_the_alpha_strength_reads_the_books_study_or_names_why_not(
    monkeypatch: pytest.MonkeyPatch, folds: Any, says: list[str]
) -> None:
    """From the publication's own checkpoint to the facts: its study's mean rank IC, folds and
    out-of-sample R2 as its owner reads them; a reversing fold named weak; no study leaves the
    installed book's facts as they were; an unreadable record is named."""

    def value(number: float | None) -> SimpleNamespace:
        return SimpleNamespace(value=number)

    def report(_task: UUID, candidate: str, _program: str) -> Any:  # the Alpha owner's read
        if not folds:
            raise AuthoringError("alpha_research.development_receipt_report_unavailable")
        metrics = SimpleNamespace(
            rank_ic_mean=value(0.04),
            icir=value(0.5),
            zero_relative_oos_r2=value(None),
            fold_metrics=[SimpleNamespace(rank_ic=value(v)) for v in folds],
        )
        return SimpleNamespace(candidate_id=candidate, metrics=metrics)

    owners = SimpleNamespace(experiments=SimpleNamespace(candidate_report=report))
    selects = folds is not None
    book = (str(UUID(int=7)), "p", "alpha-candidate-0123456789abcdef")
    added = _study_strength(_studied(monkeypatch, owners, *book, selects=selects))
    assert all(said in added for said in says), added
    assert ("pooled out-of-sample R2 not available" in added) == bool(folds)


@pytest.mark.proves("product_host.the_alpha_strength_reads_its_books_study")
# An exploration sample of a study's names holds at least a hundred of them.
@pytest.mark.parametrize("input_seed", ["sufficient"], indirect=True)
def test_the_alpha_strength_reads_a_sealed_study_by_its_books_own_task_and_program(
    sampled_alpha_case: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real completed Alpha study, resolved on a live Host by the Task and Program the book's
    checkpoint names: the facts show its recorded rank IC and pooled out-of-sample R2, and the
    same Task under another Program reads as an absence by the owner's mismatch."""
    from tests.researcher_methodology_surface.factor_web_support import _session

    case, sampled = sampled_alpha_case
    recorded = sampled["report"]["result"]["candidates"][0]
    program = sampled["report"]["program"]["program_hash"]
    with _session(case[0]) as live:
        book = (sampled["task_id"], program, recorded["candidate_id"])
        study = _studied(monkeypatch, live.operations, *book)
        other = _studied(monkeypatch, live.operations, book[0], "b" * 64, book[2])
    assert other["unread"].endswith("research_experiment.publication_evidence_mismatch")
    added, shown = _study_strength(study), committee_materials._shown
    assert f"mean rank IC {shown(recorded['mean_rank_ic'])}" in added, added
    assert f"pooled out-of-sample R2 {shown(recorded['pooled_oos_r2'])}" in added, added


def _studied(
    monkeypatch: pytest.MonkeyPatch,
    owners: Any,
    task: str,
    program: str,
    candidate: str,
    *,
    selects: bool = True,
) -> Any:
    """The study ``_chosen_by`` names for a publication whose checkpoint selects ``task``."""
    from alphalattice.control.product_host.composition.portfolio_operations_installs import (
        PortfolioOperationsInstalls,
    )

    chosen = SimpleNamespace(candidate_id=candidate)
    selected = SimpleNamespace(
        alpha_task_id=UUID(task), alpha_program_hash=program, selection=chosen
    )
    checkpoint = SimpleNamespace(
        kind="PortfolioDecisionCheckpoint", selected_book=selected if selects else None
    )
    read = {"sealed-checkpoint": checkpoint}.__getitem__
    store = SimpleNamespace(load_running_book=read)
    live = not isinstance(owners, SimpleNamespace)  # a live Host builds its owner on first use
    name = "_research_updates" if live else "research_updates"
    updates = SimpleNamespace(updates=SimpleNamespace(store=store))
    monkeypatch.setattr(owners, name, updates, raising=live)
    published = {"publication": {"checkpoint_hash": "sealed-checkpoint"}}
    return PortfolioOperationsInstalls._chosen_by(owners, published)["study"]


def _study_strength(study: Any) -> str:
    """The ALPHA strength facts a study adds, the installed book's own kept after them."""

    def strength(readback: dict[str, Any]) -> list[str]:
        facts = committee_materials.facts(readback, {}, [])
        assert fact_findings(facts) == []
        return [f["text"] for f in facts if f["question"] == "ALPHA.strength"]

    read, installed = strength({"study": study}), strength({})
    assert read[len(read) - len(installed) :] == installed  # the installed book's, kept
    return " ".join(read[: len(read) - len(installed)])
