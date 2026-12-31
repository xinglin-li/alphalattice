"""A new Task reuses only a freshly proved, immutable workspace prefix."""

import json
from dataclasses import asdict, replace
from datetime import date, timedelta
from functools import partial
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.product_host.composition.strategy_score_inputs import (
    PER_LISTING_EXTENSIONS,
    build_workspace_score_inputs,
    prepare_workspace_component_inputs,
    workspace_observation_history_columns,
    workspace_score_source_identity,
)
from alphalattice.control.product_host.composition.strategy_scoring import (
    workspace_observation_history_reuse,
)
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    default_extension_kernel_registry,
)
from alphalattice.foundation.feature_engine.producers.factors.session_liquidity import (
    session_liquidity_factor_specs,
)
from alphalattice.foundation.feature_engine.producers.factors.session_observation import (
    session_observation_factor_specs,
)
from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.alpha_research.experiments.development_contracts import (
    seal_current_contract,
)
from alphalattice.investment.alpha_research.publication import artifacts
from alphalattice.investment.alpha_research.publication.artifacts import AlphaCurrentArtifactStore
from alphalattice.investment.alpha_research.publication.contracts import (
    FrozenScoreObservationSnapshot,
)
from alphalattice.kernel.identity import integrity_blake3, tagged_blake3
from tests._support.factor_writes import write_again
from tests._support.identity_fixtures import fixture_digest
from tests._support.researcher_methodology_session_fixtures import (
    real_risk_workspace,
)
from tests._support.researcher_methodology_surface_hooks import offline_execution_environment
from tests.researcher_methodology_surface.real_workspace import OBSERVED_AT
from tests.researcher_methodology_surface.session_workspace import copy_workspace
from tests.workspace_maintenance.registries import market_on_log

pytestmark = pytest.mark.usefixtures("recording_history")  # it holds what they publish

__all__ = ["offline_execution_environment", "real_risk_workspace"]

FIRST, LAST = date(2026, 7, 28), date(2026, 7, 31)
HISTORY_SCOPE = fixture_digest("daily observation history scope")
HISTORY_SELECTION = fixture_digest("daily observation history selection")


@pytest.fixture
def daily_workspace(real_risk_workspace, tmp_path):
    return copy_workspace(real_risk_workspace.workspace, tmp_path / "daily")


def _publish(store, prepared, reuse=None, **rebased):
    assert prepared.dependency_prefix_hash is not None
    return store.publish_workspace_observation_history(
        scope_hash=HISTORY_SCOPE,
        selection_hash=HISTORY_SELECTION,
        dependency_prefix_hash=prepared.dependency_prefix_hash,
        formation_sessions=prepared.formation_sessions,
        ordered_listing_ids=prepared.ordered_listing_ids,
        stable_session_count=prepared.stable_session_count,
        columns=workspace_observation_history_columns(prepared),
        reuse=reuse,
        capacity=lambda count: None,
        proofs=(prepared.axes_proof, prepared.listing_digests, prepared.listing_closed),
        **rebased,
    )


def _capture(
    workspace, through, features=(), history=None, observed_at=OBSERVED_AT, prepared_backings=None
):
    return prepare_workspace_component_inputs(
        workspace,
        through=through,
        observed_at=observed_at,
        expected_source_hash=workspace_score_source_identity(workspace),
        ordered_feature_ids=features,
        history=history,
        prepared_backings=prepared_backings,
    )


def _same_preparation(left, right):
    assert left.formation_sessions == right.formation_sessions
    assert left.ordered_listing_ids == right.ordered_listing_ids
    for name in ("ohlcv", "observations", "formula_values"):
        expected, actual = getattr(left, name), getattr(right, name)
        assert set(expected) == set(actual)
        for key in expected:
            assert expected[key].dtype == actual[key].dtype
            assert expected[key].shape == actual[key].shape
            assert expected[key].tobytes() == actual[key].tobytes()
    assert left.raw_simple.tobytes() == right.raw_simple.tobytes()
    assert left.actions == right.actions
    # The next head's proof, closed years carried or read, is a cold capture's.
    for name in ("dependency_prefix_hash", "axes_proof", "listing_digests", "listing_closed"):
        assert getattr(left, name) == getattr(right, name)


def _activate(workspace):
    """A person's activation of one formula Feature, and the layered store its data update
    installs for it: the workspace's catalog is no longer the shipped one."""
    from datetime import UTC, datetime

    from alphalattice.control.product_host.research_authoring.feature_activations import (
        FeatureActivation,
        FeatureExtensionRegistry,
        workspace_feature_catalog,
    )
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.feature_engine.producers.factors.formula import (
        formula_specification,
    )
    from alphalattice.foundation.feature_engine.storage.repositories import (
        FeatureStateRepository,
    )

    fields = {"factor_id": "user_reversal_5", "formula_ref": "factor.formula", "lag_sessions": 0}
    spec = (
        FeatureCatalog.load()
        .factors[0]
        .model_copy(
            update={**fields, "formula": "-(close / lag(close, 5) - 1)", "core_anchor": False}
        )
    )
    activation = FeatureActivation(
        factor_id="user_reversal_5",
        specification=formula_specification(spec),
        preprocessing_recipe="ROBUST_SECTOR_NEUTRAL_Z",
        feature_plan_hash=fixture_digest("activated plan"),
        trial_id=fixture_digest("activated trial"),
        methodology_hash=fixture_digest("activated methodology"),
        packet_hash=fixture_digest("activated packet"),
        activated_at=datetime(2026, 7, 27, tzinfo=UTC),
    )
    FeatureExtensionRegistry(active=(activation,)).write(workspace)
    catalog = workspace_feature_catalog(workspace)
    FeatureStateRepository(workspace, installed_catalog=catalog).ensure_current_storage()


def _write_again(workspace, head):
    """One listing's rows of the last kept session and of a closed year built again."""
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.feature_engine.storage.repositories import FeatureStateRepository

    closed = max(day for day in head.formation_sessions if day.year < FIRST.year)
    write_again(
        FeatureStateRepository(workspace),
        FeatureCatalog.load().binding.catalog_hash,
        head.ordered_listing_ids[1],
        [closed, FIRST],
        "a later action set",
    )


def _proved_by_values(feature, *, listing_ids, catalog_hash, start, ends, factor_ids, closed=()):
    """The listings' proofs as a release before 0.3.4 made them: of a listing's sessions, then
    each factor's values and null flags, its years before the last cutoff's apart."""
    factors, proofs = tuple(sorted(factor_ids)), {}
    said = {"catalog_hash": catalog_hash, "start": start, "end": ends[-1], "factor_ids": factors}
    for listing in sorted(listing_ids):
        rows = feature.feature_rows(
            **{"listing_ids": (listing,), "catalog_hash": catalog_hash, "factor_ids": factors},
            **{"start": start, "end": ends[-1]},
        ).to_pandas()
        days = rows["session_date"].to_numpy("datetime64[D]")
        year = days < np.datetime64(date(ends[-1].year, 1, 1), "D")
        parts = []
        for held in (year, ~year):
            text = days[held].astype(np.int64).tobytes()
            for name in factors:
                lane = rows[name].to_numpy(np.float64)[held]
                text += lane.tobytes() + bytes(len(lane))  # a missing value is NaN, never null
            parts.append(tagged_blake3(integrity_blake3(text)))
        kept = {"kind": "FeatureSourceListingProofV2", "listing_id": listing, **said}
        proofs[listing] = str(canonical_hash({**kept, "closed": parts[0], "rows": parts[1]}))
    return (proofs,), tuple(fixture_digest(listing) for listing in proofs)


@pytest.mark.proves("product_host.a_history_kept_before_0_3_4_is_taken_up_as_it_stands")
def test_a_history_kept_by_an_earlier_release_rebuilds_no_company(daily_workspace, monkeypatch):
    """A history an earlier release proved by the factors' values is taken up whole: no company
    is worked out again, and the next head holds today's proofs."""
    from alphalattice.control.product_host.composition import strategy_score_inputs

    store = AlphaCurrentArtifactStore(daily_workspace / "artifacts")
    with monkeypatch.context() as earlier:
        earlier.setattr(strategy_score_inputs, "feature_source_listing_proofs", _proved_by_values)
        prepared = _capture(daily_workspace, FIRST, WIDE)
    earlier_prefix = fixture_digest("the prefix proof of an earlier release")
    previous = _publish(store, replace(prepared, dependency_prefix_hash=earlier_prefix))
    history = store.load_workspace_observation_history(HISTORY_SCOPE)
    appended = _capture(daily_workspace, LAST, WIDE, history=history)
    assert appended.reused_history_hash == previous.head_hash
    _same_preparation(_capture(daily_workspace, LAST, WIDE), appended)


@pytest.mark.proves("product_host.score_inputs_read_the_workspace_catalog")
@pytest.mark.parametrize("catalog", ["shipped", "activated", "written_again"])
def test_a_fresh_owner_appends_the_same_history_and_publishes_the_same_observations(
    daily_workspace, catalog
):
    """requirement: a fresh owner appends the same history and publishes the same observations,
    under the shipped catalog, one a person activated a Feature in, or rows written again."""
    features = WIDE[:1] if catalog == "activated" else ()  # a kept Feature reads its catalog
    if catalog == "activated":
        _activate(daily_workspace)
    store = AlphaCurrentArtifactStore(daily_workspace / "artifacts")
    previous = _publish(store, _capture(daily_workspace, FIRST, features))
    # This is a new owner with no in-memory prepared value from the first Task.
    fresh = AlphaCurrentArtifactStore(daily_workspace / "artifacts")
    history = fresh.load_workspace_observation_history(HISTORY_SCOPE)
    assert history is not None
    if catalog == "written_again":
        _write_again(daily_workspace, previous)
    try:
        appended = _capture(daily_workspace, LAST, features, history)
    except ValueError as refused:  # the catalog the workspace binds, read as another one
        pytest.fail(f"the kept history was refused: {refused}")
    prepared_backings = {}
    full = _capture(daily_workspace, LAST, features, prepared_backings=prepared_backings)
    if catalog == "written_again":  # from other sources: read again, and no other listing
        assert appended.restated_listing_ids == (previous.ordered_listing_ids[1],)
    else:
        assert appended.reused_history_hash == previous.head_hash
    _same_preparation(full, appended)
    if catalog != "shipped":
        return
    same = _capture(daily_workspace, LAST, features, prepared_backings=prepared_backings)
    assert same.raw_simple is full.raw_simple
    assert same.ohlcv["open"] is full.ohlcv["open"]
    earlier = _capture(daily_workspace, FIRST, features, prepared_backings=prepared_backings)
    assert earlier.formation_sessions == full.formation_sessions[: len(earlier.formation_sessions)]
    assert earlier.raw_simple is not full.raw_simple
    for day in (FIRST, LAST):
        request = dict(
            formation=day,
            observed_at=OBSERVED_AT,
            expected_source_hash=workspace_score_source_identity(daily_workspace),
            ordered_feature_ids=features,
        )
        ordinary = build_workspace_score_inputs(daily_workspace, **request)
        reused = build_workspace_score_inputs(
            daily_workspace, **request, prepared=appended, borrow_prepared=True
        )
        assert np.shares_memory(reused.open, appended.ohlcv["open"])
        for name in (
            "open",
            "high",
            "low",
            "close",
            "volume",
            "market_context_values",
            "sector_trend_values",
            "reference_eligible",
            "nominal_member_count",
        ):
            np.testing.assert_array_equal(getattr(ordinary, name), getattr(reused, name))
        assert fresh.publish_frozen_observations(
            ordinary, disposition="RECORDED_INPUT_QA"
        ) == fresh.publish_frozen_observations(reused, disposition="RECORDED_INPUT_QA")


@pytest.mark.parametrize(
    "correction",
    [
        "sector",
    ],
)
def test_an_old_value_correction_rebuilds_what_it_touched_even_without_a_revision(
    daily_workspace, correction, monkeypatch
):
    """A corrected bar, Feature, action or closed-year bar rebuilds its own listings alone, with
    Features and formula columns kept; a Sector change moves every listing's axes, and a
    cross-sectional kernel keeps the capture cold, whole."""
    from alphalattice.control.product_host.composition import strategy_score_inputs

    if correction == "cross_sectional":  # a kept kernel no longer proved per listing
        monkeypatch.setattr(strategy_score_inputs, "PER_LISTING_EXTENSIONS", frozenset())
    store = AlphaCurrentArtifactStore(daily_workspace / "artifacts")
    previous = _publish(store, _capture(daily_workspace, FIRST, WIDE))
    history = store.load_workspace_observation_history(HISTORY_SCOPE)
    assert history is not None
    market = MarketDataRepository(daily_workspace)
    ids = previous.ordered_listing_ids
    closed = max(day for day in previous.formation_sessions if day.year < FIRST.year)
    old_identity = workspace_score_source_identity(daily_workspace)
    with market.database.connect(read_only=False) as connection:
        bar = (
            "UPDATE raw_daily_bar_current SET open = open + 0.01 "
            "WHERE listing_id = ? AND session_date = ?"
        )
        touched = {
            "bar": [(bar, ids[1], FIRST)],
            "cross_sectional": [(bar, ids[1], FIRST)],
            "closed_year": [(bar, ids[1], closed)],
        }.get(correction, [])
        for statement, listing, day in touched:
            connection.execute(statement, [listing, day])
        if correction == "action":  # a dividend found late, inside the kept history
            connection.execute(
                "INSERT INTO corporate_action_current SELECT listing_id, provider, session_date, "
                "'CASH_DIVIDEND', NULL, 0.25, false, 'fixture', repeat('a', 64), 'ACTIVE', ? "
                "FROM raw_daily_bar_current WHERE listing_id = ? AND session_date = ?",
                [OBSERVED_AT.replace(tzinfo=None), ids[3], previous.formation_sessions[-2]],
            )
        elif correction == "sector":
            for table in ("sector_classification_current", "sector_classification_revision"):
                connection.execute(
                    f"UPDATE {table} SET sector_name = "
                    "CASE WHEN sector_name = 'Energy' THEN 'Technology' ELSE 'Energy' END "
                    "WHERE listing_id = ?",
                    [ids[1]],
                )
    # Each edit but the inserted action leaves the source identity as it was (no revision).
    assert (workspace_score_source_identity(daily_workspace) == old_identity) != (
        correction == "action"
    )
    actual = _capture(daily_workspace, LAST, WIDE, history=history)
    expected = _capture(daily_workspace, LAST, WIDE)
    assert actual.reused_history_hash is None
    restated = {
        "bar": (ids[1],),
        "action": (ids[3],),
        "closed_year": (ids[1],),
    }.get(correction, ())
    assert actual.restated_listing_ids == restated
    _same_preparation(expected, actual)


KERNELS = (*session_observation_factor_specs(), *session_liquidity_factor_specs())


@pytest.mark.parametrize("spec", KERNELS, ids=lambda spec: spec.factor_id)
def test_a_reviewed_per_listing_kernel_gives_a_listing_alone_its_full_frame_bytes(
    spec, monkeypatch
):
    """The reviewed set is every kernel the capture computes, and each one computes a listing
    subset exactly as within the whole frame; a new kernel fails here until reviewed."""
    reviewed = {
        *("at_own_high_share_63", "close_to_close", "gap", "gap_amplitude", "high_extension"),
        *("intraday", "intraday_amplitude", "low_extension", "range_position", "session_span"),
        *("return_run_length_21", "session_dollar_volume", "sessions_since_252_high"),
        *(
            "previous_close_excursion_intraday_adjusted_square",
            "previous_close_excursion_intraday_cross",
        ),
        "previous_close_excursion_scaled_span_square",
    }
    assert {kernel.factor_id for kernel in KERNELS} == PER_LISTING_EXTENSIONS == reviewed
    days, names = 300, ("A", "B", "C")
    close = 100.0 + np.sin(np.arange(days * 3, dtype=np.float64) / 7.0).reshape(days, 3)
    close[[60, 250], 1] = (200.0, 220.0)
    frame = pd.DataFrame(
        {
            "session_date": np.repeat([date(2024, 1, 1) + timedelta(i) for i in range(days)], 3),
            "listing_id": np.tile(names, days),
            "open_split_adjusted": (close * 0.99).reshape(-1),
            "high_split_adjusted": (close * 1.02).reshape(-1),
            "low_split_adjusted": (close * 0.98).reshape(-1),
            "close_split_adjusted": close.reshape(-1),
            "close_raw": close.reshape(-1),
            "volume_raw": np.tile((1000.0, 1500.0, 900.0), days),
        }
    )
    compute = default_extension_kernel_registry().compute
    whole, mask = compute(frame, spec), (frame["listing_id"] == "B").to_numpy()
    assert compute(frame[mask], spec).to_numpy().tobytes() == whole[mask].to_numpy().tobytes()
    # A Daily with all but its last session restored frames an owned recipe's declared history
    # and new session only, and a recipe without finite reuse the whole window.
    from alphalattice.control.product_host.composition import strategy_score_inputs as owner

    framed, append = [], owner.append_session_observation_values
    monkeypatch.setattr(
        owner,
        "append_session_observation_values",
        lambda source, *a, **k: framed.append(len(source)) or append(source, *a, **k),
    )
    values = whole.to_numpy(dtype=np.float64)
    lanes = owner._extension_columns(
        {name: frame[name].to_numpy() for name in frame.columns[2:]}, (spec,),
        tuple(frame["session_date"].iloc[::3]), names, training=False, training_columns={},
        restored={"formula::" + spec.factor_id: values[: (days - 1) * 3].reshape(days - 1, 3)},
        rebuilt=[],
    )  # fmt: skip
    assert lanes[spec.factor_id].tobytes() == values.tobytes()
    owned = spec in session_observation_factor_specs()
    assert framed == [(spec.minimum_observations if owned else days) * 3]


WIDE = (
    "RELATIVE_STOCK_CROSS_SECTION::mom_252_21::identity",
    "NON_NEUTRAL_STOCK_CROSS_SECTION::gap::identity",
)
"""A renewal day's Features: the model's plus a training factor the next day does not need."""


def _column_hashes(prepared):
    import hashlib

    return {
        name: hashlib.sha256(values.tobytes()).hexdigest()
        for name, values in workspace_observation_history_columns(prepared).items()
    }


def test_the_day_after_a_renewal_reuses_its_wider_history_as_a_cold_rebuild(daily_workspace):
    """The day after a renewal reuses its wider history as a cold rebuild."""
    store = AlphaCurrentArtifactStore(daily_workspace / "artifacts")
    previous = _publish(store, _capture(daily_workspace, FIRST, WIDE))
    history = AlphaCurrentArtifactStore(
        daily_workspace / "artifacts"
    ).load_workspace_observation_history(HISTORY_SCOPE)
    narrow = WIDE[:1]
    appended = _capture(daily_workspace, LAST, narrow, history)
    assert appended.reused_history_hash == previous.head_hash
    cold = _capture(daily_workspace, LAST, narrow)
    _same_preparation(cold, appended)
    assert _column_hashes(cold) == _column_hashes(appended)
    assert appended.dependency_prefix_hash == cold.dependency_prefix_hash
    # The publication the scoring owner makes of it: the renewal's wider parts are not shared,
    # the day's own columns are written, and the day after reuses them, sharing their parts.
    columns = workspace_observation_history_columns(appended)
    assert workspace_observation_history_reuse(history[0], appended, columns) is None
    with pytest.raises(Exception, match="workspace_observation_history_reuse_invalid"):
        _publish(store, appended, reuse=history[0])
    narrow_head = _publish(store, appended)
    again = _capture(
        daily_workspace, LAST, narrow, store.load_workspace_observation_history(HISTORY_SCOPE)
    )
    assert again.reused_history_hash == narrow_head.head_hash
    assert (
        workspace_observation_history_reuse(
            narrow_head, again, workspace_observation_history_columns(again)
        )
        == narrow_head
    )
    request = dict(
        formation=LAST,
        observed_at=OBSERVED_AT,
        expected_source_hash=workspace_score_source_identity(daily_workspace),
        ordered_feature_ids=narrow,
    )
    ordinary = build_workspace_score_inputs(daily_workspace, **request)
    reused = build_workspace_score_inputs(daily_workspace, **request, prepared=appended)
    for name in ("close", "volume", "market_context_values", "sector_trend_values"):
        np.testing.assert_array_equal(getattr(ordinary, name), getattr(reused, name))
    assert set(ordinary.formula_values) == set(reused.formula_values)
    for name, values in ordinary.formula_values.items():
        assert values.tobytes() == reused.formula_values[name].tobytes()


def test_a_kept_history_is_refused_for_more_columns_or_another_implementation(daily_workspace):
    """A kept history is refused for more columns or another implementation."""

    from alphalattice.control.product_host.composition.strategy_scoring import (
        workspace_observation_history_selection,
    )

    store = AlphaCurrentArtifactStore(daily_workspace / "artifacts")
    _publish(store, _capture(daily_workspace, FIRST, WIDE[:1]))
    history = store.load_workspace_observation_history(HISTORY_SCOPE)
    wider = _capture(daily_workspace, LAST, WIDE, history)
    assert wider.reused_history_hash is None
    _same_preparation(_capture(daily_workspace, LAST, WIDE), wider)
    binding = SimpleNamespace(
        strategy_package_id="package",
        component_id="component",
        source_kind="WORKSPACE_DATA_FEATURE",
        strategy_package_hash=fixture_digest("daily strategy package"),
    )
    same = workspace_observation_history_selection(
        binding, implementation=fixture_digest("daily score implementation")
    )
    assert same == workspace_observation_history_selection(
        binding, implementation=fixture_digest("daily score implementation")
    )
    assert same != workspace_observation_history_selection(
        binding, implementation=fixture_digest("other score implementation")
    )


@pytest.mark.parametrize("selection", ("installed", "predecessor", "unrecorded"))
def test_a_renewing_component_keeps_its_training_columns_on_a_day_it_does_not_renew(
    monkeypatch, selection, tmp_path
):
    """regression (the person's D2, 2026-10-15): a kept history held only that day's columns, so
    the renewal day rebuilt ten years cold; every capture now keeps the training columns."""
    from contextlib import nullcontext

    from alphalattice.capabilities.domain_contracts import identity_successors
    from alphalattice.control.product_host.composition import strategy_scoring as scoring
    from alphalattice.investment.alpha_research.scores.model_renewal import (
        AdmittedRenewingInference as Renewing,
    )

    inference, captured = object.__new__(Renewing), {}
    inference.authority = SimpleNamespace(
        training_factor_ids=("amihud_21",), supports=lambda _: True, model_set=SimpleNamespace()
    )
    inference.authority.model_set.ordered_feature_ids = ()

    def capture(_workspace, **kwargs):
        captured.update(kwargs)
        raise ValueError("causal execution split is invalid")  # the owner's own early return

    monkeypatch.setattr(scoring, "prepare_workspace_component_inputs", capture)
    previous = fixture_digest("previous score implementation")
    unrelated = fixture_digest("unrecorded score implementation")
    installed = scoring._implementation_hash()
    move = identity_successors.IdentityMove(
        scoring.IMPLEMENTATION_ROLE, previous, installed, "Read reuse", "Equal captured values"
    )
    ledger = tmp_path / identity_successors.FROZEN_SUCCESSORS_PATH
    ledger.parent.mkdir()
    ledger.write_text(
        json.dumps({"schema": "identity-successors", "version": 1, "moves": [asdict(move)]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        scoring, "predecessors", partial(identity_successors.predecessors, root=tmp_path)
    )
    binding = SimpleNamespace(
        strategy_package_id="p",
        component_id="c",
        source_kind="WORKSPACE_DATA_FEATURE",
        strategy_package_hash=fixture_digest("daily strategy package"),
    )
    implementation = {"installed": installed, "predecessor": previous, "unrecorded": unrelated}[
        selection
    ]
    held = (
        SimpleNamespace(
            selection_hash=scoring.workspace_observation_history_selection(
                binding, implementation=implementation
            )
        ),
        {},
    )
    owner = SimpleNamespace(
        _authority=lambda _: inference,
        store=SimpleNamespace(load_workspace_observation_history=lambda _, **__: held),
        session=SimpleNamespace(reads=lambda *, task_log=True: nullcontext(), workspace=None),
        clock=lambda: OBSERVED_AT,
    )
    prepare = scoring.StrategyScoringApplication.prepare_inputs
    assert (
        prepare(
            owner, binding, through=LAST, expected_source_hash=fixture_digest("daily score source")
        )
        is None
    )
    assert captured["training_factor_ids"] == ("amihud_21",)
    assert captured["history"] is (None if selection == "unrecorded" else held)


def test_a_reference_adjusted_series_restated_keeps_the_kept_history_warm(daily_workspace):
    """regression: the provider restated every adjusted series
    and the kept prefix went cold, though no captured value reads the reference's closes."""
    store = AlphaCurrentArtifactStore(daily_workspace / "artifacts")
    previous = _publish(store, _capture(daily_workspace, FIRST, WIDE[:1]))
    market = MarketDataRepository(daily_workspace)
    feature_state = FeatureStateRepository(market.database, market_data=market)
    with market.database.transaction() as connection:
        connection.execute(
            "UPDATE provider_adjusted_close_current SET adjusted_close = adjusted_close * 1.001 "
            "WHERE listing_id = ?",
            [feature_state.market_reference()["listing_id"]],
        )
    history = store.load_workspace_observation_history(HISTORY_SCOPE)
    appended = _capture(daily_workspace, LAST, WIDE[:1], history)
    assert appended.reused_history_hash == previous.head_hash
    _same_preparation(_capture(daily_workspace, LAST, WIDE[:1]), appended)


def test_a_head_without_listing_proofs_keeps_its_seal_and_reuses_whole(daily_workspace):
    """A head written without the optional proof parts is sealed as before (its JSON without
    them), verifies on load and reuses whole when its prefix proof holds. A head from before the
    proof's v3 kind never holds it, so the first update after upgrading is cold once."""
    from alphalattice.capabilities.domain_contracts.identity import canonical_hash

    store = AlphaCurrentArtifactStore(daily_workspace / "artifacts")
    prepared = _capture(daily_workspace, FIRST, WIDE[:1])
    head = store.publish_workspace_observation_history(
        scope_hash=HISTORY_SCOPE,
        selection_hash=HISTORY_SELECTION,
        dependency_prefix_hash=prepared.dependency_prefix_hash,
        formation_sessions=prepared.formation_sessions,
        ordered_listing_ids=prepared.ordered_listing_ids,
        stable_session_count=prepared.stable_session_count,
        columns=workspace_observation_history_columns(prepared),
        capacity=lambda count: None,
    )
    apart = {"head_hash", "axes_proof", "listing_digests", "listing_closed"}
    assert head.head_hash == canonical_hash(head.model_dump(mode="json", exclude=apart))
    history = store.load_workspace_observation_history(HISTORY_SCOPE)
    assert history is not None and history[0] == head
    appended = _capture(daily_workspace, LAST, WIDE[:1], history)
    assert appended.reused_history_hash == head.head_hash and not appended.restated_listing_ids


def _legacy(store, snapshot):
    """The record the release before blocks wrote: one whole npz and no block list."""
    record = snapshot.model_dump(mode="json", exclude={"snapshot_hash", "array_blocks"})
    legacy = seal_current_contract(
        FrozenScoreObservationSnapshot,
        {**record, "array_content_hash": snapshot.array_files[0]},
        "snapshot_hash",
    )
    store._publish("frozen-observation-snapshots", legacy, "snapshot_hash")
    return legacy


@pytest.mark.parametrize("upgraded", [True])
def test_three_consecutive_days_write_only_their_last_frozen_block(
    daily_workspace, monkeypatch, upgraded
):
    from alphalattice.foundation.data_layer import history

    store = AlphaCurrentArtifactStore(daily_workspace / "artifacts")
    folder = history.data_root() / "blobs"
    days = (date(2026, 7, 29), date(2026, 7, 30), date(2026, 7, 31))
    written = []
    for day in days:
        before = set(folder.iterdir()) if folder.exists() else set()
        source = build_workspace_score_inputs(
            daily_workspace,
            formation=day,
            observed_at=OBSERVED_AT,
            expected_source_hash=workspace_score_source_identity(daily_workspace),
            ordered_feature_ids=(),
        )
        # Upgraded: the first day's snapshot is a stored whole-history file, as before blocks.
        legacy = upgraded and day == days[0]
        with monkeypatch.context() as patch:
            if legacy:
                patch.setattr(artifacts, "FROZEN_BLOCK_SESSIONS", len(source.formation_sessions))
            snapshot = store.publish_frozen_observations(source, disposition="RECORDED_INPUT_QA")
        if legacy:
            snapshot = _legacy(store, snapshot)
            assert snapshot.array_blocks is None and "array_blocks" not in snapshot.model_dump()
            store.verify_frozen_observations(snapshot.snapshot_hash)
        written.append(set(folder.iterdir()) - before)
        loaded = store.load_frozen_observations(snapshot.snapshot_hash)
        for name in ("open", "close", "volume", "market_context_values", "sector_trend_values"):
            assert getattr(loaded, name).tobytes() == getattr(source, name).tobytes()
    # The first day of blocks (the upgrade's first day, after a stored whole file) writes every
    # block once; each later day only its last, the rest shared: about one block's bytes.
    first = int(upgraded)
    size = [sum(path.stat().st_size for path in w) for w in written]
    assert len(written[first]) == len(snapshot.array_files)
    assert [len(w) for w in written[first + 1 :]] == [1] * (2 - first)
    assert max(size[first + 1 :]) * len(snapshot.array_files) <= 2 * size[first]


@pytest.fixture(scope="module")
def split_history(tmp_path_factory):
    from alphalattice.control.workspace_runtime.reader_threads import apply_reader_threads
    from tests.researcher_methodology_surface.real_workspace import build_real_risk_workspace

    apply_reader_threads(4)
    return build_real_risk_workspace(
        tmp_path_factory.mktemp("split-chain"), symbols=("AAA", "BBB", "CCC", "DDD", "EEE")
    )


def test_a_split_reaches_the_kept_history_the_frozen_read_and_the_next_day_as_stored(
    split_history, monkeypatch
):
    """Three acquisitions reach advancing frozen readers as cold captures do; qualification and
    sealed ten-year chunk readback make this composition control take over ten seconds.
    """
    from contextlib import nullcontext

    from alphalattice.control.data_platform.data_decision_rule import DataDecisionRule
    from alphalattice.control.product_host.composition import strategy_scoring as scoring
    from alphalattice.foundation.market_data_ops.runtime.universe_maintenance import (
        CurrentUniverseMaintenance,
        CurrentUniverseMaintenanceStatus,
    )
    from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
    from alphalattice.foundation.market_data_ops.sources.manifest import (
        build_quality_filtered_research_manifest,
    )
    from alphalattice.foundation.market_data_ops.storage.rebase import recorded
    from tests.workspace_maintenance.local_data_provider import HeldDataProvider

    daily_workspace = split_history.workspace
    store = AlphaCurrentArtifactStore(daily_workspace / "artifacts")
    first = _capture(daily_workspace, FIRST, WIDE)
    _publish(store, first)
    listing, market = first.ordered_listing_ids[1], market_on_log(daily_workspace)
    acquisition = build_quality_filtered_research_manifest(
        split_history.manifest, eligible_listing_ids=(listing,)
    )
    provider = HeldDataProvider(daily_workspace, through=date(2026, 8, 5), window_days=4000)
    split_day = date(2026, 7, 30)
    for step, (ratio, noise, ex_date, through) in enumerate(
        ((3.0, 0.0, split_day, split_day), (1.0, 1e-7, split_day, LAST), (0.5, 0.0, LAST, LAST)),
        1,
    ):
        clock = OBSERVED_AT + timedelta(days=step, hours=23)  # after the acquired session closes
        provider.bars[listing] = [
            (
                day,
                *(v / ratio * (1 + noise) if day < ex_date else v for v in values[:4]),
                int(np.floor(values[4] * ratio + 0.5)) if day < ex_date else values[4],
            )
            for day, *values in provider.bars[listing]
        ]
        provider.adjusted[listing] = {
            day: value / ratio * (1 + noise) if day < ex_date else value
            for day, value in provider.adjusted[listing].items()
        }
        if ratio != 1:
            provider.actions[listing] += (
                CorporateActionEvent(listing, provider.name, ex_date, "SPLIT", ratio),
            )
        revisions = market.revision_count(listing)
        outcome = CurrentUniverseMaintenance(
            market,
            acquisition,
            provider,
            clock.date(),
            max_workers=1,
            adjusted_tolerance=1e-6,
            rebase_agreement=(1e-6, 1e-12),
        ).run(observed_at=clock)
        assert (outcome.status, outcome.failed) == (CurrentUniverseMaintenanceStatus.COMPLETED, 0)
        if noise:
            assert market.revision_count(listing) == revisions  # zero noisy-day bar revisions
        with market.database.read_transaction() as connection:
            receipts = recorded(connection, market.path, (listing,))
        assert len(receipts) == (1 if step < 3 else 2)
        with market.database.retain(read_only=True):
            history = store.load_workspace_observation_history(HISTORY_SCOPE)
            prepared = _capture(daily_workspace, through, WIDE, history, clock)
            assert [item.receipt_hash for item in prepared.rebases] == [
                item.receipt_hash for item in receipts
            ]
            # No research manifest declares a rule here: the shipped rule kept the rows, by name.
            assert prepared.rebases[-1].kept_rule_hash == DataDecisionRule().rule_hash
            _publish(store, prepared, rebases=prepared.rebases, kept_rows=prepared.kept_rows)
            request = dict(
                formation=through,
                observed_at=clock,
                expected_source_hash=workspace_score_source_identity(daily_workspace),
                ordered_feature_ids=WIDE,
            )
            cold = build_workspace_score_inputs(daily_workspace, **request)
            kept = build_workspace_score_inputs(
                daily_workspace, **request, prepared=prepared, borrow_prepared=True
            )
            snapshot = store.publish_frozen_observations(kept, disposition="RECORDED_INPUT_QA")
            read = store.load_frozen_observations(snapshot.snapshot_hash)
            for name in ("open", "high", "low", "close", "volume"):
                assert getattr(read, name).tobytes() == getattr(cold, name).tobytes()  # as stored
                with pytest.raises(ValueError):
                    getattr(read, name).setflags(write=True)
            for name, values in cold.formula_values.items():
                np.testing.assert_allclose(read.formula_values[name], values, rtol=1e-6, atol=1e-12)
    column = first.ordered_listing_ids.index(listing)
    assert read.close[0, column] == (first.ohlcv["close"][0, column] * (1 / 3)) * 2

    def features(source, formation):
        assert formation == through and source.source_binding_hash == snapshot.snapshot_hash
        lanes = [
            (getattr(kept, name), getattr(read, name), getattr(source, name))
            for name in ("open", "high", "low", "close", "volume")
        ]
        lanes.extend(
            (values, read.formula_values[name], source.formula_values[name])
            for name, values in kept.formula_values.items()
        )
        changed = 0
        for prepared_lane, stored_lane, inference_lane in lanes:
            np.testing.assert_array_equal(
                inference_lane.view(np.uint64), stored_lane.view(np.uint64)
            )
            if np.array_equal(prepared_lane.view(np.uint64), stored_lane.view(np.uint64)):
                assert np.shares_memory(inference_lane, prepared_lane), (
                    "inference recopied equal history"
                )
            else:
                changed += 1
            assert not inference_lane.flags.writeable
        assert changed, "the split fixture must exercise a changed published lane"
        return ()

    authority = SimpleNamespace(
        authority=SimpleNamespace(
            supports=lambda _: True,
            authority_hash=fixture_digest("split inference authority"),
            model_set=SimpleNamespace(ordered_feature_ids=WIDE),
        ),
        features=features,
    )
    monkeypatch.setattr(scoring, "build_workspace_score_inputs", lambda *_a, **_k: kept)
    monkeypatch.setattr(
        store,
        "publish_frozen_feature_preparation",
        lambda **_: SimpleNamespace(preparation_hash=snapshot.snapshot_hash),
    )
    owner = SimpleNamespace(
        _require_plan=lambda _: None,
        authority_for_formation=lambda *_: authority,
        store=store,
        session=SimpleNamespace(workspace=daily_workspace, reads=lambda **_: nullcontext()),
        _evidence=lambda *_: (),
    )
    plan = SimpleNamespace(
        binding=SimpleNamespace(source_kind="WORKSPACE_DATA_FEATURE"),
        formation_session=through,
        source_identity_hash=request["expected_source_hash"],
    )
    scoring.StrategyScoringApplication.execute_step(
        owner, plan, scoring.STAGES[1], lambda _: "", prepared_inputs=prepared
    )


@pytest.mark.proves("product_host.finished_component_backings_kept_for_pending_reads")
def test_a_finished_components_backings_stay_only_for_a_component_still_to_prepare():
    """A history several components read is held until the last of them finishes, then goes with
    the captures over it, whoever decoded it; a capture over a cold slot goes with its component."""
    from alphalattice.control.product_host.composition.strategy_score_inputs import StepBackings

    # A and B's slots name one history, C's another, D's slot is cold.
    backings = StepBackings({0: ("shared",), 1: ("shared",), 2: ("c",), 3: None})
    shared = {"close": object()}
    backings.decoded[("shared",)] = (shared, set())  # A decodes it
    backings.prepared[("A's formulas", id(shared))] = "A's capture"
    backings.prepared[("B's formulas", id(shared))] = "B's capture"  # B found it held
    backings.prepared[("D's formulas", None)] = "D's capture"

    backings.finished(0)  # A's last day: B still reads the history
    assert list(backings.decoded) == [("shared",)]
    assert len(backings.prepared) == 3

    backings.finished(1)  # B's last day: the history goes before C prepares
    assert backings.decoded == {}
    assert list(backings.prepared) == [("D's formulas", None)]

    backings.decoded[("c",)] = ({"close": object()}, set())  # C prepares
    backings.finished(3)  # D's last day: no cold slot is left
    assert backings.prepared == {}
    backings.finished(2)
    assert backings.decoded == {}
