"""A strategy's days read from a real workspace, before and after a data update corrects it.

integration: a day is read from the workspace's own store and the machine's market history, both
written by the runtime that makes a data update; a day known at one moment must read the same
ever after.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple
from uuid import UUID, uuid4

import duckdb
import numpy as np
import pandas as pd
import pytest
from numpy.typing import NDArray

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.data_platform.runtime import PreFactorStatus
from alphalattice.control.product_host.composition.strategy_score_inputs import (
    prepare_workspace_component_inputs,
    workspace_score_source_identity,
)
from alphalattice.control.product_host.composition.workspace import WorkspaceRuntime
from alphalattice.control.product_host.maintenance.data_update import bind_existing_data_workspace
from alphalattice.control.task_control.strategy_learning import Learns
from alphalattice.foundation.data_layer import history, history_runtime, log, project
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.contracts import (
    FeatureBuildRequest,
    FeatureBuildStatus,
    FeatureInvalidation,
)
from alphalattice.foundation.feature_engine.runtime import strategy_days
from alphalattice.foundation.feature_engine.runtime.past_rows import (
    Builds,
    builds,
    rows_held,
    sectors_at,
)
from alphalattice.foundation.feature_engine.runtime.prices_then import moved_since
from alphalattice.foundation.feature_engine.runtime.strategy_day_export import export_days
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    StrategyDay,
    closed_sessions,
    first_difference,
    industries,
    moments,
)
from alphalattice.foundation.feature_engine.runtime.strategy_training import past_days
from alphalattice.foundation.market_data_ops.runtime.remediation import DataOperationsRequest
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.market_moments import markets_at
from alphalattice.kernel.clock import wall_time_ns
from alphalattice.kernel.resources import ResourceAmounts, ResourceLease, use_resource_lease
from tests._support.workspace_maintenance_fixtures import qualified as qualified
from tests._support.workspace_maintenance_fixtures import qualified_seed as qualified_seed
from tests.portfolio_strategy_lab.local_web_support import admit_market_fixture
from tests.pytest_environment import ConfigMonkeyPatch, closure_on_log
from tests.researcher_methodology_surface.real_workspace import SYMBOLS
from tests.researcher_methodology_surface.session_workspace import copy_workspace
from tests.workspace_maintenance.local_data_provider import (
    NOW,
    RecordingProvider,
    recording_provider,
)
from tests.workspace_maintenance.registries import registry_of

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/runtime/strategy_days.py"

FORMED, NEXT = date(2026, 7, 31), date(2026, 8, 3)
"""The last session the workspace holds before its update, and the one the update brings."""
CORRECTED = SYMBOLS[1]
DONE = NOW + timedelta(minutes=30)
"""When the update that began at NOW had ended."""


def us(at: datetime) -> int:
    return int(at.timestamp()) * 1_000_000


class Corrected(RecordingProvider):
    """Restates one name's last bar the workspace holds, and serves the session after it."""

    def fetch_daily(
        self, symbols: Sequence[str], *, start: date, end: date
    ) -> Mapping[str, list[dict[str, Any]]]:
        served: Mapping[str, list[dict[str, Any]]]
        served = super().fetch_daily(symbols, start=start, end=end)
        for row in served.get(CORRECTED, ()):
            if row["session_date"] == FORMED.isoformat():
                for price in ("open", "high", "low", "close"):
                    row[price] *= 1.01
        return served


class Lived(NamedTuple):
    """A served workspace after its update, with what it knew of FORMED before: read at the moment
    `before`, on the machine's own clock, and the update done by `after`."""

    workspace: Path
    before: int
    after: int
    seen: StrategyDay
    learned: tuple[str, float]


LEARNS = Learns("quarter", 60, 5)


def learned(
    workspace: Path, now: int, fit: date, lived: dict[date, int] | None = None
) -> tuple[str, float]:
    """What a fit on a day would be given, as one digest, and the last return it has of the name
    the update corrects."""
    scratch = workspace.parent
    fits = past_days(
        workspace, FeatureCatalog.load(), LEARNS, (fit,), scratch, now_us=now, lived=lived or {}
    )
    for _, past in fits:
        with past.written(scratch) as table:
            *_, last = past.blocks()
            corrected = last.names == past.names.index(CORRECTED)
            return table.digest, float(last.followed[corrected][0])
    raise AssertionError("no fit was given its past days")


def read(
    workspace: Path, now: int, *days: date, lived: dict[date, int] | None = None
) -> list[StrategyDay]:
    read_days = strategy_days.strategy_days(
        workspace, FeatureCatalog.load(), days, now_us=now, lived=lived or {}
    )
    return list(read_days)


@pytest.fixture(scope="module")
def updated(qualified: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Lived]:
    """The workspace after an update corrected a bar it had read. The product runs at NOW, so the
    machine's history, new here, starts on the morning of that day: its log never steps back, and
    one moment must lie on the same side in both."""
    with ConfigMonkeyPatch.context() as machine:
        folder = tmp_path_factory.mktemp("lived")
        history.close_history()  # a wider fixture may have read on the worker's own log
        machine.setenv("ALPHALATTICE_DATA_ROOT", str(folder / "data"))
        earlier = wall_time_ns() - us(NOW - timedelta(hours=12)) * 1000
        for part in (log, history_runtime, project):
            machine.setattr(part, "wall_time_ns", lambda: wall_time_ns() - earlier)
        workspace = copy_workspace(qualified, folder / "workspace")
        manifest = bind_existing_data_workspace(workspace)
        admit_market_fixture(workspace, manifest.workspace_id)
        closure_on_log(workspace)
        history.open_history(manifest.workspace_id, workspace.name, workspace)
        try:
            before = log.wall_time_ns() // 1000
            _published(workspace, NOW - timedelta(hours=46))
            (seen,) = read(workspace, before, FORMED)
            given = learned(workspace, before, FORMED)
            _correct(workspace)
            _published(workspace, DONE)
            yield Lived(workspace, before, us(NOW + timedelta(hours=1)), seen, given)
        finally:
            history.close_history()


def _correct(workspace: Path) -> None:
    """The two writes of a data update, by the runtime that makes them: the provider's bars, one
    of them restated, and the factor rows those bars change. The later session comes to three of
    the names, and the rows are computed in this process, as a small first preparation's are. All of
    it is one market update, published once at its end."""
    market = MarketDataRepository(workspace)
    with market.writing():
        names = market.current_quality_filtered_research_manifest(
            market_profile_id=strategy_days.LIST
        )
        runtime = WorkspaceRuntime.create(
            workspace=workspace,
            manifest=names,
            provider=Corrected(SYMBOLS, recording_provider().sessions),
            artifact_root=workspace / "artifacts",
            max_live_symbols=len(SYMBOLS),
        )
        try:
            features = runtime.feature_foundation
            features.prepare_in_host = True
            features.refresh_spy(as_of_session=NEXT, observed_at=NOW)
            reference = features.feature_state.market_reference("SPY")
            assert reference is not None
            listings = {
                symbol: names.listing_for_symbol(symbol).listing_id for symbol in SYMBOLS[:3]
            }
            prepared = runtime.data_operations.prepare(
                DataOperationsRequest.create(
                    source_handoff_id=UUID(int=1),
                    session_id=UUID(int=2),
                    manifest_revision=names.revision_sha256,
                    listing_ids=tuple(listings.values()),
                    symbols=tuple(listings),
                    requested_range_start=FORMED,
                    as_of_session=NEXT,
                    research_goal="one restated bar and the session after it",
                ),
                observed_at=NOW,
            )
            assert prepared.status is PreFactorStatus.DATA_READY, prepared
            restated = FeatureInvalidation(
                "ohlc_correction",
                listing_id=listings[CORRECTED],
                earliest_session=FORMED,
                affected_sessions=(FORMED,),
            )
            with use_resource_lease(ResourceLease(uuid4(), ResourceAmounts(cpu=1, workers=1))):
                built = features.build(
                    FeatureBuildRequest.create(
                        manifest_revision=names.revision_sha256,
                        catalog=features.catalog.binding,
                        spy_revision=reference["revision_hash"],
                        history_start=strategy_days.sessions_held(workspace)[0] + timedelta(days=1),
                        as_of_session=NEXT,
                        invalidations=(restated,),
                    ),
                    observed_at=NOW,
                    compose_panel=False,
                )
            assert built.status is FeatureBuildStatus.COMPLETED, built
        finally:
            runtime.close()


def _published(workspace: Path, at: datetime) -> None:
    """A data update's last write: the receipt that says it is done."""
    registry = registry_of(MarketDataRepository(workspace).database.path)
    hour = {"receipt_hash": "", "published_us": round(at.timestamp() * 1_000_000)}
    registry._write(
        lambda log: registry._record(
            log, "data_update.received", at.isoformat(), hour, at=at, text="{}"
        )
    )


def _captured(workspace: Path, factors: tuple[str, ...]) -> dict[str, dict[str, float]]:
    """FORMED's factor values as the Daily's own scoring captures them, by listing."""
    inputs = prepare_workspace_component_inputs(
        workspace,
        through=FORMED,
        observed_at=NOW - timedelta(hours=12),
        expected_source_hash=workspace_score_source_identity(workspace),
        ordered_feature_ids=tuple(f"NON_NEUTRAL_STOCK_CROSS_SECTION::{one}" for one in factors),
    )
    return {
        factor: dict(zip(inputs.ordered_listing_ids, values[-1], strict=True))
        for factor, values in inputs.formula_values.items()
        if factor in factors
    }


@pytest.mark.proves("feature_engine.a_past_day_reads_as_it_was_known")
def test_a_day_keeps_its_bytes_after_a_correction_and_a_later_day(updated: Lived) -> None:
    """The day as known before the update is given back after it, though the update rewrote the
    price and the factor rows it was read from; as known today it differs, and the difference
    names its field, its name and both versions."""
    (again,) = read(updated.workspace, updated.after, FORMED, lived={FORMED: updated.before})
    today, later = read(
        updated.workspace, updated.after, FORMED, NEXT, lived={FORMED: updated.after}
    )
    seen = updated.seen

    assert first_difference(seen, again) is None
    assert again.table.message(0, {}) == seen.table.message(0, {})
    assert (seen.revisions.lived, again.revisions.lived) == (True, True)
    told = first_difference(seen, today)
    assert told is not None and told.startswith(f"factors, {CORRECTED} "), told
    assert f"known_us {updated.before} then, {updated.after} now" in told
    column = seen.table.names.index(CORRECTED)
    assert today.table.returns[-1, column] > seen.table.returns[-1, column]
    assert later.table.sessions[-2:] == (FORMED, NEXT)
    told_then = dict(zip(seen.listings, seen.table.sectors, strict=True))
    assert industries(updated.workspace, FORMED, known_us=updated.before) == told_then
    read_then = updated.workspace, FeatureCatalog.load(), updated.before, FORMED, FORMED
    assert moved_since(*read_then) == (True, NEXT), "a company of the list was written again"


@pytest.mark.proves("feature_engine.a_past_fit_is_given_what_its_day_knew")
def test_a_fit_made_again_after_a_correction_is_given_what_it_had(updated: Lived) -> None:
    """The last return a fit on the corrected day learns from ends at that day's open. Made again
    after the update as it was known then, the fit is given the same bytes. As known today its
    last return is one hundredth of the price higher."""
    then = learned(updated.workspace, updated.after, FORMED, {FORMED: updated.before})
    today = learned(updated.workspace, updated.after, FORMED, {FORMED: updated.after})

    assert then == updated.learned and today[0] != then[0]
    assert 1.0 + today[1] == pytest.approx(1.01 * (1.0 + then[1]))


@pytest.mark.proves("feature_engine.the_live_and_the_past_day_are_one_projection")
def test_a_day_replays_what_the_daily_captured(updated: Lived, qualified: Path) -> None:
    """The Daily captures the day where no bar of it was restated and no later day came, in the
    workspace `updated` began as. Read again after both, the day holds each listing's own value of
    each factor, to the byte."""
    (again,) = read(updated.workspace, updated.after, FORMED, lived={FORMED: updated.before})
    (today,) = read(updated.workspace, updated.after, FORMED, lived={FORMED: updated.after})

    held = _captured(qualified, again.table.factor_ids)
    captured = np.array(
        [[held[name][one] for name in again.table.factor_ids] for one in again.listings]
    )

    assert captured.tobytes() == again.table.factors.tobytes()
    assert captured.tobytes() != today.table.factors.tobytes()


@pytest.mark.proves("feature_engine.the_live_and_the_past_day_are_one_projection")
@pytest.mark.parametrize(
    ("first", "picked", "corrected"),
    [
        pytest.param(date(2026, 3, 2), (0, 63, 64, -1), False, id="one-moment"),
        pytest.param(date(2026, 7, 28), (0, 1, 4), True, id="many-moments"),
    ],
)
def test_a_span_gives_each_day_the_bytes_it_has_alone(
    updated: Lived, monkeypatch: pytest.MonkeyPatch, first, picked, corrected
) -> None:
    """Days read together and one by one are equal: across more than one read of factor rows, and
    at moments in turn after and before the correction, two more than one read of the market
    takes."""
    monkeypatch.setattr(world_reads, "MOMENTS", 3)
    days = closed_sessions(first, NEXT, known_us=updated.after)
    lived = {FORMED: updated.after}
    if corrected:
        lived = {
            day: updated.before + place if place % 2 else updated.after - place
            for place, day in enumerate(days)
        }

    together = read(updated.workspace, updated.after, *days, lived=lived)
    alone = [read(updated.workspace, updated.after, days[at], lived=lived)[0] for at in picked]

    pairs = zip([together[at] for at in picked], alone, strict=True)
    assert [first_difference(*pair) for pair in pairs] == [None] * len(picked)
    assert {len(day.table.sessions) for day in together} == {strategy_days.RETURNS}
    seen = together[-2].table.message(0, {}) == updated.seen.table.message(0, {})
    assert (days[-2], seen) == (FORMED, corrected)
    stood = sum(day.revisions.lived for day in together)
    counted = strategy_days.as_they_stood(
        updated.workspace, days, now_us=updated.after, lived=lived
    )
    assert counted == {"as_they_stood": stood, "from_history": len(days) - stood}
    assert 1 <= stood < len(days) or corrected


@pytest.mark.proves("feature_engine.a_past_day_reads_as_it_was_known")
def test_one_read_of_many_moments_is_world_s_own_read_of_each(updated: Lived) -> None:
    """The closes and actions one statement gives each moment are those world's relation at that
    moment gives, the corrected close on its own side of the correction."""
    moments = [updated.after, updated.before, updated.before - 1, updated.after - 1]
    path, span = MarketDataRepository(updated.workspace).path, [date(2025, 1, 2), NEXT]
    with world_reads.reading(path) as world:
        assert world is not None
        listings = world.sql(f"SELECT DISTINCT listing_id FROM {world_reads.bars()}").fetchall()
        names = sorted(name for (name,) in listings)

        def at(moment: int, table: str, columns: str, day: str) -> set[tuple[Any, ...]]:
            held = world_reads.relations(moment, moment, names)[table]
            query = f"SELECT listing_id, {day}, {columns} FROM {held} WHERE {day} BETWEEN ? AND ?"
            return set(world.sql(query, params=span).fetchall())

        closes = [at(moment, "bars", "close", "session_date") for moment in moments]
        paid = [at(moment, "actions", "action_kind", "effective_date") for moment in moments]

    held = markets_at(path, moments, names, *span)

    assert held is not None
    assert [
        set(
            zip(
                (names[column] for column in one.columns),
                one.sessions.tolist(),
                one.prices.tolist(),
                strict=True,
            )
        )
        for one in held
    ] == closes
    assert [
        {
            (event.listing_id, event.effective_date, event.action_kind)
            for events in one.actions.values()
            for event in events
        }
        for one in held
    ] == paid
    assert closes[0] == closes[3] != closes[1] == closes[2]
    formed = [{row for row in one if row[1] == FORMED} for one in closes[:2]]
    assert len(formed[0] - formed[1]) == 1  # the one restated close


@pytest.mark.proves("feature_engine.a_day_handed_out_keeps_no_writer_waiting")
def test_a_writer_waits_for_no_day_that_was_handed_out(updated: Lived) -> None:
    """Whoever reads a span may be minutes over each of its days, and a data update opens the
    same file meanwhile."""
    asked = (FORMED, NEXT)
    days = strategy_days.strategy_days(
        updated.workspace, FeatureCatalog.load(), asked, now_us=updated.after, lived={}
    )
    first = next(days)

    def write() -> str:
        database = MarketDataRepository(updated.workspace).database
        with database.retain(read_only=False, wait_seconds=1.0):
            return "opened"

    with ThreadPoolExecutor(1) as another:
        written = another.submit(write).result()

    assert written == "opened"
    assert [day.table.day for day in (first, *days)] == list(asked)


@pytest.mark.proves("feature_engine.the_year_that_judges_a_file_is_not_handed_out")
def test_an_export_holds_the_days_as_they_are_read_and_ends_a_year_early(updated: Lived) -> None:
    """The last session held is 3 August 2026, so an export ends by 3 August 2025: a span past it
    is refused with the day it may reach, and one inside it holds every session's own values."""
    first, last = date(2025, 7, 28), date(2025, 8, 3)

    def export(last: date) -> dict[str, Any]:
        catalog, now_us = FeatureCatalog.load(), updated.after
        return export_days(
            updated.workspace, catalog, first=first, last=last, now_us=now_us, lived={}
        )

    made = export(last)
    with pytest.raises(DataError, match="ends by 2025-08-03") as refused:
        export(last + timedelta(days=1))

    factors = pd.read_parquet(Path(made["folder"]) / "factors")
    sessions = closed_sessions(first, last, known_us=updated.after)
    days = read(updated.workspace, updated.after, *sessions)
    assert (made["sessions"], made["last"]) == (5, "2025-08-01")
    written = factors[list(days[0].table.factor_ids)].to_numpy(dtype=float)
    np.testing.assert_array_equal(written, np.concatenate([day.table.factors for day in days]))
    assert refused.value.failure.code == "strategy_days.year_kept_shut"


@pytest.mark.proves("feature_engine.a_past_day_that_moved_is_refused_by_name")
@pytest.mark.parametrize(
    ("day", "known", "code"),
    [
        pytest.param(FORMED, date(2026, 8, 1), "symbol_not_known", id="before-any-price"),
        pytest.param(date(2026, 8, 1), date(2026, 8, 5), "not_a_closed_session", id="no-session"),
        pytest.param(NEXT, NEXT, "not_a_closed_session", id="not-closed-yet"),
    ],
)
def test_a_day_that_was_not_known_is_refused(updated: Lived, day, known, code) -> None:
    """No later value stands in for one the machine did not hold at the day's moment, the noon of
    `known`."""
    noon = us(datetime(known.year, known.month, known.day, 12, tzinfo=UTC))
    with pytest.raises(DataError) as refused:
        read(updated.workspace, updated.after, day, lived={day: noon})

    assert refused.value.failure.code == f"strategy_days.{code}"


@pytest.mark.proves("feature_engine.a_past_day_that_moved_is_refused_by_name")
def test_a_refused_day_takes_none_of_the_days_before_it(updated: Lived) -> None:
    """Days read together are handed out up to the first that is refused."""
    days = closed_sessions(date(2026, 7, 27), FORMED, known_us=updated.after)
    lived = {day: updated.after - place for place, day in enumerate(days)}
    lived[days[2]] = us(datetime(2026, 7, 29, 12, tzinfo=UTC))  # the day's own noon
    read_days = strategy_days.strategy_days(
        updated.workspace, FeatureCatalog.load(), days, now_us=updated.after, lived=lived
    )

    given = [next(read_days).table.day, next(read_days).table.day]
    with pytest.raises(DataError) as refused:
        next(read_days)

    assert given == list(days[:2])
    assert refused.value.failure.code == "strategy_days.not_a_closed_session"


@pytest.mark.proves("feature_engine.a_past_day_that_moved_is_refused_by_name")
def test_a_row_whose_inputs_moved_is_refused(updated: Lived, monkeypatch) -> None:
    """A rewritten row is computed again only from the inputs its receipt names: one session
    more than its build read, on the holiday of 3 July, is another input."""
    whole, holiday = strategy_days.closed_sessions, date(2026, 7, 3)

    def longer(start: date, end: date, *, known_us: int) -> tuple[date, ...]:
        days = whole(start, end, known_us=known_us)
        return tuple(sorted({*days, holiday})) if start < holiday < end else days

    monkeypatch.setattr(strategy_days, "closed_sessions", longer)

    with pytest.raises(DataError, match="its prices or corporate actions moved since") as refused:
        read(updated.workspace, updated.after, FORMED, lived={FORMED: updated.before})

    assert refused.value.failure.code == "feature.past_row_unavailable"


@pytest.mark.proves("feature_engine.a_past_day_that_moved_is_refused_by_name")
def test_a_row_of_an_unfinished_build_was_not_known(updated: Lived) -> None:
    """A row carries the time its build began. Until the update is done the day has no reading,
    and from then on it has the build's."""
    began, done = us(NOW) + 1, us(DONE)
    with pytest.raises(DataError) as refused:
        read(updated.workspace, updated.after, FORMED, lived={FORMED: began})

    (read_then,) = read(updated.workspace, updated.after, FORMED, lived={FORMED: done})
    (today,) = read(updated.workspace, updated.after, FORMED, lived={FORMED: updated.after})

    assert refused.value.failure.code == "feature.past_row_unavailable"
    assert read_then.table.message(0, {}) == today.table.message(0, {})


@contextmanager
def _restored(workspace: Path, *, lost: str = "false") -> Iterator[None]:
    """The workspace as a backup gives it back: its factor table gone, the record of its builds
    kept but for those `lost` names."""
    view = "feature_daily_runtime"
    database = MarketDataRepository(workspace).database
    with database.transaction() as connection:
        (made,) = connection.execute(
            "SELECT sql FROM duckdb_views() WHERE view_name = ?", [view]
        ).fetchone()
        connection.execute(f"DROP VIEW {view}")
        connection.execute("ALTER TABLE feature_daily_current RENAME TO set_aside")
        connection.execute(
            f"UPDATE feature_materialization_receipt SET work_status = 'LOST' WHERE {lost}"
        )
    try:
        yield
    finally:
        with database.transaction() as connection:
            connection.execute("ALTER TABLE set_aside RENAME TO feature_daily_current")
            connection.execute(made)
            connection.execute(
                "UPDATE feature_materialization_receipt SET work_status = 'COMPLETED'"
                " WHERE work_status = 'LOST'"
            )


@pytest.mark.proves("feature_engine.a_past_day_reads_as_it_was_known")
def test_a_workspace_restored_without_its_factors_reads_the_days_it_read(updated: Lived) -> None:
    """Each day is worked out from the prices held then and what its build says it read, from
    before the correction as from after it."""
    days, moments_of = (FORMED, NEXT), {FORMED: updated.after}
    held = read(updated.workspace, updated.after, *days, lived=moments_of)

    with _restored(updated.workspace):
        (then,) = read(updated.workspace, updated.after, FORMED, lived={FORMED: updated.before})
        now = read(updated.workspace, updated.after, *days, lived=moments_of)

    assert then.table.message(0, {}) == updated.seen.table.message(0, {})
    assert [one.table.message(0, {}) for one in now] == [one.table.message(0, {}) for one in held]


@pytest.mark.proves("feature_engine.a_past_day_reads_as_it_was_known")
def test_who_had_factors_on_a_day_is_told_as_the_day_is_read(updated: Lived) -> None:
    """At the moment before the update no name had its session's factors, and all had those of the
    day before, though one was written again since; after it each has them that the day gives
    them to. A catalog no build was made by has none, whatever rows another has."""

    def held(lived: dict[date, int]) -> NDArray[np.bool_]:
        return strategy_days.factors_held(
            *(updated.workspace, FeatureCatalog.load(), listings, (FORMED, NEXT)),
            now_us=updated.after,
            lived=lived,
        )

    listings = updated.seen.listings
    then = dict.fromkeys((FORMED, NEXT), updated.before)
    now = dict.fromkeys(then, updated.after)
    (last,) = read(updated.workspace, updated.after, NEXT, lived=now)
    given = dict(zip(last.listings, np.isfinite(last.table.factors).any(axis=1), strict=True))
    today = [[True, given[one]] for one in listings]

    assert 0 < sum(given.values()) < len(listings)
    assert held(now).tolist() == today
    assert held(then).tolist() == [[True, False]] * len(listings)
    with _restored(updated.workspace):
        assert held(now).tolist() == today
    with MarketDataRepository(updated.workspace).database.read_transaction() as connection:
        another = rows_held(
            connection,
            listings=listings,
            parts=("blake3:" + "0" * 64,),
            known=dict.fromkeys(then, updated.after),
            now_us=updated.after,
            made=builds(connection, updated.after, published=()),
        )
    assert not another.any()


@pytest.mark.proves("feature_engine.a_past_day_that_moved_is_refused_by_name")
@pytest.mark.parametrize(
    ("lost", "code"),
    [
        pytest.param("true", "strategy_days.workspace_not_prepared", id="no-build-is-kept"),
        pytest.param(
            "observed_at = (SELECT min(observed_at) FROM feature_materialization_receipt)",
            "feature.past_row_unavailable",
            id="the-days-own-build-is-not",
        ),
    ],
)
def test_a_restored_day_whose_build_was_not_kept_is_refused(updated: Lived, lost, code) -> None:
    with _restored(updated.workspace, lost=lost), pytest.raises(DataError) as refused:
        read(updated.workspace, updated.after, FORMED, lived={FORMED: updated.before})

    assert refused.value.failure.code == code


@pytest.mark.proves("feature_engine.a_session_counts_once_it_has_closed")
def test_an_early_close_ends_its_session_at_its_own_hour() -> None:
    """The day after Thanksgiving closes at 13:00 in New York, 18:00 UTC; a weekend has none."""
    day = date(2025, 11, 28)
    moments = [datetime(2025, 11, 28, *at, tzinfo=UTC) for at in ((17, 59), (18, 0), (18, 1))]

    closed = [closed_sessions(day, day, known_us=us(at)) for at in moments]

    assert closed == [(), (day,), (day,)]
    assert closed_sessions(date(2025, 11, 29), date(2025, 11, 30), known_us=us(moments[-1])) == ()


@pytest.mark.proves("feature_engine.a_past_day_reads_as_it_was_known")
def test_a_sector_is_the_one_known_then_and_in_force_that_day() -> None:
    """A change known by the moment starts on its own session; one learned later is undone, a
    name first classified later has no sector, and a change that kept no earlier sector is
    refused."""
    known, later, us_known = datetime(2026, 5, 1), datetime(2026, 7, 1), 1_780_000_000_000_000
    with duckdb.connect() as store:
        store.execute(
            "CREATE TABLE sector_classification_current AS SELECT * FROM (VALUES"
            " ('a', 'Energy'), ('b', 'Health'), ('c', 'Health'), ('d', 'Health'))"
            " t(listing_id, sector_name)"
        )
        store.execute(
            "CREATE TABLE sector_classification_revision (listing_id VARCHAR,"
            " retrieved_at TIMESTAMP, revision_kind VARCHAR, prior_sector_name VARCHAR,"
            " sector_name VARCHAR, effective_session DATE)"
        )
        store.executemany(
            "INSERT INTO sector_classification_revision VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("a", known, "CORRECTED", "Health", "Energy", date(2026, 5, 4)),
                ("b", later, "CORRECTED", "Energy", "Health", date(2026, 7, 2)),
                ("c", later, "INSERTED", None, "Health", None),
            ],
        )
        sectors = sectors_at(store, ("a", "b", "c", "d"), [us_known])[us_known].history("abcd")
        store.execute(
            "INSERT INTO sector_classification_revision VALUES ('d', ?, 'CORRECTED', NULL,"
            " 'Health', NULL)",
            [later],
        )
        with pytest.raises(DataError) as refused:
            sectors_at(store, ("d",), [us_known])[us_known].history("d")

    ((_, before), (_, since)) = sectors.slices((date(2026, 5, 1), date(2026, 5, 4)))
    assert dict(before) == {"a": "Health", "b": "Energy", "d": "Health"}
    assert dict(since) == {"a": "Energy", "b": "Energy", "d": "Health"}
    assert refused.value.failure.code == "strategy_days.sector_not_kept"


def aug(day: int, hour: int, minute: int = 0) -> int:
    return us(datetime(2026, 8, day, hour, minute, tzinfo=UTC))


@pytest.mark.proves("feature_engine.a_day_lived_through_without_a_book_is_read_as_first_held")
@pytest.mark.parametrize(
    ("day", "known", "lived"),
    [
        pytest.param(2, aug(12, 0), False, id="built-with-the-first-values"),
        pytest.param(3, aug(4, 13, 30), True, id="the-first-day-held"),
        pytest.param(4, aug(4, 21), True, id="its-own-book"),
        pytest.param(5, aug(6, 13, 30), True, id="held-by-the-next-open"),
        pytest.param(6, aug(12, 0), False, id="built-after-the-next-open"),
        pytest.param(7, aug(12, 0), False, id="built-after-a-weekend"),
        pytest.param(10, aug(11, 13, 30), True, id="held-again-by-the-next-open"),
        pytest.param(11, aug(12, 0), True, id="the-next-open-is-to-come"),
    ],
)
def test_a_day_lived_through_is_known_at_its_own_moment(day, known, lived) -> None:
    """The workspace first held values on the evening of the 3rd, was updated on the 5th, and next
    on the 10th; it is midnight after the 11th."""
    published = np.array([aug(3, 23), aug(5, 22), aug(10, 22), aug(11, 23)])
    through = np.array(["2026-08-03", "2026-08-05", "2026-08-10", "2026-08-11"], "datetime64[D]")
    made = Builds(published - 1, published, through - 40, through)
    asked = date(2026, 8, day)

    read = moments(made, [asked], now_us=aug(12, 0), lived={date(2026, 8, 4): aug(4, 21)})

    assert read == {asked: (known, lived)}


@pytest.mark.proves("feature_engine.a_build_counts_once_a_record_shows_it_done")
def test_a_build_is_published_by_the_first_record_that_shows_it_done() -> None:
    """An update that ends at or after a build's start shows it done, and so does a panel begun
    later, never one begun with it; a build that nothing shows done is published now. Asked of one
    company and one catalog's factors, neither another company's builds nor other factors' count."""
    with duckdb.connect() as store:
        store.execute(
            "CREATE TABLE feature_materialization_receipt AS SELECT make_timestamp(us) AS"
            " observed_at, DATE '2026-07-01' AS range_start, DATE '2026-07-31' AS range_end,"
            " 'COMPLETED' AS work_status, listing_id, catalog_hash FROM (VALUES (10, 'its own',"
            " 'read'), (10, 'its own', 'read'), (30, 'another', 'read'), (50, 'its own', 'other'))"
            " t(us, listing_id, catalog_hash)"
        )
        store.execute(
            "CREATE TABLE panel_materialization_receipt AS"
            " SELECT make_timestamp(us) AS observed_at FROM (VALUES (10), (20), (30)) t(us)"
        )
        alone = builds(store, 99, published=())
        both = builds(store, 99, published=(30, 40))
        own = builds(store, 99, published=(30, 40), of=("read", {"its own"}))

    assert dict(zip(*alone[:2], strict=True)) == {10: 20, 30: 99, 50: 99}
    assert dict(zip(*both[:2], strict=True)) == {10: 20, 30: 30, 50: 99}
    assert dict(zip(*own[:2], strict=True)) == {10: 20}
