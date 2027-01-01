"""Authority-scoped readers for causal execution outcomes."""

from __future__ import annotations

import json
from bisect import bisect_left
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from math import prod
from pathlib import Path
from typing import Protocol, Self, cast

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
from alphalattice.capabilities.data.market_days import session_clocks
from alphalattice.capabilities.domain_contracts.bounded_memo import stage_digest
from alphalattice.capabilities.domain_contracts.identity import canonical_hash, canonical_json
from alphalattice.capabilities.domain_contracts.spans import span, spanned
from alphalattice.control.workspace_runtime.content_store import ContentAddressedStore
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.upgrade import Family, UpgradeRunner
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
)
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
from alphalattice.foundation.market_data_ops.storage import world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.listing_terms import listing_terms_history
from alphalattice.kernel.files import path_spelling, resolved_path
from alphalattice.kernel.identity import blake3_filename, blake3_from_filename
from alphalattice.markets import Market

from .artifacts import (
    CLAIM_CATEGORY,
    DEVELOPMENT_ONLY_MANIFEST_CATEGORY,
    DEVELOPMENT_ONLY_MARKER_CATEGORY,
    METHOD_BINDING_CATEGORY,
    METHOD_SEAL_MARKER_CATEGORY,
    RELEASE_CATEGORY,
    _ExecutionOutcomeArtifactStore,
    chunk_identity,
    rows_intact,
)
from .compile import (
    ExecutionOpens,
    ListingExecutionSchedule,
    _action_dividends,
    _schema,
    derive_execution_cross_section,
    derive_observed_execution_rows,
)
from .contracts import (
    CapturedMarketBar,
    CausalExecutionOutcomeChunk,
    CausalExecutionOutcomeManifest,
    CausalExecutionOutcomeMarker,
    CausalExecutionSchedulePoint,
    DevelopmentOnlyExecutionOutcomeManifest,
    DevelopmentOnlyExecutionOutcomeMarker,
    LocalQAMarketSnapshot,
    LocalQAOutcomePreparationHead,
    LocalQAOutcomePreparationSourcePrefix,
    PolicyHoldoutExecutionOutcomeAuthority,
    PolicyHoldoutExecutionOutcomeRelease,
)
from .methods import (
    ExecutionDividendWindows,
    ExecutionOutcomeMethodBinding,
    ExecutionOutcomeMethodError,
    ExecutionOutcomeMethodSeal,
    ExecutionOutcomeMethodSealMarker,
    ExecutionOutcomeSessionAxis,
    build_installed_execution_outcome_method_catalog,
    build_installed_execution_outcome_publication_policy_catalog,
    build_one_session_recipe,
    resolve_final_schedule_point,
    resolve_schedule_points,
    verify_execution_outcome_method_seal_marker,
)


def planned_local_qa_schedule(
    start: date, through: date, *, of: Market | None = None
) -> tuple[CausalExecutionSchedulePoint, ...]:
    """Resolve intended sessions from the installed calendar, not from future bars.

    The calendar API filters completed sessions by its horizon. Here that horizon
    is explicitly a schedule lookup, never evidence of data availability.
    """
    end = through + timedelta(days=14)
    if of is not None:
        market_clocks = {
            clock.day: {
                "session_open_timestamp": clock.opens,
                "session_close_timestamp": clock.closes,
            }
            for clock in session_clocks(of, start, end)
        }
        return resolve_schedule_points(
            recipe=build_one_session_recipe(),
            ordered_sessions=tuple(market_clocks),
            session_clocks=market_clocks,
        )

    table = materialize_calendar_schedule(
        ("XNYS", "XNAS"),
        start=start,
        end=end,
        as_of_timestamp=datetime.combine(end, time(23, 59), UTC),
    )
    clocks: dict[date, dict[str, object]] = {}
    venues: dict[date, set[str]] = {}
    for row in table.to_pylist():
        day = row["session_date"]
        if day in clocks and any(
            clocks[day][k] != row[k] for k in ("session_open_timestamp", "session_close_timestamp")
        ):
            raise ValueError("causal_outcomes.qa_calendar_disagrees")
        clocks[day] = row
        venues.setdefault(day, set()).add(row["calendar_id"])
    axis = tuple(d for d in sorted(clocks) if venues[d] == {"XNYS", "XNAS"})
    return resolve_schedule_points(
        recipe=build_one_session_recipe(), ordered_sessions=axis, session_clocks=clocks
    )


def _qa_source_manifest(
    store: MarketDataRepository, listing_ids: tuple[str, ...], retained_listing_ids: tuple[str, ...]
) -> UniverseManifest:
    """Validate the declared candidate/retained coverage at the Data boundary."""
    manifest = store.current_quality_filtered_research_manifest(
        market_profile_id="us-current-index-research"
    )
    candidates = () if manifest is None else tuple(sorted(v.listing_id for v in manifest.listings))
    if (
        manifest is None
        or tuple(sorted(set(candidates) | set(retained_listing_ids))) != listing_ids
        or not set(retained_listing_ids) <= set(listing_ids)
    ):
        raise ValueError("causal_outcomes.qa_listing_epoch_mismatch")
    if retained_listing_ids:
        store.listing_scope(manifest, listing_ids=listing_ids)
    return manifest


def _captured_market_bars(table: pa.Table) -> map[CapturedMarketBar]:
    """Materialize the listing's current columns only at the sealed QA record boundary."""
    columns = (column.to_numpy().tolist() for column in table.itercolumns())
    return map(CapturedMarketBar, *columns)


def read_local_qa_market_snapshot(
    *,
    store: MarketDataRepository,
    start: date,
    through: date,
    listing_ids: tuple[str, ...],
    observed_at: datetime,
    retained_listing_ids: tuple[str, ...] = (),
    of: Market | None = None,
) -> LocalQAMarketSnapshot:
    """Read only admitted daily bars, including an entry whose exit is still absent."""
    manifest = (
        _qa_source_manifest(store, listing_ids, retained_listing_ids)
        if of is None
        else store.current_quality_filtered_research_manifest(market_profile_id=of.id)
    )
    if manifest is None:
        raise ValueError("causal_outcomes.qa_source_support_absent")
    schedule = planned_local_qa_schedule(start, through, of=of)
    point = next((v for v in schedule if v.formation_session == through), None)
    if (
        point is None
        or observed_at.tzinfo is None
        or observed_at.utcoffset() is None
        or point.formation_close_at > observed_at
    ):
        raise ValueError("causal_outcomes.qa_session_not_completed")
    covered = store.manifest_raw_range(manifest)
    if covered is None or through > covered[1] or start < covered[0]:
        raise ValueError("causal_outcomes.qa_source_support_absent")
    bars: list[CapturedMarketBar] = []
    actions: list[CorporateActionEvent] = []
    bars_by_listing = store.raw_bar_tables(dict.fromkeys(listing_ids, start), through=through)
    actions_by_listing = store.actions_by_listing(listing_ids)
    for listing in listing_ids:
        bars.extend(_captured_market_bars(bars_by_listing[listing]))
        actions.extend(v for v in actions_by_listing[listing] if v.effective_date <= through)
    terms = {}
    if of is not None and of.listing_terms is not None:
        scoped = store.listing_scope(manifest, listing_ids=listing_ids)
        by_name = {listing.provider_symbol: listing.listing_id for listing in scoped}
        history = listing_terms_history(
            by_name, world_reads.cutoff(observed_at), workspace=world_reads.workspace(store.path)
        )
        terms = {by_name[name]: rows for name, rows in history.items()}
    return LocalQAMarketSnapshot.create(
        source_hash=manifest.revision_sha256,
        through=through,
        ordered_listing_ids=listing_ids,
        schedule=schedule,
        bars=tuple(sorted(bars, key=lambda v: (v.session_date, v.listing_id))),
        actions=tuple(actions),
        venue=None if of is None else of.id,
        listing_terms=terms,
        settlement_us=(
            world_reads.cutoff(observed_at)
            if of is not None and "half_day_settlement" in of.rules
            else None
        ),
        later_split_basis=({} if of is None else _later_split_basis(actions_by_listing, through)),
    )


def _later_split_basis(
    by_listing: Mapping[str, Sequence[CorporateActionEvent]], through: date
) -> dict[str, float]:
    """Recover the price scale without admitting a later action as a holding's outcome."""
    result = {}
    for listing, events in by_listing.items():
        factor = prod(
            event.new_shares_per_old_share
            for event in events
            if event.effective_date > through
            and event.new_shares_per_old_share is not None
            and event.action_kind == "SPLIT"
        )
        if factor != 1:
            result[listing] = float(factor)
    return result


def local_qa_point_rows(
    snapshot: LocalQAMarketSnapshot, point: CausalExecutionSchedulePoint
) -> pa.Table:
    """Evaluate the installed entry/return rule from sealed, bounded observations."""
    bars = {(v.session_date, v.listing_id): v for v in snapshot.bars}
    axis = tuple(
        sorted(
            {
                d
                for v in snapshot.schedule
                for d in (v.formation_session, v.entry_session, v.holding_end_session)
            }
        )
    )
    windows = ExecutionDividendWindows(
        recipe=build_one_session_recipe(), ordered_sessions=axis, points=(point,)
    )
    amounts: list[float] = []
    refusal: ValueError | None = None
    for listing in snapshot.ordered_listing_ids:
        try:
            dividends = _action_dividends(
                tuple(v for v in snapshot.actions if v.listing_id == listing),
                through=snapshot.through,
            )
            amount = windows.read(dividends)
            amount.require_complete()
            amounts.append(float(amount.values[0]))
        except ValueError as error:
            # Evaluate the admitted listings first so their return refusal wins in row order.
            refusal = error
            break
    admitted = snapshot.ordered_listing_ids[: len(amounts)]
    rows = list(
        derive_observed_execution_rows(
            ((listing, listing, point) for listing in admitted),
            tuple(bars.get((point.entry_session, listing)) for listing in admitted),
            tuple(bars.get((point.holding_end_session, listing)) for listing in admitted),
            np.asarray(amounts, dtype=np.float64),
        )
    )
    if refusal is not None:
        raise refusal
    return pa.Table.from_pylist(rows, schema=_schema())


def local_qa_prefix(
    snapshot: LocalQAMarketSnapshot, *, through: date, start: date | None = None
) -> LocalQAMarketSnapshot:
    """Bound a captured input without pretending it was acquired at that cutoff."""
    if through > snapshot.through or through not in {
        v.formation_session for v in snapshot.schedule
    }:
        raise ValueError("causal_outcomes.qa_calendar_support_absent")
    basis = dict(snapshot.later_split_basis)
    if snapshot.venue is not None:
        by_listing: dict[str, list[CorporateActionEvent]] = {}
        for action in snapshot.actions:
            by_listing.setdefault(action.listing_id, []).append(action)
        for name, factor in _later_split_basis(by_listing, through).items():
            basis[name] = basis.get(name, 1) * factor
    return LocalQAMarketSnapshot.create(
        source_hash=snapshot.source_hash,
        through=through,
        ordered_listing_ids=snapshot.ordered_listing_ids,
        schedule=(
            snapshot.schedule
            if start is None
            else tuple(
                CausalExecutionSchedulePoint.model_validate({**v.model_dump(), "sequence": i + 1})
                for i, v in enumerate(p for p in snapshot.schedule if p.formation_session >= start)
            )
        ),
        bars=tuple(
            v
            for v in snapshot.bars
            if v.session_date <= through and (start is None or v.session_date >= start)
        ),
        actions=tuple(v for v in snapshot.actions if v.effective_date <= through),
        venue=snapshot.venue,
        listing_terms=snapshot.listing_terms,
        settlement_us=snapshot.settlement_us,
        later_split_basis=basis,
    )


@dataclass(frozen=True, slots=True, init=False)
class PreparedLocalQASnapshotRows:
    """One independently verified captured input shared by a calibration stage.

    Its source is reconstructed from the stored JSON convention, including
    nonfinite quotes, before any field is retained. Only immutable independent
    values survive; each bounded read returns its own table and mapping.
    """

    _through: date = field(repr=False)
    _listing_ids: tuple[str, ...] = field(repr=False)
    _schedule: tuple[CausalExecutionSchedulePoint, ...] = field(repr=False)
    _bars: tuple[CapturedMarketBar, ...] = field(repr=False)
    _actions: tuple[CorporateActionEvent, ...] = field(repr=False)
    _artifact_store: _ExecutionOutcomeArtifactStore | None = field(repr=False, compare=False)
    _completed: (
        tuple[tuple[date, ...], date, tuple[CausalExecutionSchedulePoint, ...], pa.Table] | None
    ) = field(repr=False, compare=False)

    def __init__(
        self,
        snapshot: LocalQAMarketSnapshot,
        *,
        artifact_root: Path | None = None,
        capacity: Callable[[int], None] | None = None,
    ) -> None:
        """Verify the full captured content and retain independent immutable values.

        Args:
            snapshot: Sealed captured market observations, never a hash-only proof.
            artifact_root: Optional existing artifact root for immutable QA preparation.
            capacity: Existing storage owner's admission callback, required for durable writes.

        Raises:
            ValueError: The source content, fields or canonical axes are invalid.
        """
        value = LocalQAMarketSnapshot.model_validate_json(
            json.dumps(snapshot.model_dump(mode="json"), separators=(",", ":"))
        )
        self._retain(value, artifact_root=artifact_root, capacity=capacity)

    @classmethod
    def from_artifact(
        cls,
        *,
        source_root: Path,
        source_category: str,
        content_hash: str,
        artifact_root: Path | None = None,
        capacity: Callable[[int], None] | None = None,
    ) -> Self:
        """Prepare from the source owner's fully validated, currently held artifact.

        Args:
            source_root: Existing captured-input content store, distinct from output artifacts.
            source_category: Captured market record's category within that store.
            content_hash: Exact captured market identity, checked against the complete JSON.
            artifact_root: Optional existing artifact root for immutable QA preparation.
            capacity: Existing storage owner's admission callback for durable writes.

        Returns:
            Preparation retaining the source owner's independently validated immutable values.

        Raises:
            ContentAddressedStoreError: The current source is missing, invalid or tampered.
            ValueError: Durable output was requested without its capacity owner.
        """
        value = ContentAddressedStore(source_root, uri_prefix="causal-outcomes").load_model(
            category=source_category,
            content_hash=content_hash,
            model=LocalQAMarketSnapshot,
            identity_field="content_hash",
        )
        prepared = object.__new__(cls)
        prepared._retain(value, artifact_root=artifact_root, capacity=capacity)
        return prepared

    @classmethod
    def from_source(
        cls,
        read: Callable[[str], LocalQAMarketSnapshot],
        content_hash: str,
        *,
        artifact_root: Path | None = None,
        capacity: Callable[[int], None] | None = None,
    ) -> Self:
        """Prepare from the source owner's own verifying reader, without a second JSON pass.

        The reader rebuilds the record from its stored JSON and checks its identity, as
        `from_artifact`'s store does, so its immutable values are retained as they are read.

        Args:
            read: The source owner's identity-checking reader of captured market records.
            content_hash: Exact captured market identity.
            artifact_root: Optional existing artifact root for immutable QA preparation.
            capacity: Existing storage owner's admission callback for durable writes.

        Returns:
            Preparation retaining the source owner's independently validated immutable values.

        Raises:
            ValueError: The reader returned another record, or durable output lacks capacity.
        """
        value = read(content_hash)
        if not isinstance(value, LocalQAMarketSnapshot) or value.content_hash != content_hash:
            raise ValueError("causal_outcomes.qa_market_snapshot_invalid")
        prepared = object.__new__(cls)
        prepared._retain(value, artifact_root=artifact_root, capacity=capacity)
        return prepared

    def _retain(
        self,
        value: LocalQAMarketSnapshot,
        *,
        artifact_root: Path | None,
        capacity: Callable[[int], None] | None,
    ) -> None:
        if artifact_root is not None and capacity is None:
            raise ValueError("causal_outcomes.qa_preparation_capacity_required")
        object.__setattr__(self, "_through", value.through)
        object.__setattr__(self, "_listing_ids", value.ordered_listing_ids)
        object.__setattr__(self, "_schedule", value.schedule)
        object.__setattr__(self, "_bars", value.bars)
        object.__setattr__(self, "_actions", value.actions)
        object.__setattr__(
            self,
            "_artifact_store",
            None
            if artifact_root is None
            else _ExecutionOutcomeArtifactStore(artifact_root, preparation_capacity=capacity),
        )
        object.__setattr__(self, "_completed", None)

    def rows(
        self, *, sessions: tuple[date, ...], through: date
    ) -> tuple[pa.Table, dict[tuple[date, str], CapturedMarketBar], tuple[date, ...]]:
        """Read the same bounded causal rows without resealing the captured input.

        Args:
            sessions: Ordered formation sessions requested by the consumer.
            through: Last admitted observation session for this read.

        Returns:
            Fresh causal table, bar mapping and bounded formation axis.

        Raises:
            ValueError: The requested axis, cutoff or admitted actions are invalid.
        """
        return _local_qa_snapshot_rows(
            sessions=sessions,
            through=through,
            maximum_through=self._through,
            listing_ids=self._listing_ids,
            schedule=self._schedule,
            observations=self._bars,
            actions=self._actions,
            prepared=self,
        )


def _local_qa_points_hash(points: tuple[CausalExecutionSchedulePoint, ...]) -> str:
    return cast(str, canonical_hash(tuple(value.model_dump(mode="json") for value in points)))


def local_qa_source_prefix_hashes(
    *,
    cutoffs: tuple[date, ...],
    listing_ids: tuple[str, ...],
    schedule: tuple[CausalExecutionSchedulePoint, ...],
    observations: tuple[CapturedMarketBar, ...],
    actions: tuple[CorporateActionEvent, ...],
    recipe_hash: str,
) -> tuple[str, ...]:
    """Commit actual independently verified bounded values, excluding source revisions, at each
    ascending cutoff.

    Each is the canonical hash of its `LocalQAOutcomePreparationSourcePrefix`. The widest prefix
    is validated and its bars encoded once: bars are ordered by session, so a narrower prefix's
    bars are the widest's leading run, its other fields the widest's bounded by its cutoff, and
    its canonical text is joined from the same pieces (`canonical_json`).
    """
    widest = cutoffs[-1]
    prefix = LocalQAOutcomePreparationSourcePrefix(
        through=widest,
        listing_ids=listing_ids,
        recipe_hash=recipe_hash,
        schedule=tuple(value for value in schedule if value.formation_session <= widest),
        bars=tuple(value for value in observations if value.session_date <= widest),
        actions=tuple(value for value in actions if value.effective_date <= widest),
    )
    payload = prefix.model_dump(mode="json")
    bars = payload.pop("bars")
    pieces: list[str] = []
    hashes = []
    start = 0
    for cutoff in cutoffs:
        bound = cutoff.isoformat()
        stop = start
        while stop < len(bars) and bars[stop]["session_date"] <= bound:
            stop += 1
        if stop > start:
            pieces.append(canonical_json(bars[start:stop])[1:-1])
        start = stop
        fields = {
            **payload,
            "through": bound,
            "schedule": [v for v in payload["schedule"] if v["formation_session"] <= bound],
            "actions": [v for v in payload["actions"] if v["effective_date"] <= bound],
        }
        texts = {name: canonical_json(value) for name, value in fields.items()}
        texts["bars"] = "[" + ",".join(pieces) + "]"
        text = "{" + ",".join(canonical_json(k) + ":" + texts[k] for k in sorted(texts)) + "}"
        hashes.append(canonical_hash(text, already_encoded=True))
    return tuple(hashes)


def _axis_digest(axis: tuple[object, ...]) -> str:
    """An ordered axis's canonical identity, once per stage: its check and its publication."""
    return stage_digest(("local-qa-axis", axis), axis, canonical_hash)


def _local_qa_snapshot_rows(
    *,
    sessions: tuple[date, ...],
    through: date,
    maximum_through: date,
    listing_ids: tuple[str, ...],
    schedule: tuple[CausalExecutionSchedulePoint, ...],
    observations: tuple[CapturedMarketBar, ...],
    actions: tuple[CorporateActionEvent, ...],
    prepared: PreparedLocalQASnapshotRows | None = None,
) -> tuple[pa.Table, dict[tuple[date, str], CapturedMarketBar], tuple[date, ...]]:
    if through > maximum_through or through not in {v.formation_session for v in schedule}:
        raise ValueError("causal_outcomes.qa_calendar_support_absent")
    axis = tuple(v.formation_session for v in schedule if v.formation_session <= through)
    if not sessions or sessions != tuple(sorted(set(sessions))) or not set(sessions) <= set(axis):
        raise ValueError("causal_outcomes.qa_session_axis_invalid")
    points = tuple(
        v for v in schedule if v.formation_session in sessions and v.holding_end_session <= through
    )
    bars = {(v.session_date, v.listing_id): v for v in observations if v.session_date <= through}
    dividend_axis = ExecutionOutcomeSessionAxis(axis)
    method = build_one_session_recipe()
    dividends_by_listing = {
        listing: _action_dividends(
            tuple(v for v in actions if v.listing_id == listing), through=through
        )
        for listing in listing_ids
    }
    completed = None
    completed_count = 0
    durable_previous: LocalQAOutcomePreparationHead | None = None
    prefix_hashes: dict[date, str] = {}

    def prefix_proof(cutoff: date) -> str:
        # The kept head's cutoff is hashed with this read's, their bars encoded once.
        if cutoff not in prefix_hashes:
            cutoffs = tuple(sorted({cutoff, through}))
            hashes = local_qa_source_prefix_hashes(
                cutoffs=cutoffs,
                listing_ids=listing_ids,
                schedule=schedule,
                observations=observations,
                actions=actions,
                recipe_hash=method.recipe_hash,
            )
            prefix_hashes.update(zip(cutoffs, hashes, strict=True))
        return prefix_hashes[cutoff]

    previous = None if prepared is None else prepared._completed
    if (
        previous is not None
        and through >= previous[1]
        and sessions[: len(previous[0])] == previous[0]
        and points[: len(previous[2])] == previous[2]
    ):
        completed = previous[3]
        completed_count = len(previous[2])
    artifact_store = None if prepared is None else prepared._artifact_store
    if artifact_store is not None:
        retained = artifact_store.load_local_qa_preparation()
        if retained is None:
            # No marker is a cold durable preparation, even if a prior writer
            # left uncommitted files or this instance has a memory prefix.
            completed = None
            completed_count = 0
        else:
            head, retained_table = retained
            if (
                through >= head.through
                and head.recipe_hash == method.recipe_hash
                and head.listing_axis_hash == _axis_digest(listing_ids)
                and head.listing_count == len(listing_ids)
                and len(sessions) >= head.requested_session_count
                and _axis_digest(sessions[: head.requested_session_count])
                == head.requested_axis_hash
                and len(points) >= head.matured_point_count
                and _local_qa_points_hash(points[: head.matured_point_count])
                == head.matured_points_hash
                and prefix_proof(head.through) == head.source_prefix_hash
            ):
                durable_previous = head
                completed = retained_table
                completed_count = head.matured_point_count
    pending = points[completed_count:]
    rows: list[dict[str, object]] = []
    if pending:
        windows = ExecutionDividendWindows(
            recipe=method, ordered_sessions=dividend_axis, points=pending
        )
        for listing in listing_ids:
            amounts = windows.read(dividends_by_listing[listing])
            admitted = pending[: amounts.values.size]
            rows.extend(
                derive_observed_execution_rows(
                    ((listing, listing, point) for point in admitted),
                    tuple(bars.get((point.entry_session, listing)) for point in admitted),
                    tuple(bars.get((point.holding_end_session, listing)) for point in admitted),
                    amounts.values,
                )
            )
            amounts.require_complete()
    table = pa.Table.from_pylist(rows, schema=_schema())
    increment = table if table.num_rows else None
    if completed is not None:
        appended_count = len(points) - completed_count
        if appended_count:
            # Both source tables are listing-major. Interleave their listing slices
            # before combining, preserving the full builder's row and IPC order.
            table = pa.concat_tables(
                [
                    part
                    for i in range(len(listing_ids))
                    for part in (
                        completed.slice(i * completed_count, completed_count),
                        table.slice(i * appended_count, appended_count),
                    )
                ]
            ).combine_chunks()
        else:
            table = completed
    if artifact_store is not None:
        table = history.canonical_local_qa_table(table, _schema())
        artifact_store.publish_local_qa_preparation(
            table=table,
            increment=increment,
            previous=durable_previous,
            values={
                "recipe_hash": method.recipe_hash,
                "listing_axis_hash": _axis_digest(listing_ids),
                "listing_count": len(listing_ids),
                "requested_session_count": len(sessions),
                "requested_axis_hash": _axis_digest(sessions),
                "matured_point_count": len(points),
                "matured_points_hash": _local_qa_points_hash(points),
                "source_prefix_hash": prefix_proof(through),
                "through": through,
            },
        )
    if prepared is not None:
        if table is not completed:
            # Retained buffers are bytes-backed: callers cannot mutate the prepared
            # prefix through an Arrow buffer or a writable NumPy view.
            table = pa.Table.from_arrays(
                [
                    pa.Array.from_buffers(
                        column.type,
                        len(column),
                        [
                            None if buffer is None else pa.py_buffer(buffer.to_pybytes())
                            for buffer in column.chunk(0).buffers()
                        ],
                        null_count=column.null_count,
                    )
                    for column in table.columns
                ],
                schema=table.schema,
            )
        object.__setattr__(prepared, "_completed", (sessions, through, points, table))
        table = table.select(table.column_names)
    return table, bars, axis


def local_qa_snapshot_rows(
    snapshot: LocalQAMarketSnapshot | PreparedLocalQASnapshotRows,
    *,
    sessions: tuple[date, ...],
    through: date,
) -> tuple[pa.Table, dict[tuple[date, str], CapturedMarketBar], tuple[date, ...]]:
    """Derive completed labels from raw or independently prepared recovery inputs."""
    if isinstance(snapshot, PreparedLocalQASnapshotRows):
        return snapshot.rows(sessions=sessions, through=through)
    prefix = local_qa_prefix(snapshot, through=through)
    return _local_qa_snapshot_rows(
        sessions=sessions,
        through=through,
        maximum_through=prefix.through,
        listing_ids=prefix.ordered_listing_ids,
        schedule=prefix.schedule,
        observations=prefix.bars,
        actions=prefix.actions,
    )


@spanned("read", "execution_rows")
def read_local_qa_execution_rows(
    *,
    store: MarketDataRepository,
    sessions: tuple[date, ...],
    listing_ids: tuple[str, ...],
    through: date,
    observed_at: datetime,
    retained_listing_ids: tuple[str, ...] = (),
) -> tuple[pa.Table, dict[tuple[date, str], CapturedMarketBar], tuple[date, ...]]:
    """Derive completed QA observations from explicitly admitted local bars.

    This is not a development/holdout reader or publisher. The caller must hold
    workspace QA admission and seals the returned source-exact rows as QA input.
    No sealed artifact is opened, no tail is released, and no future bar is read.
    A missing holding end yields no observation rather than a zero return.
    """
    manifest = _qa_source_manifest(store, listing_ids, retained_listing_ids)
    if not sessions or sessions != tuple(sorted(set(sessions))) or sessions[-1] > through:
        raise ValueError("causal_outcomes.qa_session_axis_invalid")
    covered = store.manifest_raw_range(manifest)
    if covered is None or through > covered[1] or sessions[0] < covered[0]:
        raise ValueError("causal_outcomes.qa_source_support_absent")
    calendar = materialize_calendar_schedule(
        ("XNYS", "XNAS"), start=covered[0], end=through, as_of_timestamp=observed_at
    )
    clocks: dict[date, dict[str, object]] = {}
    venues: dict[date, set[str]] = {}
    for row in calendar.to_pylist():
        day = row["session_date"]
        if day in clocks and any(
            clocks[day][key] != row[key]
            for key in ("session_open_timestamp", "session_close_timestamp")
        ):
            raise ValueError("causal_outcomes.qa_calendar_disagrees")
        clocks[day] = row
        venues.setdefault(day, set()).add(row["calendar_id"])
    axis = tuple(day for day in sorted(clocks) if venues[day] == {"XNAS", "XNYS"})
    if through not in axis or not set(sessions) <= set(axis):
        raise ValueError("causal_outcomes.qa_calendar_support_absent")
    close_at = clocks[through]["session_close_timestamp"]
    if (
        observed_at.tzinfo is None
        or observed_at.utcoffset() is None
        or not isinstance(close_at, datetime)
        or close_at > observed_at
    ):
        raise ValueError("causal_outcomes.qa_session_not_completed")
    method = build_one_session_recipe()
    wanted = set(sessions)
    points = tuple(
        v
        for v in resolve_schedule_points(
            recipe=method, ordered_sessions=axis, session_clocks=clocks
        )
        if v.formation_session in wanted
    )
    start = axis[max(0, axis.index(sessions[0]) - 20)]
    bars: dict[tuple[date, str], CapturedMarketBar] = {}
    rows: list[pa.Table] = []
    windows = ExecutionDividendWindows(recipe=method, ordered_sessions=axis, points=points)
    schedule = ListingExecutionSchedule(points)
    bars_by_listing = store.raw_bar_tables(dict.fromkeys(listing_ids, start), through=through)
    actions_by_listing = store.actions_by_listing(listing_ids)
    for listing in listing_ids:
        table = bars_by_listing[listing]
        observations = ExecutionOpens(table)
        dividends = _action_dividends(actions_by_listing[listing], through=through)
        for bar in _captured_market_bars(table):
            bars[bar.session_date, listing] = bar
        rows.append(
            schedule.derive(
                listing_id=listing,
                symbol=listing,
                windows=windows,
                bars=observations,
                dividends=dividends,
            )
        )
    table = pa.concat_tables(rows).combine_chunks() if rows else _schema().empty_table()
    return table, bars, axis


def _rows_for_sessions(
    store: _ExecutionOutcomeArtifactStore,
    chunks: tuple[CausalExecutionOutcomeChunk, ...],
    sessions: tuple[date, ...],
) -> pa.Table:
    """Read exactly the requested formations out of the year chunks that hold them."""
    years = {value.year for value in sessions}
    selected = tuple(value for value in chunks if value.year in years)
    if not selected:
        return pa.table({})
    table = pa.concat_tables([store.read_chunk(value) for value in selected])
    mask = pc.is_in(table["formation_session"], value_set=pa.array(sessions, type=pa.date32()))
    return table.filter(mask)


def _matured_sessions(
    store: _ExecutionOutcomeArtifactStore,
    chunks: tuple[CausalExecutionOutcomeChunk, ...],
    *,
    holding_end_through: date,
) -> tuple[date, ...]:
    """Find formations whose outcomes finished by an observation date.

    Compared on the exit clock the rows carry rather than by counting sessions
    back from the end, so the answer does not depend on the caller knowing the
    method's span.
    """
    tables = [
        store.read_chunk(chunk, columns=["formation_session", "holding_end_session"])
        for chunk in chunks
    ]
    if not tables:
        return ()
    table = pa.concat_tables(tables)
    eligible = table.filter(
        pc.less_equal(
            table["holding_end_session"], pa.scalar(holding_end_through, type=pa.date32())
        )
    )
    return tuple(sorted(set(eligible["formation_session"].to_pylist())))


class CausalOutcomeDevelopmentRows(Protocol):
    """What a development consumer may ask of causal outcome evidence.

    Satisfied by both the frozen one-session reader and the development-only
    successor. A consumer typed on this asks five questions -- which formations
    have matured, the rows for admitted sessions, the manifest, its ref, and the
    method the snapshot is sealed to -- and never which contract era answered.
    """

    def read_development_sessions(self, manifest_ref: str, sessions: tuple[date, ...]) -> pa.Table:
        """Read admitted development rows for ordered sessions."""
        ...

    def available_development_sessions(
        self, manifest_ref: str, *, holding_end_through: date
    ) -> tuple[date, ...]:
        """Return formations mature by the requested holding-end date."""
        ...

    def load_manifest(
        self, snapshot_hash: str
    ) -> CausalExecutionOutcomeManifest | DevelopmentOnlyExecutionOutcomeManifest:
        """Load the content-addressed development manifest."""
        ...

    def manifest_uri(self, snapshot_hash: str) -> str:
        """Return the artifact URI for a snapshot manifest."""
        ...

    def resolve_method_seal(self, snapshot_hash: str) -> ExecutionOutcomeMethodSeal:
        """Verify the method authority attached to a snapshot."""
        ...


class CausalExecutionOutcomeDevelopmentReader:
    """The only ordinary reader; it has no sealed-holdout release capability."""

    def __init__(self, artifact_root: Path) -> None:
        """Locate immutable outcome artifacts under a workspace root."""
        self.artifacts = _ExecutionOutcomeArtifactStore(artifact_root)

    def read_development_sessions(
        self,
        manifest_ref: str,
        sessions: tuple[date, ...],
    ) -> pa.Table:
        """Read only development chunks and rows needed by one admitted fold."""
        if not sessions or sessions != tuple(sorted(set(sessions))):
            raise ValueError("development session request must be ordered and non-empty")
        manifest = CausalExecutionOutcomeManifest.model_validate(
            self.artifacts.load_json(category="manifests", uri=manifest_ref)
        )
        return _rows_for_sessions(self.artifacts, manifest.development_chunks, sessions)

    def read_development_schedule(self, manifest_ref: str) -> pa.Table:
        """Read the development schedule once without decoding outcome values.

        Schedule columns repeat for every listing in an execution-outcome
        chunk.  A temporal admission needs one authoritative point per
        formation, not the full listing-by-session return surface.  Grouping in
        Arrow keeps that contraction inside the execution owner and validates
        that every listing published the same point before returning it.
        """
        manifest = CausalExecutionOutcomeManifest.model_validate(
            self.artifacts.load_json(category="manifests", uri=manifest_ref)
        )
        return _development_schedule(self.artifacts, manifest)

    def available_development_sessions(
        self,
        manifest_ref: str,
        *,
        holding_end_through: date,
    ) -> tuple[date, ...]:
        """Read only the causal session axis needed to derive a refit window."""
        manifest = CausalExecutionOutcomeManifest.model_validate(
            self.artifacts.load_json(category="manifests", uri=manifest_ref)
        )
        return _matured_sessions(
            self.artifacts, manifest.development_chunks, holding_end_through=holding_end_through
        )

    def read_sealed_holdout(self, _manifest_ref: str) -> pa.Table:
        """Refuse generic sealed-holdout access from a development reader."""
        raise PermissionError("SEALED_HOLDOUT_RELEASE_AUTHORITY_UNAVAILABLE")

    def manifest_uri(self, snapshot_hash: str) -> str:
        """Return the owner's published URI for one manifest.

        Exposed because a Host handing a manifest ref to a Desk would otherwise
        assemble the string itself, and a second spelling of a URI is a second
        definition of where artifacts live.

        Named ``manifest_uri`` rather than ``manifest_ref`` because the holdout
        reader below subclasses this one and binds ``manifest_ref`` as an
        instance attribute: the shorter name would shadow that attribute with a
        method on every holdout instance.
        """
        return str(self.artifacts._uri("manifests", snapshot_hash))

    def load_manifest(self, snapshot_hash: str) -> CausalExecutionOutcomeManifest:
        """Read only the content-addressed machine authority, without decoding rows."""
        return cast(
            CausalExecutionOutcomeManifest,
            CausalExecutionOutcomeManifest.model_validate(
                self.artifacts.load_json(
                    category="manifests",
                    uri=self.manifest_uri(snapshot_hash),
                )
            ),
        )

    def resolve_method_seal(self, snapshot_hash: str) -> ExecutionOutcomeMethodSeal:
        """Report which method one published snapshot is sealed to, if any.

        Authority is resolved through the terminal seal marker, never by
        scanning for a binding that mentions the snapshot: a file on disk is not
        a claim, and picking one out of several would let directory order decide
        what a snapshot means. The whole graph the marker names is then handed
        to the one shared Host verifier, with every expected ref derived by the
        Host from content identity -- the store's own spelling of where a
        manifest, marker or binding lives -- so a marker storing a
        plausible-but-wrong ref or citing a catalog or policy the Host never
        installed fails the whole-model comparison rather than being followed.

        A reader resolves a seal; it never mints one. A snapshot published
        before the seam therefore stays ``LEGACY_READBACK_ONLY`` permanently,
        and reading it again does not upgrade it.
        """
        manifest = self.load_manifest(snapshot_hash)
        markers = self.artifacts.documents(
            METHOD_SEAL_MARKER_CATEGORY, ExecutionOutcomeMethodSealMarker, about=snapshot_hash
        )
        if not markers:
            return ExecutionOutcomeMethodSeal(disposition="LEGACY_READBACK_ONLY")
        if len(markers) != 1:
            raise ValueError("causal execution snapshot does not resolve one method seal")
        seal_marker = markers[0]
        outcome_marker = self.marker_for_snapshot(snapshot_hash)
        binding = ExecutionOutcomeMethodBinding.model_validate(
            self.artifacts.load_json(category=METHOD_BINDING_CATEGORY, uri=seal_marker.binding_ref)
        )
        catalog = build_installed_execution_outcome_method_catalog()
        verify_execution_outcome_method_seal_marker(
            seal_marker=seal_marker,
            outcome_marker=outcome_marker,
            outcome_marker_ref=self.artifacts._uri("markers", outcome_marker.marker_hash),
            manifest=manifest,
            manifest_ref=self.manifest_uri(snapshot_hash),
            binding=binding,
            binding_ref=self.artifacts._uri(METHOD_BINDING_CATEGORY, binding.binding_hash),
            catalog=catalog,
            expected_catalog_hash=catalog.binding.catalog_hash,
            policies=build_installed_execution_outcome_publication_policy_catalog(),
        )
        return ExecutionOutcomeMethodSeal(
            disposition="METHOD_BOUND",
            seal_marker=seal_marker,
            outcome_marker=outcome_marker,
            binding=binding,
        )

    def marker_for_snapshot(self, snapshot_hash: str) -> CausalExecutionOutcomeMarker:
        """Resolve the unique marker that authoritatively publishes a snapshot."""
        matches = self.artifacts.documents(
            "markers", CausalExecutionOutcomeMarker, about=snapshot_hash
        )
        if len(matches) != 1:
            raise ValueError("causal execution snapshot does not resolve one marker")
        return matches[0]


def _development_schedule(
    artifacts: _ExecutionOutcomeArtifactStore,
    manifest: CausalExecutionOutcomeManifest | DevelopmentOnlyExecutionOutcomeManifest,
) -> pa.Table:
    schedule_columns = (
        "sequence",
        "formation_session",
        "formation_close_at",
        "entry_session",
        "entry_open_at",
        "holding_end_session",
        "holding_end_open_at",
        "actual_session_span",
    )
    tables = tuple(
        artifacts.read_chunk(chunk, columns=["listing_id", *schedule_columns])
        for chunk in manifest.development_chunks
    )
    if not tables:
        raise ValueError("causal execution development schedule is absent")
    grouped = (
        pa.concat_tables(tables)
        .group_by(schedule_columns)
        .aggregate([("listing_id", "count")])
        .sort_by([("sequence", "ascending")])
    )
    rows = grouped.to_pylist()
    expected_listing_count = len(manifest.listing_ids)
    if len(rows) != manifest.development_formation_count or any(
        row["listing_id_count"] != expected_listing_count for row in rows
    ):
        raise ValueError("causal execution development schedule is inconsistent")
    points = tuple(
        CausalExecutionSchedulePoint.model_validate({name: row[name] for name in schedule_columns})
        for row in rows
    )
    if tuple(value.sequence for value in points) != tuple(
        range(points[0].sequence, points[0].sequence + len(points))
    ) or tuple(value.formation_session for value in points) != tuple(
        sorted({value.formation_session for value in points})
    ):
        raise ValueError("causal execution development schedule is inconsistent")
    return pa.Table.from_pylist([value.model_dump(mode="python") for value in points])


class DevelopmentOnlyExecutionOutcomeReader:
    """Read one development-only snapshot, with no sealed-holdout capability at all.

    Deliberately not a subclass of the ordinary reader. Inheriting would give it
    ``read_sealed_holdout`` to override and a ``manifests`` category to share,
    and the point of the successor contract is that neither exists for it: there
    is no sealed child to release and no frozen manifest to be mistaken for.

    It offers the same three question-shapes the fold path asks -- which
    formations have matured, the rows for an admitted fold, and what method the
    snapshot is sealed to -- so a caller switches readers rather than switching
    code paths.
    """

    def __init__(self, artifact_root: Path) -> None:
        self.artifacts = _ExecutionOutcomeArtifactStore(artifact_root)

    def manifest_uri(self, snapshot_hash: str) -> str:
        return str(self.artifacts._uri(DEVELOPMENT_ONLY_MANIFEST_CATEGORY, snapshot_hash))

    def load_manifest(self, snapshot_hash: str) -> DevelopmentOnlyExecutionOutcomeManifest:
        return cast(
            DevelopmentOnlyExecutionOutcomeManifest,
            DevelopmentOnlyExecutionOutcomeManifest.model_validate(
                self.artifacts.load_json(
                    category=DEVELOPMENT_ONLY_MANIFEST_CATEGORY,
                    uri=self.manifest_uri(snapshot_hash),
                )
            ),
        )

    def _manifest_by_ref(self, manifest_ref: str) -> DevelopmentOnlyExecutionOutcomeManifest:
        return cast(
            DevelopmentOnlyExecutionOutcomeManifest,
            DevelopmentOnlyExecutionOutcomeManifest.model_validate(
                self.artifacts.load_json(
                    category=DEVELOPMENT_ONLY_MANIFEST_CATEGORY, uri=manifest_ref
                )
            ),
        )

    def read_development_sessions(self, manifest_ref: str, sessions: tuple[date, ...]) -> pa.Table:
        if not sessions or sessions != tuple(sorted(set(sessions))):
            raise ValueError("development session request must be ordered and non-empty")
        manifest = self._manifest_by_ref(manifest_ref)
        return _rows_for_sessions(self.artifacts, manifest.development_chunks, sessions)

    def read_development_schedule(self, manifest_ref: str) -> pa.Table:
        """Read the shared, per-formation schedule of a development-only snapshot."""
        return _development_schedule(self.artifacts, self._manifest_by_ref(manifest_ref))

    def available_development_sessions(
        self, manifest_ref: str, *, holding_end_through: date
    ) -> tuple[date, ...]:
        manifest = self._manifest_by_ref(manifest_ref)
        return _matured_sessions(
            self.artifacts, manifest.development_chunks, holding_end_through=holding_end_through
        )

    def read_sealed_holdout(self, _manifest_ref: str) -> pa.Table:
        """There is none, and saying so is different from refusing to release one."""
        raise PermissionError("DEVELOPMENT_ONLY_OUTCOME_HAS_NO_SEALED_HOLDOUT")

    def marker_for_snapshot(self, snapshot_hash: str) -> DevelopmentOnlyExecutionOutcomeMarker:
        matches = self.artifacts.documents(
            DEVELOPMENT_ONLY_MARKER_CATEGORY,
            DevelopmentOnlyExecutionOutcomeMarker,
            about=snapshot_hash,
        )
        if len(matches) != 1:
            raise ValueError("development-only snapshot does not resolve one marker")
        return matches[0]

    def resolve_method_seal(self, snapshot_hash: str) -> ExecutionOutcomeMethodSeal:
        """Resolve authority through the same terminal marker and the same verifier.

        A development-only snapshot with no seal is not "legacy" -- the contract
        postdates the seam, so an unsealed one was written by something that had
        no authority to write it. It refuses rather than degrading to readback.
        """
        manifest = self.load_manifest(snapshot_hash)
        markers = self.artifacts.documents(
            METHOD_SEAL_MARKER_CATEGORY, ExecutionOutcomeMethodSealMarker, about=snapshot_hash
        )
        if len(markers) != 1:
            raise ExecutionOutcomeMethodError("DEVELOPMENT_ONLY_OUTCOME_SEAL_UNRESOLVED")
        seal_marker = markers[0]
        outcome_marker = self.marker_for_snapshot(snapshot_hash)
        binding = ExecutionOutcomeMethodBinding.model_validate(
            self.artifacts.load_json(category=METHOD_BINDING_CATEGORY, uri=seal_marker.binding_ref)
        )
        catalog = build_installed_execution_outcome_method_catalog(binding.recipe_id)
        policies = build_installed_execution_outcome_publication_policy_catalog(binding.recipe_id)
        if policies.resolve(binding.recipe_id).publication_scope != "DEVELOPMENT_ONLY":
            # A method whose admission covers a sealed holdout has no business
            # publishing under a contract that carries none.
            raise ExecutionOutcomeMethodError("DEVELOPMENT_ONLY_OUTCOME_SCOPE_NOT_ADMITTED")
        verify_execution_outcome_method_seal_marker(
            seal_marker=seal_marker,
            outcome_marker=outcome_marker,
            outcome_marker_ref=self.artifacts._uri(
                DEVELOPMENT_ONLY_MARKER_CATEGORY, outcome_marker.marker_hash
            ),
            manifest=manifest,
            manifest_ref=self.manifest_uri(snapshot_hash),
            binding=binding,
            binding_ref=self.artifacts._uri(METHOD_BINDING_CATEGORY, binding.binding_hash),
            catalog=catalog,
            expected_catalog_hash=catalog.binding.catalog_hash,
            policies=policies,
        )
        return ExecutionOutcomeMethodSeal(
            disposition="METHOD_BOUND",
            seal_marker=seal_marker,
            outcome_marker=outcome_marker,
            binding=binding,
        )


class CausalExecutionOutcomePolicyHoldoutReader(CausalExecutionOutcomeDevelopmentReader):
    """Read one claim-bound Policy Holdout without exposing a generic sealed reader."""

    def __init__(
        self,
        *,
        market_store: PanelStateRepository,
        artifact_root: Path,
        authority: PolicyHoldoutExecutionOutcomeAuthority,
    ) -> None:
        """Verify claim authority and load its exact outcome release.

        Args:
            market_store: Source of the claimed market state.
            artifact_root: Root holding the durable outcome graph.
            authority: Claim-bound authority for this reader.

        Raises:
            ValueError: If the active claim or release cannot be verified.

        """
        super().__init__(artifact_root)
        self.market_store = market_store
        self.artifact_root = artifact_root.resolve()
        self.authority = authority
        self.manifest_ref = authority.source_manifest_ref
        self.claim_hash = authority.claim_hash
        self.embargo_session = authority.embargo_session
        self.formation_sessions = authority.formation_sessions
        self._verified_tables: dict[str, pa.Table] = {}
        self._validate_active_authority()
        self.release = self._obtain_release(authorized_at=authority.claimed_at)

    def _validate_active_authority(self) -> None:
        root = self.artifact_root / "model-validation" / "portfolio-policy"
        try:
            active = json.loads((root / "claims" / "active.json").read_text(encoding="utf-8"))
            if active != {"claim_hash": self.authority.claim_hash}:
                raise ValueError("active claim mismatch")
            claim = json.loads(
                (
                    root
                    / "claims"
                    / "content"
                    / f"{blake3_filename(self.authority.claim_hash)}.json"
                ).read_text(encoding="utf-8")
            )
            mandate = json.loads(
                (
                    root / "mandates" / f"{blake3_filename(self.authority.mandate_hash)}.json"
                ).read_text(encoding="utf-8")
            )
            authority_index = json.loads(
                (
                    root
                    / "execution-outcome-authorities"
                    / "by-claim"
                    / f"{blake3_filename(self.authority.claim_hash)}.json"
                ).read_text(encoding="utf-8")
            )
            durable_authority = json.loads(
                (
                    root
                    / "execution-outcome-authorities"
                    / f"{blake3_filename(self.authority.authority_hash)}.json"
                ).read_text(encoding="utf-8")
            )
        except Exception as error:
            raise ValueError("policy holdout execution outcome authority is unavailable") from error
        claim_identity = {key: value for key, value in claim.items() if key != "claim_hash"}
        mandate_identity = {key: value for key, value in mandate.items() if key != "mandate_hash"}
        if (
            claim.get("claim_hash") != canonical_hash(claim_identity)
            or mandate.get("mandate_hash") != canonical_hash(mandate_identity)
            or claim.get("mandate_hash") != self.authority.mandate_hash
            or claim.get("slate_hash") != self.authority.slate_hash
            or claim.get("task_id") != self.authority.task_id
            or mandate.get("slate_hash") != self.authority.slate_hash
            or mandate.get("validation_numerical_binding_hash")
            != self.authority.validation_numerical_binding_hash
            or tuple(value["alpha_program_hash"] for value in mandate.get("alpha_recipes", ()))
            != self.authority.alpha_program_hashes
            or mandate.get("typed_user_authority") != "USER_AUTHORIZED_ONE_TIME_POLICY_HOLDOUT"
            or mandate.get("holdout_embargo_session") != self.authority.embargo_session.isoformat()
            or tuple(mandate.get("holdout_formation_sessions", ()))
            != tuple(value.isoformat() for value in self.authority.formation_sessions)
            or mandate.get("system_holdout_state") != "UNREAD"
            or authority_index
            != {
                "authority_hash": self.authority.authority_hash,
                "claim_hash": self.authority.claim_hash,
            }
            or durable_authority != self.authority.model_dump(mode="json")
        ):
            raise ValueError("policy holdout execution outcome authority is invalid")

    @classmethod
    def release_index_exists(cls, *, artifact_root: Path, claim_hash: str) -> bool:
        """Report physical release presence without treating corruption as absence."""
        return _ExecutionOutcomeArtifactStore(artifact_root).files.exists(
            cls._release_index(claim_hash)
        )

    @classmethod
    def _release_index(cls, claim_hash: str) -> str:
        """The name of the entry that says which release a claim has."""
        return _ExecutionOutcomeArtifactStore.name(CLAIM_CATEGORY, claim_hash)

    @classmethod
    def load_release(
        cls, *, artifact_root: Path, claim_hash: str
    ) -> PolicyHoldoutExecutionOutcomeRelease:
        """Load and verify the release indexed by one claim.

        Args:
            artifact_root: Root holding release artifacts.
            claim_hash: Authorized claim whose release is requested.

        Returns:
            The exact durable release for that claim.

        Raises:
            ValueError: If the release is missing, malformed, or misbound.

        """
        artifacts = _ExecutionOutcomeArtifactStore(artifact_root)
        try:
            payload = json.loads(artifacts.files.read(cls._release_index(claim_hash)) or b"")
            if (
                set(payload) != {"claim_hash", "release_hash"}
                or payload["claim_hash"] != claim_hash
                or not isinstance(payload["release_hash"], str)
            ):
                raise ValueError("claim mismatch")
            value = PolicyHoldoutExecutionOutcomeRelease.model_validate(
                artifacts.load_json(
                    category=RELEASE_CATEGORY,
                    uri=artifacts._uri(RELEASE_CATEGORY, str(payload["release_hash"])),
                )
            )
        except Exception as error:
            raise ValueError("policy holdout execution outcome release is unavailable") from error
        if value.claim_hash != claim_hash:
            raise ValueError("policy holdout execution outcome release lineage is invalid")
        return cast(PolicyHoldoutExecutionOutcomeRelease, value)

    def _obtain_release(self, *, authorized_at: datetime) -> PolicyHoldoutExecutionOutcomeRelease:
        manifest = CausalExecutionOutcomeManifest.model_validate(
            self.artifacts.load_json(category="manifests", uri=self.manifest_ref)
        )
        if (
            manifest.snapshot_hash != self.authority.source_snapshot_hash
            or self.manifest_ref != self.authority.source_manifest_ref
            or self.formation_sessions != tuple(sorted(set(self.formation_sessions)))
            or len(self.formation_sessions) != 252
            or self.embargo_session >= self.formation_sessions[0]
        ):
            raise ValueError("policy holdout execution outcome axis is invalid")
        current = self.market_store.current_quality_filtered_research_manifest(
            market_profile_id="us-current-index-research"
        )
        if current is None:
            raise ValueError("policy holdout execution outcome manifest is unavailable")
        listing_ids = tuple(sorted(value.listing_id for value in current.listings))
        if (
            listing_ids != manifest.listing_ids
            or canonical_hash(listing_ids) != manifest.listing_set_hash
        ):
            raise ValueError("policy holdout execution outcome listing axis changed")
        final_point = self._final_schedule_point(authorized_at=authorized_at)
        watermark = self.market_store.execution_source_watermark(
            current, through=final_point.holding_end_session
        )
        index = self._release_index(self.claim_hash)
        if self.artifacts.files.exists(index):
            durable = self.load_release(
                artifact_root=self.artifact_root, claim_hash=self.claim_hash
            )
            if (
                durable.source_snapshot_hash != manifest.snapshot_hash
                or durable.source_listing_set_hash != manifest.listing_set_hash
                or durable.universe_manifest_revision != current.revision_sha256
                or durable.source_watermark_hash != watermark["watermark_hash"]
                or durable.embargo_session != self.embargo_session
                or durable.formation_sessions != self.formation_sessions
            ):
                raise ValueError("policy holdout execution outcome release authority changed")
            self.artifacts.read_chunk(durable.extension_chunk)
            return durable

        extension = self._build_extension_chunk(
            current=current,
            point=final_point,
        )
        values = {
            "claim_hash": self.claim_hash,
            "source_snapshot_hash": manifest.snapshot_hash,
            "source_listing_set_hash": manifest.listing_set_hash,
            "universe_manifest_revision": current.revision_sha256,
            "source_watermark_hash": watermark["watermark_hash"],
            "embargo_session": self.embargo_session,
            "formation_sessions": self.formation_sessions,
            "extension_chunk": extension,
        }
        identity = PolicyHoldoutExecutionOutcomeRelease.model_construct(
            **values, release_hash=""
        ).model_dump(mode="json", exclude={"release_hash"})
        release = PolicyHoldoutExecutionOutcomeRelease(
            **values,
            release_hash=canonical_hash(identity),
        )
        self.artifacts.publish_json(
            category=RELEASE_CATEGORY,
            payload=release.model_dump(mode="json"),
            identity_field="release_hash",
        )
        self.artifacts.files.write(
            index,
            json.dumps(
                {"claim_hash": self.claim_hash, "release_hash": release.release_hash},
                sort_keys=True,
                separators=(",", ":"),
            ).encode(),
        )
        return self.load_release(artifact_root=self.artifact_root, claim_hash=self.claim_hash)

    def _final_schedule_point(self, *, authorized_at: datetime) -> CausalExecutionSchedulePoint:
        """Resolve the trailing point of the claim under the one-session method.

        The Policy Holdout release is frozen at the one-session clock, so this
        names that recipe explicitly rather than accepting one. What changed is
        that the offsets now come from the recipe instead of from ``common[1]``
        and ``common[2]``: the calendar is still the only source of sessions,
        but the arithmetic over it belongs to the method.
        """
        recipe = build_one_session_recipe()
        formation = self.formation_sessions[-1]
        # The lookahead is expressed in calendar days only to bound the calendar
        # query; every offset below indexes resolved ordered sessions. Sized so
        # the one-session window is exactly the seven days it always was.
        lookahead_days = 7 + 3 * (recipe.exit_offset_sessions - 2)
        calendar = materialize_calendar_schedule(
            ("XNYS", "XNAS"),
            start=formation,
            end=formation + date.resolution * lookahead_days,
            as_of_timestamp=authorized_at,
        )
        venues: dict[date, dict[str, dict[str, object]]] = {}
        for row in calendar.to_pylist():
            venues.setdefault(row["session_date"], {})[row["calendar_id"]] = row
        common: list[tuple[date, dict[str, object]]] = []
        for session, rows in sorted(venues.items()):
            if set(rows) != {"XNYS", "XNAS"}:
                continue
            xnys, xnas = rows["XNYS"], rows["XNAS"]
            if (
                xnys["session_open_timestamp"] != xnas["session_open_timestamp"]
                or xnys["session_close_timestamp"] != xnas["session_close_timestamp"]
            ):
                raise ValueError("common execution calendar venue clocks disagree")
            common.append((session, xnys))
        try:
            return resolve_final_schedule_point(
                recipe=recipe,
                ordered_sessions=tuple(session for session, _row in common),
                session_clocks={session: row for session, row in common},
                formation_session=formation,
            )
        except ExecutionOutcomeMethodError as error:
            raise ValueError("policy holdout final execution schedule is unavailable") from error

    def _build_extension_chunk(
        self,
        *,
        current: UniverseManifest,
        point: CausalExecutionSchedulePoint,
    ) -> CausalExecutionOutcomeChunk:
        listings = tuple(sorted(current.listings, key=lambda value: value.listing_id))
        recipe = build_one_session_recipe()
        axis = (point.formation_session, point.entry_session, point.holding_end_session)
        windows = ExecutionDividendWindows(recipe=recipe, ordered_sessions=axis, points=(point,))
        ids = tuple(listing.listing_id for listing in listings)
        bars_by_listing = self.market_store.raw_bar_tables(
            dict.fromkeys(ids, point.entry_session), through=point.holding_end_session
        )
        actions_by_listing = self.market_store.actions_by_listing(ids)
        sources = (
            (
                listing.listing_id,
                listing.symbol,
                bars_by_listing[listing.listing_id],
                _action_dividends(
                    actions_by_listing[listing.listing_id], through=point.holding_end_session
                ),
            )
            for listing in listings
        )
        table = derive_execution_cross_section(
            ListingExecutionSchedule((point,)), windows, sources, listing_count=len(listings)
        )
        return self.artifacts.publish_chunk(split="SEALED_HOLDOUT", table=table)

    def _verified_table(self, chunk: CausalExecutionOutcomeChunk) -> pa.Table:
        cached = self._verified_tables.get(chunk.content_hash)
        if cached is not None:
            return cached
        table = (
            self.artifacts.read_chunk(chunk)
            .combine_chunks()
            .sort_by([("formation_session", "ascending"), ("listing_id", "ascending")])
        )
        formations = table["formation_session"]
        if (
            table.num_rows != chunk.row_count
            or not table.num_rows
            or formations[0].as_py() != chunk.first_formation_session
            or formations[-1].as_py() != chunk.last_formation_session
            or not rows_intact(table)
            or chunk_identity(table) != chunk.content_hash
        ):
            raise ValueError("policy holdout execution outcome chunk is tampered")
        self._verified_tables[chunk.content_hash] = table
        return table

    def _authorized_chunks(
        self, manifest: CausalExecutionOutcomeManifest
    ) -> tuple[CausalExecutionOutcomeChunk, ...]:
        return (
            *manifest.development_chunks,
            *manifest.sealed_holdout_chunks,
            self.release.extension_chunk,
        )

    def read_development_sessions(
        self,
        manifest_ref: str,
        sessions: tuple[date, ...],
    ) -> pa.Table:
        """Read only sessions admitted by this claim-bound release."""
        if (
            manifest_ref != self.manifest_ref
            or not sessions
            or sessions != tuple(sorted(set(sessions)))
        ):
            raise ValueError("policy holdout execution outcome request is invalid")
        manifest = CausalExecutionOutcomeManifest.model_validate(
            self.artifacts.load_json(category="manifests", uri=manifest_ref)
        )
        in_range = False
        tables = []
        wanted = pa.array(sessions, type=pa.date32())
        for chunk in self._authorized_chunks(manifest):
            if (
                chunk.first_formation_session > sessions[-1]
                or chunk.last_formation_session < sessions[0]
            ):
                continue
            in_range = True
            start = bisect_left(sessions, chunk.first_formation_session)
            if start == len(sessions) or sessions[start] > chunk.last_formation_session:
                continue
            table = selected = None
            with span("read", "policy_holdout_filter_input"):
                table = self._verified_table(chunk)
                selected = table.filter(pc.is_in(table["formation_session"], value_set=wanted))
            tables.append(selected)
        if not tables:
            if in_range:
                raise ValueError("policy holdout execution outcome request exceeds authority")
            return pa.table({})
        filtered = pa.concat_tables(tables)
        observed = pc.unique(filtered["formation_session"])
        allowed = set(self.formation_sessions)
        if (
            len(observed) != len(sessions)
            or filtered.num_rows != len(sessions) * len(manifest.listing_ids)
            or any(
                session not in allowed
                and not any(
                    chunk.first_formation_session <= session <= chunk.last_formation_session
                    for chunk in manifest.development_chunks
                )
                for session in sessions
            )
        ):
            raise ValueError("policy holdout execution outcome request exceeds authority")
        return filtered

    def available_development_sessions(
        self,
        manifest_ref: str,
        *,
        holding_end_through: date,
    ) -> tuple[date, ...]:
        """Return released formations mature by a holding-end date."""
        if manifest_ref != self.manifest_ref:
            raise ValueError("policy holdout execution outcome request is invalid")
        manifest = CausalExecutionOutcomeManifest.model_validate(
            self.artifacts.load_json(category="manifests", uri=manifest_ref)
        )
        admitted = pa.scalar(holding_end_through, type=pa.date32())
        formations = []
        for chunk in self._authorized_chunks(manifest):
            table = selected = None
            with span("read", "policy_holdout_filter_input"):
                table = self.artifacts.read_chunk(
                    chunk, columns=["formation_session", "holding_end_session"]
                )
                selected = table.filter(pc.less_equal(table["holding_end_session"], admitted))
            formations.append(pc.unique(selected["formation_session"]))
        unique = pc.unique(pa.concat_arrays(formations))
        with span("materialize", "policy_holdout_python_sessions"):
            sessions = tuple(pc.take(unique, pc.sort_indices(unique)).to_pylist())
        return sessions

    def read_sealed_holdout(self, _manifest_ref: str) -> pa.Table:
        """Refuse generic sealed-holdout reads without a specific release."""
        raise PermissionError("GENERIC_SEALED_HOLDOUT_RELEASE_AUTHORITY_UNAVAILABLE")


def committed_outcome_chunks(
    workspace: Path,
) -> Iterator[tuple[_ExecutionOutcomeArtifactStore, CausalExecutionOutcomeChunk, Path]]:
    """Each outcome chunk `workspace` committed, its store and the path of its legacy file: the
    manifests its markers commit, in its artifacts and its research inputs (development chunks
    only there), and its policy-holdout extensions. A chunk with no file there was written to the
    catalog of the data root it was served on."""

    workspace = workspace.resolve()
    roots = [(workspace / "artifacts", False)]
    inputs = workspace / "research-inputs"
    if inputs.is_dir():
        roots.extend(
            (path / "source/artifacts", True) for path in sorted(inputs.iterdir()) if path.is_dir()
        )
    for artifact_root, bound in roots:
        if not resolved_path(artifact_root).is_relative_to(path_spelling(workspace)):
            raise ValueError("causal_outcomes.upgrade_path_invalid")
        store = _ExecutionOutcomeArtifactStore(artifact_root)
        published = {
            one.snapshot_hash for one in store.documents("markers", CausalExecutionOutcomeMarker)
        }
        diagnostic = {
            one.snapshot_hash
            for one in store.documents(
                DEVELOPMENT_ONLY_MARKER_CATEGORY, DevelopmentOnlyExecutionOutcomeMarker
            )
        }
        readers = (
            (
                store.documents("manifests", CausalExecutionOutcomeManifest),
                published,
                CausalExecutionOutcomeDevelopmentReader,
            ),
            (
                store.documents(
                    DEVELOPMENT_ONLY_MANIFEST_CATEGORY, DevelopmentOnlyExecutionOutcomeManifest
                ),
                diagnostic,
                DevelopmentOnlyExecutionOutcomeReader,
            ),
        )
        chunks: list[CausalExecutionOutcomeChunk] = []
        for manifests, markers, reader_type in readers:
            reader = reader_type(artifact_root)
            for manifest in manifests:
                if manifest.snapshot_hash not in markers:
                    continue  # no marker: the old producer never committed it
                reader.marker_for_snapshot(manifest.snapshot_hash)
                reader.resolve_method_seal(manifest.snapshot_hash)
                chunks.extend(manifest.development_chunks)
                if not bound and isinstance(manifest, CausalExecutionOutcomeManifest):
                    chunks.extend(manifest.sealed_holdout_chunks)
        if not bound:
            for name in store.files.names(CLAIM_CATEGORY):
                claim_hash = blake3_from_filename(name.removesuffix(".json"))
                if claim_hash is None:
                    raise ValueError("causal_outcomes.upgrade_path_invalid")
                release = CausalExecutionOutcomePolicyHoldoutReader.load_release(
                    artifact_root=artifact_root, claim_hash=claim_hash
                )
                chunks.append(release.extension_chunk)
        for chunk in chunks:
            path = store._parquet_path(chunk.split, chunk.content_hash)
            if not resolved_path(path).is_relative_to(path_spelling(workspace)):
                raise ValueError("causal_outcomes.upgrade_path_invalid")
            yield store, chunk, path


def execution_outcome_upgrade_family() -> Family:
    """The upgrade runner's one migration, verification and rollback switch for outcomes."""

    def legacy_tables(runner: UpgradeRunner) -> Iterator[tuple[str, pa.Table]]:
        for workspace in runner.workspaces:
            for store, chunk, path in committed_outcome_chunks(workspace):
                if not path.exists():  # written to the catalog only, by this version
                    held = history.read_execution_outcome(chunk.content_hash, ["listing_id"])
                    if held.num_rows != chunk.row_count:  # else outcome_missing refused it
                        raise ValueError("causal_outcomes.upgrade_chunk_invalid")
                    continue  # the catalog holds its rows: nothing to upgrade
                table = store.read_legacy_chunk(
                    chunk, count_error="causal_outcomes.upgrade_chunk_invalid"
                )
                yield chunk.content_hash, table

    def step(runner: UpgradeRunner) -> None:
        for digest, table in legacy_tables(runner):
            actual = history.write_execution_outcome(
                digest, table, upgrade_owner=(runner.log, runner.root)
            )
            artifact = runner.map_id("execution-outcomes", digest, actual)
            if actual != artifact:
                raise ValueError("causal_outcomes.upgrade_chunk_invalid")

    def verify(runner: UpgradeRunner) -> bool:
        for digest, old in legacy_tables(runner):
            new = history.read_execution_outcome(digest).cast(_schema())
            if not old.equals(new):
                return False
        return True

    return Family("execution-outcomes", step, verify)


__all__ = [
    "CausalExecutionOutcomeDevelopmentReader",
    "CausalExecutionOutcomePolicyHoldoutReader",
    "CausalOutcomeDevelopmentRows",
    "committed_outcome_chunks",
    "execution_outcome_upgrade_family",
]
