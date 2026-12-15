from __future__ import annotations

from datetime import date, timedelta
from importlib import import_module
from pathlib import Path

import numpy as np
import pyarrow as pa
import pytest
from threadpoolctl import threadpool_info, threadpool_limits

from alphalattice.capabilities.domain_contracts.bounded_memo import (
    ScopedStageDigests,
    open_stage_digests,
    stage_digests,
)
from alphalattice.capabilities.domain_contracts.identity import canonical_hash, canonical_json
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    RawDailyBar,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    MarketProfile,
    UniverseManifest,
)
from alphalattice.investment.risk_research.contracts import (
    CausalRiskReturnChunk,
    CausalRiskReturnSurface,
    RiskHistoricalDiagnostics,
    RiskReturnOmissions,
    RiskUniverseEpoch,
    default_covariance_recipe,
    seal_contract,
)
from alphalattice.investment.risk_research.estimators.covariance import (
    RISK_NUMERICAL_THREAD_LIMIT,
    RiskNumericalError,
    estimate_dynamic_covariance,
    matrix_content_hash,
    numerical_environment,
    numerical_environment_hash,
    risk_numerical_thread_policy,
)
from alphalattice.investment.risk_research.evaluation import formation
from alphalattice.investment.risk_research.surfaces.artifacts import (
    HistoricalCovarianceReader,
    RiskArtifactError,
    RiskArtifactStore,
)
from alphalattice.investment.risk_research.surfaces.returns import (
    CausalRiskReturnReader,
    RiskReturnArtifactStore,
    RiskReturnSurfaceError,
    derive_risk_return_rows,
)
from tests._support.identity_fixtures import count_identity_hashes, fixture_digest

PLAYPEN_ROOT = Path(__file__).resolve().parents[3]


def _manifest(*, daily_price_basis: str = "split_adjusted") -> UniverseManifest:
    profile = MarketProfile(
        market_profile_id="test-us",
        display_name="Test",
        market="US",
        currency="USD",
        calendar_id="XNYS",
        provider="test",
        daily_price_basis=daily_price_basis,
        manifest_as_of=date(2026, 1, 3),
        data_validity_class="CURRENT_UNIVERSE_RESEARCH_ONLY",
    )
    listing = ManifestListing(
        listing_id="listing-a", symbol="AAA", mic="XNYS", provider_symbol="AAA"
    )
    return UniverseManifest(
        manifest_id="test",
        profile=profile,
        listings=(listing,),
        revision_sha256=fixture_digest("a"),
    )


def _bar(session: date, open_price: float) -> RawDailyBar:
    return RawDailyBar(
        listing_id="listing-a",
        provider="test",
        session_date=session,
        open=open_price,
        high=open_price,
        low=open_price,
        close=open_price,
        volume=100,
    )


def test_split_adjusted_reverse_split_does_not_create_a_false_return() -> None:
    first = date(2026, 1, 2)
    second = date(2026, 1, 3)
    rows = derive_risk_return_rows(
        manifest=_manifest(),
        listing_id="listing-a",
        symbol="AAA",
        bars=(_bar(first, 100.0), _bar(second, 100.0)),
        actions=(
            CorporateActionEvent(
                listing_id="listing-a",
                provider="test",
                effective_date=second,
                action_kind="SPLIT",
                new_shares_per_old_share=0.1,
            ),
        ),
        required_sessions=(first, second),
    )
    assert len(rows) == 1
    assert rows[0]["open_total_return_log"] == 0.0


def test_dividend_aware_log_return_and_missing_session_fail_closed(monkeypatch) -> None:
    first = date(2026, 1, 2)
    second = date(2026, 1, 3)
    rows = derive_risk_return_rows(
        manifest=_manifest(),
        listing_id="listing-a",
        symbol="AAA",
        bars=(_bar(first, 100.0), _bar(second, 101.0)),
        actions=(
            CorporateActionEvent(
                listing_id="listing-a",
                provider="test",
                effective_date=second,
                action_kind="CASH_DIVIDEND",
                cash_amount=1.0,
            ),
        ),
        required_sessions=(first, second),
    )
    assert float(rows[0]["open_total_return_log"]) == pytest.approx(np.log(1.02))
    with pytest.raises(
        RiskReturnSurfaceError, match=r"risk_research\.return_source_session_missing"
    ):
        derive_risk_return_rows(
            manifest=_manifest(),
            listing_id="listing-a",
            symbol="AAA",
            bars=(_bar(first, 100.0),),
            actions=(),
            required_sessions=(first, second),
        )

    sessions = tuple(first + timedelta(days=index) for index in range(4))
    complete = tuple(_bar(day, 100.0 + index) for index, day in enumerate(sessions))
    baseline = derive_risk_return_rows(
        manifest=_manifest(),
        listing_id="listing-a",
        symbol="AAA",
        bars=complete,
        actions=(),
        required_sessions=sessions,
    )
    for bars, traded, expected in (
        (complete, sessions, baseline),
        ((complete[0], complete[2], complete[3]), (sessions[0], *sessions[2:]), baseline[2:]),
        ((complete[0], complete[2], complete[3]), sessions, None),
    ):
        if expected is None:
            with pytest.raises(RiskReturnSurfaceError, match="return_source_session_missing"):
                derive_risk_return_rows(
                    manifest=_manifest(),
                    listing_id="listing-a",
                    symbol="AAA",
                    bars=bars,
                    actions=(),
                    required_sessions=sessions,
                    traded_sessions=traded,
                )
        else:
            actual = derive_risk_return_rows(
                manifest=_manifest(),
                listing_id="listing-a",
                symbol="AAA",
                bars=bars,
                actions=(),
                required_sessions=sessions,
                traded_sessions=traded,
            )
            assert actual == expected

    epoch = seal_contract(
        RiskUniverseEpoch,
        "epoch_hash",
        market_profile_id="test-us",
        universe_manifest_revision=fixture_digest("a"),
        panel_snapshot_hash=fixture_digest("b"),
        ordered_listing_ids=("listing-a",),
    )
    chunk = CausalRiskReturnChunk(
        year=2026,
        row_count=315,
        first_formation_session=second,
        last_formation_session=first + timedelta(days=315),
        content_hash=fixture_digest("c"),
        metadata_hash=fixture_digest("d"),
        uri="fixture",
    )
    values = dict(
        epoch=epoch,
        first_formation_session=second,
        last_formation_session=first + timedelta(days=315),
        formation_count=315,
        source_watermark_hash=fixture_digest("e"),
        chunks=(chunk,),
        limitations=("fixture",),
    )
    full = seal_contract(CausalRiskReturnSurface, "surface_hash", **values)
    assert "omissions" not in full.model_dump(mode="json")
    gap = RiskReturnOmissions(listing_id="listing-a", count=1, pairs=((first, second),))
    sparse = seal_contract(
        CausalRiskReturnSurface,
        "surface_hash",
        **(
            values | {"chunks": (chunk.model_copy(update={"row_count": 314}),), "omissions": (gap,)}
        ),
    )
    assert sparse.omissions == (gap,)
    with pytest.raises(ValueError, match="return_surface_row_count_invalid"):
        seal_contract(CausalRiskReturnSurface, "surface_hash", **(values | {"omissions": (gap,)}))

    surfaces = ((epoch, "epoch_hash"), (full, "surface_hash"))
    with monkeypatch.context() as probe, stage_digests():
        hashes = count_identity_hashes(probe)
        task = open_stage_digests()
        for _ in range(2):
            with stage_digests(ScopedStageDigests(task=task)):
                for record, _field in surfaces:
                    assert type(record).model_validate_json(record.model_dump_json()) == record
        for record, field in surfaces:
            payload = record.model_dump(mode="json", exclude={field})
            assert hashes[canonical_json(payload).encode()] == 1
        with stage_digests(), stage_digests(ScopedStageDigests(task=open_stage_digests())):
            for record, _field in surfaces:
                assert type(record).model_validate_json(record.model_dump_json()) == record
        for record, field in surfaces:
            payload = record.model_dump(mode="json", exclude={field})
            assert hashes[canonical_json(payload).encode()] == 2
        with (
            stage_digests(ScopedStageDigests(task=task)),
            pytest.raises(ValueError, match="return_surface_identity_invalid"),
        ):
            CausalRiskReturnSurface.model_validate(
                full.model_dump() | {"limitations": ("a different surface",)}
            )


def _returns(seed: int = 7, assets: int = 8) -> np.ndarray:
    generator = np.random.default_rng(seed)
    market = generator.normal(0.0, 0.009, size=(315, 1))
    idiosyncratic = generator.normal(0.0, 0.014, size=(315, assets))
    return market + idiosyncratic


def test_ewma_standardized_ledoit_wolf_covariance_golden() -> None:
    returns = _returns()
    listing_ids = tuple(f"listing-{index:02d}" for index in range(returns.shape[1]))
    result = estimate_dynamic_covariance(
        returns=returns,
        ordered_listing_ids=listing_ids,
        formation_session=date(2026, 1, 3),
    )
    expected_variance = np.var(returns[:63], axis=0, ddof=1)
    for row in returns[63:]:
        expected_variance = 0.94 * expected_variance + 0.06 * np.square(row)
    np.testing.assert_allclose(np.diag(result.matrix), expected_variance, rtol=1e-12)
    np.testing.assert_allclose(result.matrix, result.matrix.T, rtol=0.0, atol=0.0)
    scale = np.sqrt(np.diag(result.matrix))
    correlation = result.matrix / np.outer(scale, scale)
    np.testing.assert_allclose(np.diag(correlation), 1.0, rtol=0.0, atol=1e-12)
    assert result.diagnostics.minimum_eigenvalue > 0.0
    assert result.diagnostics.condition_number <= 1e12
    assert not result.matrix.flags.writeable
    assert result.diagnostics.matrix_hash == matrix_content_hash(result.matrix)


def test_covariance_axis_permutation_and_invalid_inputs() -> None:
    returns = _returns()
    listing_ids = tuple(f"listing-{index:02d}" for index in range(returns.shape[1]))
    baseline = estimate_dynamic_covariance(
        returns=returns,
        ordered_listing_ids=listing_ids,
        formation_session=date(2026, 1, 3),
    )
    permutation = np.asarray([3, 0, 7, 2, 1, 6, 5, 4])
    permuted = estimate_dynamic_covariance(
        returns=returns[:, permutation],
        ordered_listing_ids=tuple(listing_ids[index] for index in permutation),
        formation_session=date(2026, 1, 3),
    )
    np.testing.assert_allclose(
        permuted.matrix, baseline.matrix[np.ix_(permutation, permutation)], rtol=1e-12
    )
    with pytest.raises(RiskNumericalError, match="input_shape_invalid"):
        estimate_dynamic_covariance(
            returns=returns[:-1],
            ordered_listing_ids=listing_ids,
            formation_session=date(2026, 1, 3),
        )
    contaminated = returns.copy()
    contaminated[0, 0] = np.nan
    with pytest.raises(RiskNumericalError, match="input_non_finite"):
        estimate_dynamic_covariance(
            returns=contaminated,
            ordered_listing_ids=listing_ids,
            formation_session=date(2026, 1, 3),
        )


def test_risk_numerical_thread_policy_is_fixed_and_path_free(monkeypatch) -> None:
    """requirement: the Risk estimate and a formation's evaluation run at its fixed thread limit,
    and a pool that escapes it during the estimate is refused by name at the scope's exit."""
    returns = _returns()
    listing_ids = tuple(f"listing-{index:02d}" for index in range(returns.shape[1]))
    outputs = []
    for ambient_limit in (1, 4):
        with threadpool_limits(limits=ambient_limit), risk_numerical_thread_policy():
            assert all(
                int(pool["num_threads"]) <= RISK_NUMERICAL_THREAD_LIMIT
                for pool in threadpool_info()
                if pool.get("num_threads") is not None
            )
            outputs.append(
                estimate_dynamic_covariance(
                    returns=returns,
                    ordered_listing_ids=listing_ids,
                    formation_session=date(2026, 1, 3),
                )
            )
    np.testing.assert_array_equal(outputs[0].matrix, outputs[1].matrix)
    assert outputs[0].diagnostics == outputs[1].diagnostics
    assert outputs[0].diagnostics.numerical_environment_hash == numerical_environment_hash()
    environment = numerical_environment()
    assert environment["thread_limit"] == 1
    assert "filepath" not in str(environment)
    assert "site-packages" not in str(environment)
    counts: list[int] = []  # an evaluation's sums and eigenvalues, under a wider process count
    score = formation.gaussian_log_score_per_asset
    monkeypatch.setattr(
        formation,
        "gaussian_log_score_per_asset",
        lambda *args, **kwargs: (
            counts.extend(int(pool["num_threads"]) for pool in threadpool_info())
            or score(*args, **kwargs)
        ),
    )
    with threadpool_limits(limits=3):
        formation.evaluate_formation(
            estimate=outputs[0],
            next_session=date(2026, 1, 4),
            next_return=returns[-1],
            equal_weights=np.full(len(listing_ids), 1.0 / len(listing_ids)),
            sector_weights=np.full(len(listing_ids), 1.0 / len(listing_ids)),
            previous_matrix=outputs[1].matrix,
            previous_maximum_eigenvalue=outputs[1].diagnostics.maximum_eigenvalue,
        )
    assert counts and max(counts) <= RISK_NUMERICAL_THREAD_LIMIT
    views = iter(([], [{"num_threads": 2}]))  # at entry within it; at exit, a pool loaded since
    owner = "alphalattice.investment.risk_research.estimators.covariance"
    monkeypatch.setattr(f"{owner}.numerical_thread_pools", lambda: next(views))
    with pytest.raises(RiskNumericalError, match=r"policy_failed$"), risk_numerical_thread_policy():
        pass


@pytest.mark.parametrize(
    ("module_name", "function_name", "parameters"),
    (
        ("covariance", "estimate_dynamic_covariance", None),
        ("fast_slow", "estimate_fast_slow_covariance", {"blend_weight": 0.25}),
        ("diagonal", "estimate_diagonal_shrunk_covariance", {"correlation_shrinkage": 0.0}),
    ),
    ids=("dynamic", "fast-slow", "diagonal"),
)
def test_the_live_estimate_runs_single_threaded_whatever_the_ambient_threads(
    monkeypatch: pytest.MonkeyPatch, module_name, function_name, parameters
) -> None:
    """The live estimate runs single threaded whatever the ambient threads."""

    from alphalattice.investment.risk_research.contracts import default_covariance_recipe
    from alphalattice.investment.risk_research.estimators.catalog import (
        build_installed_risk_estimator_catalog,
    )
    from alphalattice.investment.risk_research.estimators.contracts import BoundRiskReturnInput

    owner = import_module(f"alphalattice.investment.risk_research.estimators.{module_name}")
    catalog = build_installed_risk_estimator_catalog()
    if parameters is None:
        envelope = catalog.seal_recipe(
            recipe_schema_id=owner.COVARIANCE_RECIPE_SCHEMA_ID,
            parameters=default_covariance_recipe().model_dump(mode="json"),
        )
    else:
        schema = next(
            value
            for name, value in vars(owner).items()
            if name.endswith("_RECIPE_SCHEMA_ID") and not name.startswith("COVARIANCE")
        )
        envelope = catalog.admit_recipe(
            capability_handle=schema, parameters=parameters, seed=0
        ).recipe
    adapter = catalog.resolve(envelope)
    returns = _returns(assets=120)
    listing_ids = tuple(f"listing-{index:03d}" for index in range(returns.shape[1]))
    observed: list[int] = []
    inner = getattr(owner, function_name)

    def watched(**kwargs):
        observed.append(
            max(
                int(pool["num_threads"])
                for pool in threadpool_info()
                if pool.get("num_threads") is not None
            )
        )
        return inner(**kwargs)

    monkeypatch.setattr(owner, function_name, watched)
    outputs = []
    for ambient_limit in (4, 2):
        with threadpool_limits(limits=ambient_limit):
            outputs.append(
                adapter.estimate(
                    recipe=envelope,
                    inputs=BoundRiskReturnInput.create(
                        return_surface_hash=fixture_digest("a"),
                        ordered_listing_ids=listing_ids,
                        formation_session=date(2026, 1, 3),
                        returns=returns,
                    ),
                )
            )
    assert observed == [RISK_NUMERICAL_THREAD_LIMIT, RISK_NUMERICAL_THREAD_LIMIT]
    assert outputs[0].eigenvalues.tobytes() == outputs[1].eigenvalues.tobytes()
    assert outputs[0].diagnostics == outputs[1].diagnostics


def test_packed_covariance_chunk_round_trip_and_single_lease(tmp_path: Path) -> None:
    returns = _returns(assets=5)
    listing_ids = tuple(f"listing-{index:02d}" for index in range(returns.shape[1]))
    first = estimate_dynamic_covariance(
        returns=returns,
        ordered_listing_ids=listing_ids,
        formation_session=date(2026, 1, 2),
        recipe=default_covariance_recipe(),
    )
    second = estimate_dynamic_covariance(
        returns=np.roll(returns, -1, axis=0),
        ordered_listing_ids=listing_ids,
        formation_session=date(2026, 1, 3),
    )
    store = RiskArtifactStore(tmp_path)
    chunk = store.publish_covariance_chunk(
        formation_sessions=(date(2026, 1, 2), date(2026, 1, 3)),
        matrices=(first.matrix, second.matrix),
        matrix_hashes=(first.diagnostics.matrix_hash, second.diagnostics.matrix_hash),
    )
    reader = HistoricalCovarianceReader(tmp_path)
    with reader.lease(chunk) as lease:
        first_read = lease.matrix(date(2026, 1, 2))
        second_read = lease.matrix(date(2026, 1, 3))
        np.testing.assert_array_equal(first_read, first.matrix)
        np.testing.assert_array_equal(second_read, second.matrix)
        assert first_read is not second_read
        assert not first_read.flags.writeable
        assert not second_read.flags.writeable
        with pytest.raises(RiskArtifactError, match="already_active"), reader.lease(chunk):
            pass
    with pytest.raises(RiskArtifactError, match="lease_closed"):
        lease.matrix(date(2026, 1, 2))

    path = store.chunk_path(chunk)
    damaged = bytearray(path.read_bytes())
    damaged[0] ^= 1
    path.write_bytes(damaged)
    with pytest.raises(RiskArtifactError, match="chunk_tampered"), reader.lease(chunk):
        pass


class _FixtureReturnReader:
    def __init__(self, sessions: tuple[date, ...], values: np.ndarray) -> None:
        self.sessions = sessions
        self.values = values

    def available_sessions(self, _surface: CausalRiskReturnSurface) -> tuple[date, ...]:
        return self.sessions

    def read_sessions(
        self,
        _surface: CausalRiskReturnSurface,
        sessions: tuple[date, ...],
    ) -> np.ndarray:
        positions = {session: index for index, session in enumerate(self.sessions)}
        output = self.values[[positions[session] for session in sessions]]
        output.setflags(write=False)
        return output


def test_unadjusted_risk_return_basis_fails_closed() -> None:
    first = date(2026, 1, 2)
    second = first + timedelta(days=1)
    with pytest.raises(RiskReturnSurfaceError, match="return_price_basis_unsupported"):
        derive_risk_return_rows(
            manifest=_manifest(daily_price_basis="unadjusted"),
            listing_id="listing-a",
            symbol="AAA",
            bars=(_bar(first, 10.0), _bar(second, 100.0)),
            actions=(
                CorporateActionEvent(
                    listing_id="listing-a",
                    provider="test",
                    effective_date=second,
                    action_kind="SPLIT",
                    new_shares_per_old_share=0.1,
                ),
            ),
            required_sessions=(first, second),
        )


@pytest.mark.proves("risk_research.return_chunk_admitted_once_per_reader")
def test_a_reader_admits_each_return_chunk_once_and_reads_its_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, recording_history: str
) -> None:
    """requirement: a Risk return reader admits each chunk of its surface once and reads every
    window, complete or with its declared omissions, from the catalog's rows."""
    first = date(2026, 1, 2)
    second = first + timedelta(days=1)
    third = second + timedelta(days=1)
    rows = derive_risk_return_rows(
        manifest=_manifest(),
        listing_id="listing-a",
        symbol="AAA",
        bars=(_bar(first, 100.0), _bar(second, 101.0), _bar(third, 102.0)),
        actions=(),
        required_sessions=(first, second, third),
    )
    store = RiskReturnArtifactStore(tmp_path)
    chunk = store.publish_chunk(pa.Table.from_pylist(rows[:1]))
    later = store.publish_chunk(pa.Table.from_pylist(rows[1:]))
    epoch = seal_contract(
        RiskUniverseEpoch,
        "epoch_hash",
        market_profile_id="test-us",
        universe_manifest_revision=fixture_digest("a"),
        panel_snapshot_hash=fixture_digest("b"),
        ordered_listing_ids=("listing-a",),
    )
    surface = CausalRiskReturnSurface.model_construct(
        kind="CausalRiskReturnSurface",
        epoch=epoch,
        first_formation_session=second,
        last_formation_session=third,
        formation_count=2,
        source_watermark_hash=fixture_digest("c"),
        chunks=(chunk, later),
        limitations=("fixture",),
        surface_hash=fixture_digest("d"),
    )
    certifications = {}
    admit = RiskReturnArtifactStore.admit

    def count_certification(owner, value):
        key = (owner, value.content_hash)
        certifications[key] = certifications.get(key, 0) + 1
        observed = certifications[key]
        assert observed <= 1, (
            f"COUNT STOP op=admit observed={observed} budget=1 way_on=retain_reader_certification"
        )
        return admit(owner, value)

    with monkeypatch.context() as counts:
        counts.setattr(RiskReturnArtifactStore, "admit", count_certification)
        for _ in range(2):
            reader = CausalRiskReturnReader(tmp_path)
            assert reader.available_sessions(surface) == (second, third)
            assert reader.read_sessions(surface, (second, third)).shape == (2, 1)
            assert reader.read_sessions(surface, (second,)).shape == (1, 1)
            assert reader.available_sessions(surface) == (second, third)
        assert len(certifications) == 4
        assert set(certifications.values()) == {1}
        with pytest.raises(AssertionError, match="COUNT STOP"):
            reader.artifacts.admit(chunk)
    other = derive_risk_return_rows(
        manifest=_manifest(),
        listing_id="listing-b",
        symbol="BBB",
        bars=(_bar(first, 90.0), _bar(second, 91.0)),
        actions=(),
        required_sessions=(first, second),
    )
    sparse_chunk = store.publish_chunk(pa.Table.from_pylist((*rows, *other)))
    sparse_epoch = seal_contract(
        RiskUniverseEpoch,
        "epoch_hash",
        market_profile_id="test-us",
        universe_manifest_revision=fixture_digest("a"),
        panel_snapshot_hash=fixture_digest("b"),
        ordered_listing_ids=("listing-a", "listing-b"),
    )
    sparse = surface.model_copy(
        update={
            "epoch": sparse_epoch,
            "chunks": (sparse_chunk,),
            "surface_hash": fixture_digest("e"),
            "omissions": (
                RiskReturnOmissions(listing_id="listing-b", count=1, pairs=((second, third),)),
            ),
        }
    )
    reader = CausalRiskReturnReader(tmp_path)
    first_window = reader.read_window(sparse, (second,))
    last_window = reader.read_window(sparse, (third,))
    assert first_window.ordered_listing_ids == ("listing-a", "listing-b")
    assert first_window.excluded_listing_ids == () and first_window.returns.shape == (1, 2)
    assert last_window.ordered_listing_ids == ("listing-a",)
    assert last_window.excluded_listing_ids == ("listing-b",) and last_window.returns.shape == (
        1,
        1,
    )
    with pytest.raises(RiskReturnSurfaceError, match="return_read_incomplete"):
        reader.read_sessions(sparse, (third,))
    undeclared = sparse.model_copy(update={"omissions": None, "surface_hash": fixture_digest("f")})
    with pytest.raises(RiskReturnSurfaceError, match="return_read_incomplete"):
        CausalRiskReturnReader(tmp_path).read_window(undeclared, (third,))


def test_historical_diagnostics_accepts_only_complete_or_legacy_metric_group() -> None:
    evaluation = {
        "formation_session": "2026-01-02",
        "next_session": "2026-01-03",
        "matrix_hash": fixture_digest("a"),
        "shrinkage": 0.2,
        "minimum_eigenvalue": 0.001,
        "maximum_eigenvalue": 0.02,
        "condition_number": 20.0,
        "trace": 0.1,
        "average_correlation": 0.2,
        "top_one_eigenvalue_share": 0.3,
        "top_five_eigenvalue_share": 0.6,
        "gaussian_log_score_per_asset": 1.0,
        "equal_weight_predicted_variance": 0.001,
        "equal_weight_realized_squared_return": 0.002,
        "sector_balanced_predicted_variance": 0.001,
        "sector_balanced_realized_squared_return": 0.002,
        "trace_ratio": None,
        "frobenius_delta_ratio": None,
        "leading_eigenvalue_delta_ratio": None,
    }
    payload = {
        "kind": "RiskHistoricalDiagnostics",
        "epoch_hash": fixture_digest("b"),
        "recipe_hash": fixture_digest("c"),
        "evaluations": [evaluation],
    }
    payload["diagnostics_hash"] = canonical_hash(payload)
    historical = RiskHistoricalDiagnostics.model_validate(payload)
    assert historical.evaluations[0].annualized_volatility_median is None

    partial = dict(evaluation, annualized_volatility_minimum=0.1)
    with pytest.raises(ValueError, match="formation_diagnostics_incomplete"):
        RiskHistoricalDiagnostics.model_validate(
            {
                **payload,
                "evaluations": [partial],
                "diagnostics_hash": fixture_digest("d"),
            }
        )
