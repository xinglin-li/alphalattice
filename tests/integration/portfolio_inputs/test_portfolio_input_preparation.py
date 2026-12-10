from __future__ import annotations

import os
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pyarrow import compute as pc

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.portfolio_inputs.tradability.contracts import (
    HistoricalDecisionTradabilitySurface,
    HistoricalExecutionAvailabilitySurface,
    HistoricalTradabilityBundle,
    TradabilitySurfaceChunk,
    seal_tradability_contract,
    tradability_chunk_identity,
)
from alphalattice.capabilities.portfolio_inputs.tradability.publication import (
    CurrentTradabilityDataService,
)
from alphalattice.capabilities.portfolio_inputs.tradability.readback import (
    read_tradability_matrices,
)
from alphalattice.capabilities.portfolio_inputs.tradability.surface import (
    HistoricalTradabilityBuilder,
    PortfolioTradabilityRiskInputs,
    PublishedTradabilitySurfaces,
    TradabilityArtifactStore,
    TradabilitySurfaceError,
    _decision_row,
    _decision_schema,
    _execution_row,
    _execution_schema,
    _TradabilityBuildInputs,
    decision_eligible_at_close,
)
from alphalattice.control.workspace_runtime import verified_facts
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.publication.session_marks import (
    SessionMarkArtifactStore,
    SessionMarkError,
)
from alphalattice.foundation.market_data_ops.sources.contracts import RawDailyBar
from alphalattice.investment.risk_research.surfaces.returns import (
    RiskReturnArtifactStore,
    RiskReturnSurfaceError,
)
from tests._support.identity_fixtures import fixture_digest
from tests._support.surfaces_0210 import (
    keep_risk_return,
    keep_session_mark,
    keep_tradability,
    surface_history,
)

_H = fixture_digest("Portfolio inputs a")


def _bar(session: date, *, listing_id: str = "A", close: float = 10.0) -> RawDailyBar:
    return RawDailyBar(
        listing_id=listing_id,
        provider="fixture",
        session_date=session,
        open=close,
        high=close,
        low=close,
        close=close,
        volume=100,
    )


def _admission_inputs(
    *, complete_alpha: bool, evaluated_at: datetime | None = None
) -> dict[str, Any]:
    formations = (date(2026, 8, 7), date(2026, 8, 8))
    listings = ("A", "B")
    risk_surface = SimpleNamespace(
        chunks=(SimpleNamespace(formation_sessions=formations),),
        formation_count=2,
        surface_hash=fixture_digest("Portfolio inputs b"),
        epoch_hash=fixture_digest("Portfolio inputs c"),
        recipe=SimpleNamespace(output_unit="one-session-open-to-open-log-return-covariance"),
    )
    epoch = SimpleNamespace(
        epoch_hash=fixture_digest("Portfolio inputs c"), ordered_listing_ids=listings
    )
    alpha_scores = SimpleNamespace(
        surface_hash=fixture_digest("Portfolio inputs d"),
        program_hash=fixture_digest("Portfolio inputs e"),
        foundation_hash=fixture_digest("Portfolio inputs f"),
        candidate_set_snapshot_hash=fixture_digest("Portfolio inputs 1"),
        risk_surface_hash=risk_surface.surface_hash,
        universe_epoch_hash=epoch.epoch_hash,
        ordered_listing_ids_hash=canonical_hash(listings),
        risk_covered_formation_count=2 if complete_alpha else 1,
        risk_missing_formation_count=0 if complete_alpha else 1,
        complete_for_risk_axis=complete_alpha,
        limitations=("Current-universe research only.",),
    )
    decision = SimpleNamespace(
        universe_epoch_hash=epoch.epoch_hash,
        ordered_listing_ids=listings,
        formation_sessions=formations,
        limitations=("Daily-bar evidence.",),
    )
    execution = SimpleNamespace(
        universe_epoch_hash=epoch.epoch_hash,
        ordered_listing_ids=listings,
        formation_sessions=formations,
    )
    return {
        "alpha_program": SimpleNamespace(
            foundation_hash=fixture_digest("Portfolio inputs f"),
            pm_plan_hash=fixture_digest("Portfolio inputs 2"),
            program_hash=fixture_digest("Portfolio inputs e"),
        ),
        "candidate_set": SimpleNamespace(
            program_hash=fixture_digest("Portfolio inputs e"),
            foundation_hash=fixture_digest("Portfolio inputs f"),
            snapshot_hash=fixture_digest("Portfolio inputs 1"),
            ordered_candidate_ids=("ridge", "lasso", "elastic-net"),
        ),
        "alpha_scores": alpha_scores,
        "risk": SimpleNamespace(
            projection=SimpleNamespace(
                status="RISK_RUNTIME_READY_PORTFOLIO_INPUT_PENDING",
                all_hard_gates_passed=True,
                limitations=("Risk is current-universe research only.",),
            ),
            marker=SimpleNamespace(marker_hash=fixture_digest("Portfolio inputs 3")),
        ),
        "risk_lineage": SimpleNamespace(
            covariance_surface=risk_surface,
            return_surface=SimpleNamespace(epoch=epoch),
        ),
        "tradability": SimpleNamespace(
            projection=SimpleNamespace(status="DATA_TRADABILITY_READY"),
            marker=SimpleNamespace(marker_hash=fixture_digest("Portfolio inputs 4")),
        ),
        "tradability_lineage": SimpleNamespace(
            decision=decision,
            execution=execution,
            bundle=SimpleNamespace(bundle_hash=fixture_digest("Portfolio inputs 5")),
        ),
        "guardian": None,
        "evaluated_at": evaluated_at or datetime(2026, 8, 10, tzinfo=UTC),
    }


def test_decision_and_execution_surfaces_are_strictly_separate() -> None:
    assert "causal_adv20" in _decision_schema().names
    assert "execution_status" not in _decision_schema().names
    assert "execution_status" in _execution_schema().names
    assert "causal_adv20" not in _execution_schema().names
    assert _decision_schema().field("formation_session").type == pa.date32()
    assert _execution_schema().field("intended_execution_session").type == pa.date32()


def test_decision_row_uses_only_formation_and_prior_sessions() -> None:
    formation = date(2026, 8, 10)
    history = tuple(formation - timedelta(days=value) for value in reversed(range(20)))
    bars = {
        (session, "A"): _bar(session, close=10.0 + index) for index, session in enumerate(history)
    }
    row = _decision_row(
        listing_id="A",
        formation_session=formation,
        intended_execution_session=formation + timedelta(days=1),
        history=history,
        bars=bars,
    )
    assert row["decision_status"] == "PLANNED_ORDER_ELIGIBLE"
    assert row["observed_through"] == formation
    assert row["causal_adv20"] == sum((10.0 + index) * 100 for index in range(20)) / 20


def test_decision_eligibility_is_the_decision_row_status() -> None:
    """Decision eligibility is the decision row status."""

    formation = date(2026, 8, 10)
    history = tuple(formation - timedelta(days=value) for value in reversed(range(20)))
    complete = {(session, "A"): _bar(session) for session in history}
    incomplete = {key: bar for key, bar in complete.items() if key[0] != history[3]}
    unusable = {**complete, (formation, "A"): _bar(formation, close=0.0)}
    for bars in (complete, incomplete, unusable):
        row = _decision_row(
            listing_id="A",
            formation_session=formation,
            intended_execution_session=None,
            history=history,
            bars=bars,
        )
        assert decision_eligible_at_close(
            listing_id="A", formation_session=formation, history=history, bars=bars
        ) is (row["decision_status"] == "PLANNED_ORDER_ELIGIBLE")
    assert not decision_eligible_at_close(
        listing_id="A", formation_session=formation, history=history[1:], bars=complete
    )


def test_execution_row_is_post_session_evidence() -> None:
    formation = date(2026, 8, 10)
    execution = formation + timedelta(days=1)
    present = _execution_row(
        listing_id="A",
        formation_session=formation,
        intended_execution_session=execution,
        bar=_bar(execution),
    )
    absent = _execution_row(
        listing_id="A",
        formation_session=formation,
        intended_execution_session=execution,
        bar=None,
    )
    assert present["observed_through"] == execution
    assert present["observation_method"] == "POST_SESSION_DAILY_BAR"
    assert absent["observation_method"] == "POST_SESSION_DAILY_BAR_ABSENCE"


def test_current_tradability_reuse_binds_schedule_and_source_watermark() -> None:
    formation = date(2026, 8, 10)
    execution = date(2026, 8, 11)
    builder = HistoricalTradabilityBuilder.__new__(HistoricalTradabilityBuilder)
    cached = dict(
        epoch_hash=fixture_digest("Portfolio inputs c"),
        formations=(formation,),
        available_sessions=(formation, execution),
        session_positions={formation: 0, execution: 1},
        intended_execution_sessions=(execution,),
        schedule_hash=fixture_digest("Portfolio inputs d"),
        ordered_listing_ids=("A",),
        source_watermark_hash=fixture_digest("Portfolio inputs e"),
    )
    decision = SimpleNamespace(
        universe_epoch_hash=fixture_digest("Portfolio inputs c"),
        ordered_listing_ids=("A",),
        source_watermark_hash=fixture_digest("Portfolio inputs e"),
        schedule_hash=fixture_digest("Portfolio inputs d"),
        formation_sessions=(formation,),
        intended_execution_sessions=(execution,),
    )
    execution_surface = SimpleNamespace(**vars(decision))
    bundle = SimpleNamespace(
        universe_epoch_hash=fixture_digest("Portfolio inputs c"),
        schedule_hash=fixture_digest("Portfolio inputs d"),
    )
    arguments: dict[str, Any] = {
        "risk_inputs": PortfolioTradabilityRiskInputs(
            return_surface_hash=fixture_digest("Portfolio inputs a"),
            covariance_surface_hash=fixture_digest("Portfolio inputs b"),
            epoch_hash=fixture_digest("Portfolio inputs c"),
            market_profile_id="us-current-index-research",
            ordered_listing_ids=("A",),
            universe_manifest_revision=fixture_digest("Portfolio inputs f"),
            formation_sessions=(formation,),
            formation_count=1,
            asset_count=1,
            available_return_sessions=(formation, execution),
        ),
        "decision": decision,
        "execution": execution_surface,
        "bundle": bundle,
    }
    builder._inputs = _TradabilityBuildInputs(
        authority_hash=canonical_hash(asdict(arguments["risk_inputs"])), **cached
    )
    assert builder.current_surfaces_match(**arguments)
    stale_schedule = SimpleNamespace(
        **{**vars(decision), "schedule_hash": fixture_digest("Portfolio inputs f")}
    )
    assert not builder.current_surfaces_match(**{**arguments, "decision": stale_schedule})
    stale_source = SimpleNamespace(
        **{**vars(decision), "source_watermark_hash": fixture_digest("Portfolio inputs f")}
    )
    assert not builder.current_surfaces_match(**{**arguments, "execution": stale_source})


@pytest.mark.parametrize("historical_coverage", [False, True])
@pytest.mark.usefixtures("recording_history")  # the chunks are admitted to its catalog
def test_market_only_tradability_has_identical_outputs_to_the_risk_projection(
    tmp_path, historical_coverage
):
    from alphalattice.capabilities.portfolio_inputs.tradability import surface

    sessions = tuple(date(2020, 1, 1) + timedelta(days=i) for i in range(25))
    manifest = SimpleNamespace(
        revision_sha256=fixture_digest("Portfolio inputs a"),
        profile=SimpleNamespace(market_profile_id="fixture"),
        listings=(SimpleNamespace(listing_id="B" if historical_coverage else "A"),),
    )
    requested = []

    def load(revision):
        assert revision == manifest.revision_sha256
        requested.append(revision)
        return manifest

    def scope(selected, *, listing_ids):
        assert selected is manifest and listing_ids == ("A",)
        return (SimpleNamespace(listing_id="A"),)

    def read(starts, *, through):
        assert starts == {"A": sessions[0]} and through == sessions[23]
        return {"A": pa.Table.from_pylist([asdict(_bar(s)) for s in sessions[:24]])}

    market = SimpleNamespace(
        load_universe_manifest_revision=load,
        listing_scope=scope,
        raw_bar_tables=read,
        execution_source_watermark=lambda *a, **k: {
            "watermark_hash": fixture_digest("Portfolio inputs b")
        },
    )
    risk = PortfolioTradabilityRiskInputs(
        fixture_digest("Portfolio inputs c"),
        fixture_digest("Portfolio inputs d"),
        fixture_digest("Portfolio inputs e"),
        "fixture",
        ("A",),
        manifest.revision_sha256,
        sessions[19:23],
        4,
        1,
        sessions,
    )
    neutral = surface.PortfolioTradabilityMarketInputs(
        fixture_digest("Portfolio inputs f"),
        risk.epoch_hash,
        risk.market_profile_id,
        risk.ordered_listing_ids,
        risk.universe_manifest_revision,
        risk.formation_sessions,
        risk.available_return_sessions,
    )
    old = HistoricalTradabilityBuilder(market_store=market, artifact_root=tmp_path / "risk").build(
        risk_inputs=risk
    )
    current = HistoricalTradabilityBuilder(
        market_store=market, artifact_root=tmp_path / "market"
    ).build(market_inputs=neutral)
    assert old.decision == current.decision
    assert old.execution == current.execution
    assert old.bundle == current.bundle
    assert len(requested) == 2


@pytest.mark.usefixtures("recording_history")  # the chunks are admitted to its catalog
def test_a_built_surface_states_every_row_as_the_cell_rule_states_it(
    tmp_path: Path,
) -> None:
    """A built surface states every row as the cell rule states it."""

    from alphalattice.capabilities.portfolio_inputs.tradability import surface

    sessions = tuple(date(2020, 1, 1) + timedelta(days=i) for i in range(60))
    formations = sessions[19:41] + sessions[51:53]
    listings = ("A", "B", "C")
    bars: list[RawDailyBar] = []
    for index, session in enumerate(sessions):
        bars.append(_bar(session, listing_id="A", close=10.0 + index))
        if session != sessions[5]:  # one bar absent inside B's early windows
            bars.append(_bar(session, listing_id="B", close=20.0 + index / 7))
        if session != sessions[27]:  # C has no bar on one execution session
            volume = 0 if session == sessions[23] else 100  # and one bar without volume
            bars.append(
                RawDailyBar(
                    listing_id="C",
                    provider="fixture",
                    session_date=session,
                    open=30.0 + index / 3,
                    high=31.0,
                    low=29.0,
                    close=30.5 + index / 3,
                    volume=volume,
                )
            )
    table = pa.Table.from_pylist([asdict(bar) for bar in bars])

    def read(starts, *, through):
        assert starts == dict.fromkeys(listings, sessions[0]) and through == sessions[53]
        return {
            listing: table.filter(
                pc.and_(
                    pc.equal(table["listing_id"], listing),
                    pc.less_equal(table["session_date"], through),
                )
            )
            for listing in starts
        }

    manifest = SimpleNamespace(
        revision_sha256=fixture_digest("Portfolio inputs a"),
        profile=SimpleNamespace(market_profile_id="fixture"),
        listings=tuple(SimpleNamespace(listing_id=v) for v in listings),
    )
    market = SimpleNamespace(
        load_universe_manifest_revision=lambda revision: manifest,
        listing_scope=lambda selected, *, listing_ids: manifest.listings,
        raw_bar_tables=read,
        execution_source_watermark=lambda *a, **k: {
            "watermark_hash": fixture_digest("Portfolio inputs b")
        },
    )
    inputs = surface.PortfolioTradabilityMarketInputs(
        fixture_digest("Portfolio inputs f"),
        fixture_digest("Portfolio inputs d"),
        "fixture",
        listings,
        manifest.revision_sha256,
        formations,
        sessions,
    )
    builder = HistoricalTradabilityBuilder(market_store=market, artifact_root=tmp_path)
    parquet_before = set(tmp_path.rglob("*.parquet"))
    cancellation = iter((False, True))
    with pytest.raises(surface.TradabilityBuildCancelled):
        builder.build(market_inputs=inputs, should_cancel=lambda: next(cancellation))
    assert set(tmp_path.rglob("*.parquet")) == parquet_before
    published = builder.build(market_inputs=inputs, carry_matrices=True)
    stored = read_tradability_matrices(
        store=builder.artifacts,
        decision=published.decision,
        execution=published.execution,
        sessions=formations,
        listings=listings,
    )
    assert published.matrices is not None
    for carried, recalled in zip(published.matrices, stored, strict=True):
        np.testing.assert_array_equal(carried, recalled)
        assert carried.flags.writeable is False
    positions = {session: index for index, session in enumerate(sessions)}
    bar_map = {(bar.session_date, bar.listing_id): bar for bar in bars}
    compared = 0
    for kind, chunks in (
        ("DECISION", published.decision.chunks),
        ("EXECUTION", published.execution.chunks),
    ):
        coordinates = []
        for chunk in chunks:
            for row in builder.artifacts.read_chunk(chunk).to_pylist():
                formation = row["formation_session"]
                coordinates.append((formation, row["listing_id"]))
                execution = sessions[positions[formation] + 1]
                if kind == "DECISION":
                    expected = _decision_row(
                        listing_id=row["listing_id"],
                        formation_session=formation,
                        intended_execution_session=execution,
                        history=sessions[positions[formation] - 19 : positions[formation] + 1],
                        bars=bar_map,
                    )
                else:
                    expected = _execution_row(
                        listing_id=row["listing_id"],
                        formation_session=formation,
                        intended_execution_session=execution,
                        bar=bar_map.get((execution, row["listing_id"])),
                    )
                assert row == expected, (kind, row["listing_id"], formation)
                compared += 1
        assert coordinates == [
            (formation, listing) for formation in formations for listing in listings
        ]
    assert compared == 2 * len(formations) * len(listings)
    statuses = {
        (row["listing_id"], row["formation_session"]): row["reason_code"]
        for chunk in published.decision.chunks
        for row in builder.artifacts.read_chunk(chunk).to_pylist()
    }
    assert statuses[("A", formations[0])] == "CAUSAL_MARKET_DATA_COMPLETE"
    assert statuses[("B", formations[0])] == "ADV20_HISTORY_INCOMPLETE"
    assert statuses[("C", sessions[23])] == "FORMATION_MARKET_DATA_UNAVAILABLE"
    assert published.execution.execution_status_counts.get("NO_OFFICIAL_OPEN") == 1

    log, _workspace = history.opened_log()
    ((artifact_id,),) = log.read(
        "SELECT artifact_id FROM artifact WHERE content_digest = ?",
        (published.decision.chunks[0].content_hash,),
    )
    history.store().lake.execute(
        "DELETE FROM lake.results.tradability_decision WHERE artifact_id = ?", (artifact_id,)
    ).complete()
    with pytest.raises(DataError, match="the tradability_decision body is not in the catalog"):
        builder.build(market_inputs=inputs, carry_matrices=True)


@pytest.mark.usefixtures("recording_history")  # the chunks are admitted to its catalog
def test_public_readback_filters_owner_chunks_into_exact_matrices(tmp_path: Path) -> None:
    sessions = (date(2026, 8, 10), date(2026, 8, 11))
    execution_sessions = (date(2026, 8, 11), date(2026, 8, 12))
    listings = ("A", "B")
    store = TradabilityArtifactStore(tmp_path)
    decision_chunk = store.publish_chunk(
        surface_kind="DECISION",
        table=pa.table(
            {
                "formation_session": [sessions[0], sessions[0], sessions[1], sessions[1]],
                "intended_execution_session": [
                    execution_sessions[0],
                    execution_sessions[0],
                    execution_sessions[1],
                    execution_sessions[1],
                ],
                "listing_id": ["A", "B", "A", "B"],
                "decision_status": [
                    "PLANNED_ORDER_ELIGIBLE",
                    "PLANNED_ORDER_UNAVAILABLE",
                    "PLANNED_ORDER_ELIGIBLE",
                    "PLANNED_ORDER_ELIGIBLE",
                ],
                "reason_code": ["FIXTURE"] * 4,
                "causal_adv20": [100.0, 200.0, 300.0, 400.0],
                "observed_through": [sessions[0]] * 4,
                "source_row_hash": [_H] * 4,
                "row_hash": [_H] * 4,
            },
            schema=_decision_schema(),
        ),
    )
    execution_chunk = store.publish_chunk(
        surface_kind="EXECUTION",
        table=pa.table(
            {
                "formation_session": [sessions[0], sessions[0], sessions[1], sessions[1]],
                "intended_execution_session": [
                    execution_sessions[0],
                    execution_sessions[0],
                    execution_sessions[1],
                    execution_sessions[1],
                ],
                "listing_id": ["A", "B", "A", "B"],
                "execution_status": [
                    "VERIFIED_ELIGIBLE",
                    "UNAVAILABLE",
                    "ASSUMED_ELIGIBLE_FROM_DAILY_BAR",
                    "VERIFIED_ELIGIBLE",
                ],
                "observation_method": ["FIXTURE"] * 4,
                "observed_through": [sessions[1]] * 4,
                "source_row_hash": [_H] * 4,
                "row_hash": [_H] * 4,
            },
            schema=_execution_schema(),
        ),
    )
    common = {
        "universe_epoch_hash": _H,
        "ordered_listing_ids": listings,
        "source_watermark_hash": _H,
        "schedule_hash": _H,
        "formation_sessions": sessions,
        "intended_execution_sessions": execution_sessions,
        "data_validity_class": "CURRENT_UNIVERSE_RESEARCH_ONLY",
        "limitations": ("fixture",),
    }
    decision = seal_tradability_contract(
        HistoricalDecisionTradabilitySurface,
        "surface_hash",
        **common,
        chunks=(decision_chunk,),
        eligible_row_count=3,
        unavailable_row_count=1,
    )
    execution = seal_tradability_contract(
        HistoricalExecutionAvailabilitySurface,
        "surface_hash",
        **common,
        chunks=(execution_chunk,),
        execution_status_counts={
            "VERIFIED_ELIGIBLE": 2,
            "ASSUMED_ELIGIBLE_FROM_DAILY_BAR": 1,
            "UNAVAILABLE": 1,
        },
    )

    decision_values, execution_values, adv20 = read_tradability_matrices(
        store=store,
        decision=decision,
        execution=execution,
        sessions=sessions,
        listings=listings,
    )
    assert decision_values.tolist() == [[True, False], [True, True]]
    assert execution_values.tolist() == [[True, False], [True, True]]
    assert adv20 == pytest.approx(np.array([[100.0, 200.0], [300.0, 400.0]]))


@pytest.mark.usefixtures("recording_history")  # the chunks are admitted to its catalog
def test_current_tradability_reuses_lineage_across_publish_times(
    tmp_path: Path,
) -> None:
    formation = date(2026, 8, 10)
    execution = date(2026, 8, 11)
    store = TradabilityArtifactStore(tmp_path)
    decision_chunk = store.publish_chunk(
        surface_kind="DECISION",
        table=pa.table(
            {
                "formation_session": [formation],
                "intended_execution_session": [execution],
                "listing_id": ["A"],
                "decision_status": ["PLANNED_ORDER_ELIGIBLE"],
                "reason_code": ["CAUSAL_MARKET_DATA_COMPLETE"],
                "causal_adv20": [1000.0],
                "observed_through": [formation],
                "source_row_hash": [_H],
                "row_hash": [_H],
            },
            schema=_decision_schema(),
        ),
    )
    execution_chunk = store.publish_chunk(
        surface_kind="EXECUTION",
        table=pa.table(
            {
                "formation_session": [formation],
                "intended_execution_session": [execution],
                "listing_id": ["A"],
                "execution_status": ["AVAILABLE"],
                "observation_method": ["POST_SESSION_DAILY_BAR"],
                "observed_through": [execution],
                "source_row_hash": [_H],
                "row_hash": [_H],
            },
            schema=_execution_schema(),
        ),
    )
    common = {
        "universe_epoch_hash": _H,
        "ordered_listing_ids": ("A",),
        "source_watermark_hash": _H,
        "schedule_hash": _H,
        "formation_sessions": (formation,),
        "intended_execution_sessions": (execution,),
        "data_validity_class": "CURRENT_UNIVERSE_RESEARCH_ONLY",
        "limitations": ("fixture",),
    }
    decision = seal_tradability_contract(
        HistoricalDecisionTradabilitySurface,
        "surface_hash",
        **common,
        chunks=(decision_chunk,),
        eligible_row_count=1,
        unavailable_row_count=0,
    )
    execution_surface = seal_tradability_contract(
        HistoricalExecutionAvailabilitySurface,
        "surface_hash",
        **common,
        chunks=(execution_chunk,),
        execution_status_counts={"AVAILABLE": 1},
    )
    bundle = seal_tradability_contract(
        HistoricalTradabilityBundle,
        "bundle_hash",
        universe_epoch_hash=_H,
        schedule_hash=_H,
        decision_surface_hash=decision.surface_hash,
        execution_surface_hash=execution_surface.surface_hash,
        formation_count=1,
        asset_count=1,
        coverage_start=formation,
        coverage_end=formation,
    )
    decision_artifact = store.publish_json(
        category="decision/manifests",
        payload=decision.model_dump(mode="json"),
        identity_field="surface_hash",
    )
    execution_artifact = store.publish_json(
        category="execution/manifests",
        payload=execution_surface.model_dump(mode="json"),
        identity_field="surface_hash",
    )
    bundle_artifact = store.publish_json(
        category="bundles",
        payload=bundle.model_dump(mode="json"),
        identity_field="bundle_hash",
    )
    surfaces = PublishedTradabilitySurfaces(
        decision=decision,
        decision_artifact=decision_artifact,
        execution=execution_surface,
        execution_artifact=execution_artifact,
        bundle=bundle,
        bundle_artifact=bundle_artifact,
    )
    service = CurrentTradabilityDataService(tmp_path)
    first = service.publish(
        surfaces=surfaces,
        published_at=datetime(2026, 8, 10, tzinfo=UTC),
    )
    exact = service.publish(
        surfaces=surfaces,
        published_at=datetime(2026, 8, 11, tzinfo=UTC),
    )
    assert exact.action == "REUSED_EXACT"
    assert exact.pointer == first.pointer


def _surface_chunk(kind: str, root: Path):
    """One chunk of `kind` published under `root`, its store, and the column a tamper changes."""
    first = date(2026, 1, 2)
    if kind == "risk_return":
        rows = []
        for index, day in enumerate((first, first + timedelta(days=1))):
            row = {
                "formation_session": day,
                "return_start_session": day - timedelta(days=1),
                "listing_id": "listing-a",
                "symbol": "AAA",
                "open_total_return_log": 0.01 * (index + 1),
                "entry_source_row_hash": canonical_hash((index, "entry")),
                "exit_source_row_hash": canonical_hash((index, "exit")),
                "action_set_hash": fixture_digest("0"),
            }
            rows.append({**row, "row_hash": canonical_hash(row)})
        store = RiskReturnArtifactStore(root)
        return store, store.publish_chunk(pa.Table.from_pylist(rows)), "open_total_return_log"
    if kind in {"tradability", "tradability_execution"}:
        tradability = TradabilityArtifactStore(root)
        row = {
            "formation_session": first,
            "intended_execution_session": first + timedelta(days=1),
            "listing_id": "listing-a",
            "observed_through": first,
            "source_row_hash": fixture_digest("s"),
            "row_hash": fixture_digest("r"),
        }
        # As the builder makes it: the owner's declared schema, the payload's bytes its identity.
        if kind == "tradability":
            row.update(
                decision_status="PLANNED_ORDER_ELIGIBLE",
                reason_code="CAUSAL_MARKET_DATA_COMPLETE",
                causal_adv20=1000.0,
            )
            table = pa.Table.from_pylist([row], schema=_decision_schema())
            chunk = tradability.publish_chunk(surface_kind="DECISION", table=table)
            column = "causal_adv20"
        else:
            row.update(
                execution_status="VERIFIED_ELIGIBLE",
                observation_method="POST_SESSION_DAILY_BAR",
                observed_through=first + timedelta(days=1),
            )
            table = pa.Table.from_pylist([row], schema=_execution_schema())
            chunk = tradability.publish_chunk(surface_kind="EXECUTION", table=table)
            column = "row_hash"
        identity = tradability_chunk_identity(  # the identity has one owner: the chunk's own
            surface_kind=chunk.surface_kind,
            formation_sessions=chunk.formation_sessions,
            row_count=chunk.row_count,
            payload_digest=chunk.payload_digest,
            metadata_hash=chunk.metadata_hash,
        )
        assert canonical_hash(identity) == chunk.content_hash
        assert chunk == TradabilitySurfaceChunk.model_validate(chunk.model_dump())
        return tradability, chunk, column
    marks = SessionMarkArtifactStore(root)
    row = {
        "session_date": first,
        "listing_id": "listing-a",
        "intraday_simple_return": 101.0 / 100.0 - 1.0,
        "open_split_adjusted": 100.0,
        "close_split_adjusted": 101.0,
        "action_set_hash": fixture_digest("x"),
    }
    return marks, marks.publish_chunk(pa.Table.from_pylist([row])), "intraday_simple_return"


_KEEP = {
    "risk_return": keep_risk_return,
    "tradability": keep_tradability,
    "tradability_execution": keep_tradability,
    "session_mark": keep_session_mark,
}
_REFUSED = {
    "risk_return": (RiskReturnSurfaceError, "return_chunk_tampered"),
    "tradability": (TradabilitySurfaceError, "chunk_tampered"),
    "tradability_execution": (TradabilitySurfaceError, "chunk_tampered"),
    "session_mark": (SessionMarkError, "session_mark_chunk_tampered"),
}
_TABLE = {
    "risk_return": "risk_return",
    "tradability": "tradability_decision",
    "tradability_execution": "tradability_execution",
    "session_mark": "session_mark",
}


def _read_with_one_descriptor(
    store: TradabilityArtifactStore, chunk: TradabilitySurfaceChunk, patch: pytest.MonkeyPatch
) -> pa.Table:
    verified_handle, decoded_handle = [], []
    verify, decode = verified_facts.verified_file_digest, pq.ParquetFile

    def verify_file(path, *, handle=None, kept=None):
        verified_handle.append(handle)
        return verify(path, handle=handle, kept=kept)

    def decode_file(source):
        decoded_handle.append(source)
        return decode(source)

    with patch.context() as files:
        files.setattr(verified_facts, "verified_file_digest", verify_file)
        files.setattr(pq, "ParquetFile", decode_file)
        table = store.read_chunk(chunk)
    assert len(verified_handle) == len(decoded_handle) == 1
    assert verified_handle[0] is decoded_handle[0]
    assert verified_handle[0].closed
    return table


@pytest.mark.proves("data_layer.a_kept_surface_chunk_is_proved_once")
@pytest.mark.proves("portfolio_inputs.tradability_chunk_identity_has_one_owner")
@pytest.mark.parametrize(
    "kind", ["risk_return", "tradability", "tradability_execution", "session_mark"]
)
def test_a_0210_surface_chunk_is_proved_once_whatever_its_names(
    kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement: a surface chunk a 0.2.10 workspace keeps as Parquet is read on a catalog made
    before its table with no recovery, proved and admitted once whatever its names, and refused
    by name when a value changed under its preserved footer or no file holds it."""
    sealed, second, tampered = (tmp_path / name / "artifacts" for name in ("a", "b", "c"))
    with surface_history(tmp_path / "v0210"):
        store, chunk, column = _surface_chunk(kind, sealed)
        kept = _KEEP[kind](sealed, chunk)
        rows = store.read_chunk(chunk)
    named = second / kept.relative_to(sealed)
    named.parent.mkdir(parents=True)
    os.link(kept, named)  # the second name 0.2.10 gave the same body
    table = pq.read_table(kept)
    selected = table.column(column)
    altered = fixture_digest("changed") if column == "row_hash" else selected[0].as_py() + 0.25
    first = pa.array([altered], type=selected.type)
    changed = table.set_column(  # the first row's value moves; the footer is kept
        table.schema.get_field_index(column),
        table.schema.field(column),
        pa.concat_arrays([first, selected.combine_chunks()[1:]]),
    )
    (tampered / kept.relative_to(sealed)).parent.mkdir(parents=True)
    pq.write_table(changed, tampered / kept.relative_to(sealed), compression="zstd")

    with history.own_root(tmp_path / "nonrecording") as root:
        legacy = type(store)(sealed)
        if kind.startswith("tradability"):
            assert _read_with_one_descriptor(legacy, chunk, monkeypatch).equals(rows)
        else:
            assert legacy.read_chunk(chunk).equals(rows)
        assert history.read_surface_chunk(_TABLE[kind], chunk.content_hash) is None
        assert not (root / "machine" / "log.sqlite").exists()

    upgraded = tmp_path / "upgraded"
    with surface_history(upgraded):
        error, code = _REFUSED[kind]
        with pytest.raises(error, match=code):
            type(store)(tampered).read_chunk(chunk)
        with pytest.raises(error, match=code):  # a body neither the catalog nor a file holds
            type(store)(tmp_path / "nowhere" / "artifacts").read_chunk(chunk)

        def full(staged_bytes: int) -> None:
            raise OSError(f"no room for {staged_bytes} bytes")

        with pytest.raises(OSError, match="no room"):  # a refused admission names nothing
            history.write_surface_chunk(_TABLE[kind], chunk.content_hash, rows, capacity=full)
        assert history.read_surface_chunk(_TABLE[kind], chunk.content_hash) is None
        assert type(store)(sealed).read_chunk(chunk).equals(rows)
        named.unlink()  # its bytes are never read again: the catalog's rows answer the name
        named.write_bytes(b"not the chunk")
        assert type(store)(second).read_chunk(chunk).equals(rows)
        admitted = history.read_surface_chunk(_TABLE[kind], chunk.content_hash)
        assert admitted is not None and admitted.num_rows == chunk.row_count
        other = f"second-{uuid4().hex[:12]}"  # a second 0.2.10 workspace naming the same body
        history.open_history(other, "second", tmp_path / "second-workspace")
        try:
            assert type(store)(second).read_chunk(chunk).equals(rows)
            holds = history.holding().read(
                "SELECT count(*) FROM live_ref r JOIN artifact a USING (artifact_id)"
                " WHERE a.content_digest = ? AND r.root_kind = 'workspace' AND r.root_id = ?",
                (chunk.content_hash, other),
            )
            assert holds[0][0] == 1  # its read holds the chunk, so the first's removal keeps it
        finally:
            history.release_history()
    assert kept.is_file()  # the move deletes nothing a 0.2.10 workspace keeps
