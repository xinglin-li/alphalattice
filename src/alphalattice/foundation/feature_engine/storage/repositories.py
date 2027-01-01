"""Feature and panel repositories over the shared workspace database."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Literal,
    Protocol,
    cast,
    overload,
    runtime_checkable,
)

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.quant.sector_history import SectorHistory
from alphalattice.control.workspace_runtime.database import (
    WorkspaceDatabase,
    WorkspaceRepository,
    checkpoint_workspace_database,
)
from alphalattice.control.workspace_runtime.storage.readiness import (
    WorkspaceReadinessRepository,
)
from alphalattice.foundation.data_layer.input_decisions import (
    Deciding,
    Grant,
    Question,
    SetAside,
)
from alphalattice.foundation.data_layer.panel_storage import publish_feature_input_file
from alphalattice.foundation.data_layer.panels import ACTIVE, Panels, lifecycles
from alphalattice.foundation.data_layer.panels import moment as panel_moment
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.catalog.layer import FeatureCatalogLayer
from alphalattice.foundation.feature_engine.contracts import (
    PanelCrossSectionRange,
    PanelSourceExclusion,
    TemporalKnowledgeBoundary,
)
from alphalattice.foundation.feature_engine.inputs.contracts import (
    ListingQuarantine,
    QualificationDomain,
    quarantine_qualification_domain,
)
from alphalattice.foundation.feature_engine.panels import availability as panel_availability
from alphalattice.foundation.feature_engine.publication.current_storage import (
    layered_row_hash,
    refuse_before_0_2_7,
)
from alphalattice.foundation.feature_engine.storage.contracts import (
    BindableSectorEvidence,
    PanelContentIdentity,
    SectorReferenceState,
)
from alphalattice.foundation.feature_engine.storage.value_store import FeatureValueStore
from alphalattice.foundation.market_data_ops.publication.projection import (
    ADJUSTED_CLOSE_DIAGNOSTIC_POLICY_HASH,
    DailyPriceBasis,
    FeatureAdmissionBlocked,
    ProjectedBar,
    adjusted_ratio_from_columns,
    dividend_adjusted_closes,
    project_as_traded_series,
    project_research_series,
)
from alphalattice.foundation.market_data_ops.returns.sector_revision_identity import (
    sector_revision_hash,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    FailureEvidence,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    UniverseManifest,
)
from alphalattice.foundation.market_data_ops.storage import (
    company_sectors,
    own_records,
    sector_readings,
    world_reads,
)
from alphalattice.foundation.market_data_ops.storage.company_audits import ActionAuditReceipt
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    _canonical_hash,
    _selected_providers,
    _utc_aware,
    _utc_naive,
)
from alphalattice.kernel import storage
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.identity import blake3_digest, is_blake3

if TYPE_CHECKING:
    import duckdb
    import numpy as np
    import pyarrow as pa


class _FeatureInputAdmissionLike(Protocol):
    """Storage-facing shape of one Gateway admission."""

    evidence_scope: str


@runtime_checkable
class _FeatureInputGatewayResultLike(Protocol):
    """Storage-facing shape of one admitted Gateway result."""

    research_manifest: UniverseManifest | None
    quarantines: tuple[ListingQuarantine, ...]
    deferred: object | None
    agent_cases: tuple[object, ...]
    admission: _FeatureInputAdmissionLike | None
    failure_reasons: tuple[str, ...]


@runtime_checkable
class _QuarantineContinuationLike(Protocol):
    """Storage-facing shape of one standing-quarantine continuation."""

    continuation_hash: str
    continued_from_quarantine_hash: str
    quarantine: ListingQuarantine

    def document(self) -> dict[str, object]: ...


_SECTOR_OBSERVATION_MAX_AGE_DAYS: Final = 30


def _staged_rows(columns: Sequence[str], rows: Sequence[Sequence[object]]) -> pa.Table:
    """The Arrow table of non-empty ``rows``, each a value per column in ``columns`` order.

    Built by column: what `pa.Table.from_pylist` builds from a mapping per row -- it
    gathers each column's values and converts them with `pa.array` -- without the
    mappings (1.19M rows over a first build's Feature rows).
    """
    import pyarrow as pa  # lazy: only builders of staged rows use Arrow

    by_column = zip(*rows, strict=True)
    return pa.table(
        {name: pa.array(values) for name, values in zip(columns, by_column, strict=True)}
    )


@dataclass(frozen=True)
class FeatureSourceInputs:
    """One listing's stored source inputs, as the store reads them for its input block.

    What the block is projected from (``projected_feature_rows``) and the lineage it is recorded
    under: read by a build's writer and projected where the listing is computed, so the writer
    builds no object per bar.
    """

    listing_id: str
    bars: pa.Table
    """Its raw bars over the block's sessions, as ``MarketDataRepository.raw_bar_tables`` reads."""
    actions: tuple[CorporateActionEvent, ...]
    """Every recorded corporate action of the listing."""
    adjusted_close: pa.Table | None
    """The provider's adjusted closes over the bars' sessions (``session_date``,
    ``adjusted_close``), in session order, where the catalog reads them; None where the adjusted
    closes are computed from the bars and actions."""
    daily_price_basis: DailyPriceBasis
    allow_missing_adjusted: bool
    as_traded: bool
    raw_hash: str
    action_hash: str


def projected_feature_frames(
    feature: FeatureStateRepository,
    manifest: UniverseManifest,
    listing_ids: Sequence[str],
    *,
    through: date,
    start: date,
) -> Iterator[tuple[str, pa.Table, str, str]]:
    """Yield each listing's projected return inputs from one read per source table."""
    import pyarrow as pa  # lazy: preflight consumes only its projected Arrow columns

    held = feature.feature_source_inputs_by_listing(
        {listing_id: (manifest, start) for listing_id in listing_ids}, through=through
    )
    for listing_id in dict.fromkeys(listing_ids):
        inputs = held.pop(listing_id, None) or feature.feature_source_inputs(
            manifest, listing_id=listing_id, through=through, start=start
        )
        projected = _projected_bars(inputs)
        if inputs.adjusted_close is not None:
            _provider_closes(inputs, inputs.adjusted_close)  # a session it misses is refused here
        returns = pa.table(
            {
                "session_date": pa.array([item.session_date for item in projected], pa.date32()),
                "open_split_adjusted": [item.open_split_adjusted for item in projected],
                "cash_dividend": [item.cash_dividend for item in projected],
            }
        )
        raw_hash, action_hash = inputs.raw_hash, inputs.action_hash
        del projected, inputs
        yield listing_id, returns, raw_hash, action_hash


def projected_feature_rows(inputs: FeatureSourceInputs) -> list[dict[str, object]]:
    """One listing's feature input block, projected from its stored source inputs.

    Args:
        inputs: What ``FeatureStateRepository.feature_source_inputs`` read.

    Returns:
        One row per bar: the projected bar, its adjusted close under the name every recorded
        formula reads it by and, for an as-traded read, the session's as-traded prices and
        re-basing indices. A provider's series carries NaN where an availability-aware read
        misses a close.

    Raises:
        ValueError: The provider's adjusted series does not cover the bars' sessions.
    """
    import numpy as np  # lazy: a listing's closes become columns only during projection

    bars = inputs.bars
    projected = _projected_bars(inputs)
    adjusted_close = (
        dividend_adjusted_closes(
            np.array([item.session_date for item in projected], "datetime64[D]"),
            np.fromiter((item.close_raw for item in projected), np.float64, len(projected)),
            _scoped_actions(inputs),
            daily_price_basis=inputs.daily_price_basis,
        )
        if inputs.adjusted_close is None
        else _provider_closes(inputs, inputs.adjusted_close)
    )
    traded = (
        {
            item.session_date: item
            for item in project_as_traded_series(
                bars, inputs.actions, daily_price_basis=inputs.daily_price_basis
            )
        }
        if inputs.as_traded
        else {}
    )
    payload = []
    for item, adjusted in zip(projected, adjusted_close, strict=True):
        row = item.__dict__.copy()
        row["provider_adjusted_close"] = float(adjusted)
        if inputs.as_traded:
            row.update(
                {
                    key: value
                    for key, value in traded[item.session_date].__dict__.items()
                    if key != "session_date"
                }
            )
        payload.append(row)
    return payload


def _scoped_actions(inputs: FeatureSourceInputs) -> tuple[CorporateActionEvent, ...]:
    """The listing's actions inside the bars' sessions."""
    sessions = inputs.bars.column("session_date")
    first, last = sessions[0].as_py(), sessions[-1].as_py()
    return tuple(item for item in inputs.actions if first <= item.effective_date <= last)


def _projected_bars(inputs: FeatureSourceInputs) -> tuple[ProjectedBar, ...]:
    """Project the trading series from its stored bars and actions."""
    scoped_actions = _scoped_actions(inputs)
    return project_research_series(
        inputs.bars,
        scoped_actions,
        daily_price_basis=inputs.daily_price_basis,
        action_digest=inputs.action_hash if len(scoped_actions) == len(inputs.actions) else None,
    )


def _closes_by_listing(adjusted: pa.Table, listings: Iterable[str]) -> dict[str, pa.Table]:
    """Each listing's rows of the provider's closes, read in listing order; none is an empty one."""
    import pyarrow.compute as pc  # lazy: the listing axis stays in Arrow

    bounds: dict[str, tuple[int, int]] = {}
    offset = 0
    for chunk in pc.run_end_encode(adjusted.column("listing_id")).chunks:
        start = offset
        for listing, end in zip(chunk.values.to_pylist(), chunk.run_ends.to_pylist(), strict=True):
            stop = offset + end
            bounds[listing] = (bounds[listing][0] if listing in bounds else start, stop)
            start = stop
        offset += len(chunk)
    values = adjusted.select(["session_date", "adjusted_close"])
    return {
        listing: values.slice(first, last - first)
        for listing in listings
        for first, last in (bounds.get(listing, (0, 0)),)
    }


def _provider_closes(inputs: FeatureSourceInputs, adjusted: pa.Table) -> np.ndarray:
    """The provider's adjusted closes on the bars' sessions, once their coverage is proved."""
    import numpy as np  # lazy: align the provider's date axis only during projection

    raw_sessions = np.sort(inputs.bars["session_date"].to_numpy())
    adjusted_sessions = adjusted["session_date"].to_numpy()
    adjusted_values = adjusted["adjusted_close"]
    if adjusted_values.null_count:
        raise ValueError("provider adjusted series contains a null close")
    adjusted_close = adjusted_values.to_numpy()
    if np.array_equal(raw_sessions, adjusted_sessions):
        return adjusted_close
    positions = np.searchsorted(raw_sessions, adjusted_sessions)
    if (positions == len(raw_sessions)).any() or not np.array_equal(
        raw_sessions[positions], adjusted_sessions
    ):
        raise ValueError("provider adjusted series does not cover the feature input sessions")
    aligned = np.full(len(raw_sessions), np.nan)
    aligned[positions] = adjusted_close
    if not inputs.allow_missing_adjusted and len(np.unique(positions)) != len(raw_sessions):
        raise ValueError("provider adjusted series does not cover the feature input sessions")
    return aligned


def reference_adjusted_closes(
    feature: FeatureStateRepository,
    listing_id: str,
    *,
    daily_price_basis: DailyPriceBasis,
    start: date,
    through: date,
) -> dict[date, float]:
    """The market reference's adjusted close of each session, as every feature reads it.

    Args:
        feature: The workspace's feature store, whose catalog says which series that is.
        listing_id: The reference's listing.
        daily_price_basis: Its market profile's price basis.
        start: The first session asked for.
        through: The last session asked for.

    Returns:
        One close a session the reference holds.
    """
    market = feature._market_data
    if feature._resolve_installed_catalog().reads_provider_series:
        return {
            point.session_date: float(point.adjusted_close)
            for point in market.provider_adjusted_closes(listing_id, start=start, through=through)
        }
    bars = market.raw_bar_tables({listing_id: start}, through=through)[listing_id]
    if not bars.num_rows:
        return {}
    sessions = bars.column("session_date").to_numpy().astype("datetime64[D]")
    first, last = sessions[0].item(), sessions[-1].item()
    closes = dividend_adjusted_closes(
        sessions,
        bars.column("close").to_numpy(),
        [item for item in market.actions(listing_id) if first <= item.effective_date <= last],
        daily_price_basis=daily_price_basis,
    )
    return dict(zip(sessions.tolist(), closes.tolist(), strict=True))


_FEATURE_READ_BATCH_ROWS = 65_536
_EPOCH: Final = datetime.fromtimestamp(0, UTC)


def _composed_row_hashes(rows: pa.Table, catalog_hash: str) -> pa.Table:
    """A layered catalog's rows with their hash made of their parts' (`layered_row_hash`), which a
    read gives beside each other; one part's rows as they are."""
    held = rows["row_hash"].to_numpy(zero_copy_only=False)
    if not len(held) or "|" not in held[0]:
        return rows
    composed = [layered_row_hash(catalog_hash, hashes.split("|")) for hashes in held]
    at = rows.column_names.index("row_hash")
    return rows.set_column(at, "row_hash", [composed])


def _us(value: datetime) -> int:
    return (value.astimezone(UTC) - _EPOCH) // timedelta(microseconds=1)


def _at(value: int) -> datetime:
    return _EPOCH + timedelta(microseconds=value)


@contextmanager
def _case_store() -> Iterator[None]:
    """A log that cannot be read is said by name, never taken for one without a question."""
    try:
        yield
    except DataError as error:
        raise ValueError("feature_input.case_store_unavailable") from error


def _resolution(found: Question) -> dict[str, object]:
    """A question's answer, proved by the hash it was kept under."""
    resolution = json.loads(found.resolution or "null")
    if _canonical_hash(resolution) != found.resolution_hash:
        raise ValueError("feature_input.resolution_tampered")
    return dict(resolution)


def _quarantine(one: SetAside) -> ListingQuarantine:
    return ListingQuarantine(
        listing_id=one.listing_id,
        reason_codes=tuple(json.loads(one.reasons)),
        evidence_hash=one.evidence_hash,
        agent_proposal_hash=one.agent_proposal_hash,
        execution_receipt_hash=one.execution_receipt_hash,
        recheck_after_at=_at(one.recheck_us),
        quarantine_hash=one.quarantine_hash,
        continued_from_quarantine_hash=one.continued_from,
    )


def _set_aside(
    item: ListingQuarantine,
    manifest_revision: str,
    market_profile: str | None,
    *,
    at_us: int,
    first_session: date | None,
    continuation: str | None = None,
) -> SetAside:
    if (item.continued_from_quarantine_hash is None) != (continuation is None):
        raise ValueError("a continued quarantine carries its continuation record")
    return SetAside(
        quarantine_hash=item.quarantine_hash,
        manifest_revision=manifest_revision,
        market_profile=market_profile,
        listing_id=item.listing_id,
        reasons=json.dumps(item.reason_codes, separators=(",", ":")),
        evidence_hash=item.evidence_hash,
        agent_proposal_hash=item.agent_proposal_hash,
        execution_receipt_hash=item.execution_receipt_hash,
        recheck_us=_us(item.recheck_after_at),
        created_us=at_us,
        first_session=None if first_session is None else first_session.isoformat(),
        continued_from=item.continued_from_quarantine_hash,
        continuation=continuation,
    )


_LIFECYCLE: Final[Mapping[str | None, str]] = {
    None: "ACTIVE",
    "evidence": "CLEARED",
    "person": "WITHDRAWN",
}
"""How a company set aside stands, by what ended it."""


def _take_back_clearance(
    decided: Deciding, one: SetAside | None, receipt: str | None, at_us: int
) -> bool:
    """Undo the one clearance this row was in: every row of its listing that ended at that
    instant under that receipt is set aside again, and due as it was."""
    if one is None or one.cleared_us != at_us or one.qualification_receipt_hash is None:
        return False
    ended = one.qualification_receipt_hash
    if receipt is not None and receipt != ended:
        return False
    for other in decided.aside_of(one.listing_id):
        if (other.cleared_us, other.qualification_receipt_hash) == (at_us, ended):
            decided.set_aside_again(other.quarantine_hash, at_us)
    return True


class FeatureStateRepository(WorkspaceRepository):
    """Own Feature rows, eligibility, reference data, and sector state."""

    def __init__(
        self,
        workspace: Path | WorkspaceDatabase,
        *,
        market_data: MarketDataRepository | None = None,
        installed_catalog: FeatureCatalog | None = None,
    ) -> None:
        """Initialize Feature storage with its market repository and catalog."""
        super().__init__(workspace)
        self._market_data = market_data or MarketDataRepository(self.database)
        self._feature_factor_ids_by_catalog: dict[str, tuple[str, ...]] = {}
        self._installed_catalog = installed_catalog
        self._catalog_layer: FeatureCatalogLayer | None = None
        """The catalog revision this workspace's storage is shaped by.

        Defaults to the shipped catalog, so production is unchanged. It has to be
        composition state for the same reason ``FeatureFoundationService`` holds
        one: the materializer, the persistence factor axis and the panel
        publisher were all already installable, but the DuckDB current-feature
        schema was built from ``FeatureCatalog.load()`` regardless. A workspace
        could therefore compute an extension factor and then fail to persist it,
        because the table had no column of that name. Every writer has to agree
        about which factors exist, and storage is a writer.
        """

    def _resolve_installed_catalog(self) -> FeatureCatalog:
        """Resolve the shaping catalog, loading the shipped one when none was set.

        Deliberately private: the store's public surface is guarded against
        growth, and nothing outside this repository needs to ask it which catalog
        it was composed with -- the composer already knows.
        """

        if self._installed_catalog is None:
            self._installed_catalog = FeatureCatalog.load()
        return self._installed_catalog

    @property
    def values(self) -> FeatureValueStore:
        """The workspace's factor rows, under the installed catalog's layer."""
        return FeatureValueStore(self.database.path, self._resolve_catalog_layer())

    def _resolve_catalog_layer(self) -> FeatureCatalogLayer:
        """The parts whose rows compose the installed catalog's, derived once."""

        if self._catalog_layer is None:
            self._catalog_layer = FeatureCatalogLayer.over(self._resolve_installed_catalog())
        return self._catalog_layer

    def bind_feature_input_candidate(
        self, manifest: UniverseManifest, *, observed_at: datetime
    ) -> None:
        """Own the stable pre-quarantine candidate binding for Feature rechecks."""
        with world_reads.decisions(self._market_data.path).deciding() as decided:
            decided.bind(
                manifest.profile.market_profile_id,
                manifest.manifest_id,
                manifest.revision_sha256,
                _us(observed_at),
            )

    def feature_input_candidate(self, market_profile_id: str) -> UniverseManifest | None:
        """Load the Feature-owned candidate through the Market manifest reader."""
        if not self.path.exists():
            return None
        bound = world_reads.decisions(self._market_data.path).candidate(market_profile_id)
        if bound is None:
            return None
        manifest = self._market_data.load_universe_manifest(bound[0])
        if manifest.revision_sha256 != bound[1]:
            raise ValueError("feature-input candidate binding has drifted")
        return manifest

    @contextmanager
    def feature_build_connection(self):
        """Reuse one writer-compatible connection across a deterministic build."""
        connection = self._market_data._connect()
        try:
            yield connection
            checkpoint_workspace_database(connection)
        finally:
            connection.close()

    def ensure_current_storage(self) -> None:
        """Install the active catalog-shaped Feature current schema. A workspace a release before
        0.2.7 last opened still holds a table 0.2.7 retired at its open, and is refused by name:
        0.2.8 upgrades only from 0.2.7."""
        connection = self._connect()
        try:
            (tables,) = storage.first(
                connection.execute(
                    "SELECT map(list(table_name), list(table_type)) FROM information_schema.tables"
                    " WHERE table_schema = 'main'"
                )
            )
            refuse_before_0_2_7(tables or {})
        finally:
            connection.close()

    def _feature_factor_ids(self, catalog_hash: str) -> tuple[str, ...]:
        cached = self._feature_factor_ids_by_catalog.get(catalog_hash)
        if cached is not None:
            return cached
        layer = self._resolve_catalog_layer()
        if catalog_hash == layer.catalog.binding.catalog_hash:
            factor_ids = tuple(layer.catalog.factor_ids)
        elif catalog_hash in layer.part_hashes:
            factor_ids = tuple(layer.part(catalog_hash).factor_ids)
        else:
            raise ValueError("feature.catalog_binding_mismatch")
        self._feature_factor_ids_by_catalog[catalog_hash] = factor_ids
        return factor_ids

    def projected_feature_frame(
        self,
        manifest: UniverseManifest,
        *,
        listing_id: str,
        through: date,
        start: date | None = None,
        allow_missing_adjusted: bool = False,
        as_traded: bool = False,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> tuple[list[dict[str, object]], str, str]:
        """Return one provider-first feature input block and its lineage.

        Legacy action-derived projection columns remain available to old
        snapshots.  The installed catalog reads the dividend-adjusted close
        computed from these same bars and actions (``dividend_adjusted_closes``),
        never the provider's own series, whose rounding moves between fetches.
        An earlier release's catalog reads that separately stored series and
        never treats the local projection as its total-return authority; there,
        availability-aware callers may carry missing
        adjusted observations as NaN; unmatched extra adjusted dates still
        refuse. The default stays strict and no raw values are substituted.
        ``as_traded`` adds each session's prices and share volume as they traded
        and the indices that re-base them, from every recorded split, later ones
        included, for a formula reading a point-in-time leaf.

        The block is ``projected_feature_rows`` over ``feature_source_inputs``.
        """
        inputs = self.feature_source_inputs(
            manifest,
            listing_id=listing_id,
            through=through,
            start=start,
            allow_missing_adjusted=allow_missing_adjusted,
            as_traded=as_traded,
            _connection=_connection,
        )
        return projected_feature_rows(inputs), inputs.raw_hash, inputs.action_hash

    def feature_source_inputs(
        self,
        manifest: UniverseManifest,
        *,
        listing_id: str,
        through: date,
        start: date | None = None,
        allow_missing_adjusted: bool = False,
        as_traded: bool = False,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> FeatureSourceInputs:
        """One listing's stored source inputs and the lineage of the block they project to.

        The reads of ``projected_feature_frame``, by columns where a listing has a row per
        session: a build's writer reads them and the worker that computes the listing projects
        them (``projected_feature_rows``), so the writer builds no object per bar. The values
        come from the market's reads (``MarketDataRepository.market_reads``); the raw-evidence
        hash, a receipt of the workspace's rows, from the workspace.
        """
        import pyarrow as pa  # lazy: this query converts the source projection to Arrow

        market = self._market_data
        market._assert_manifest_scope(manifest, (listing_id,))
        with market.market_reads(_connection, listings=(listing_id,)) as (reading, tables):
            bars = market._raw_bar_tables(
                reading, {listing_id: start}, through=through, tables=tables
            )[listing_id]
            if not bars.num_rows:
                raise ValueError("listing has no raw bars for feature materialization")
            first_session = cast(date, bars.column("session_date")[0].as_py())
            # What ``actions`` reads, with the provider it selects for the listing's inputs.
            provider, actions = market._provider_actions(reading, (listing_id,), tables)[listing_id]
            adjusted_close = (
                cast(
                    pa.Table,
                    reading.sql(
                        f"""
                        SELECT session_date, adjusted_close
                        FROM {tables["adjusted"]}
                        WHERE listing_id = ? AND provider = ? AND session_date BETWEEN ? AND ?
                        ORDER BY session_date
                        """,
                        params=[listing_id, provider, first_session, through],
                    ).to_arrow_table(),
                )
                if self._resolve_installed_catalog().reads_provider_series
                else None
            )
        connection = _connection or market._connect(read_only=True)
        try:
            raw_hash = market._raw_evidence_hash(
                connection,
                listing_id=listing_id,
                provider=provider,
                history_start=first_session,
                history_end=through,
            )
        finally:
            if _connection is None:
                connection.close()
        return FeatureSourceInputs(
            listing_id=listing_id,
            bars=bars,
            actions=actions,
            adjusted_close=adjusted_close,
            daily_price_basis=manifest.profile.daily_price_basis,
            allow_missing_adjusted=allow_missing_adjusted,
            as_traded=as_traded,
            raw_hash=raw_hash,
            action_hash=market._action_set_digest(listing_id, actions),
        )

    def feature_source_inputs_by_listing(
        self,
        starts: Mapping[str, tuple[UniverseManifest, date]],
        *,
        through: date,
        allow_missing_adjusted: bool = False,
        as_traded: bool = False,
        _connection: duckdb.DuckDBPyConnection | None = None,
    ) -> dict[str, FeatureSourceInputs]:
        """``feature_source_inputs`` of many listings, one read per table, each from its start.

        ``starts`` maps a listing to its manifest and first session. A listing with no bars from
        its start, or no provider mapping, is left out: its own read refuses it by name.
        """
        import pyarrow as pa  # lazy: this query reads and selects Arrow source rows

        market = self._market_data
        for listing_id, (manifest, _start) in starts.items():
            market._assert_manifest_scope(manifest, (listing_id,))
        with market.market_reads(_connection, listings=list(starts)) as (reading, named):
            tables = market._raw_bar_tables(
                reading,
                {listing: start for listing, (_m, start) in starts.items()},
                through=through,
                tables=named,
            )
            providers = _selected_providers(
                reading,
                [listing for listing, table in tables.items() if table.num_rows],
                named["mappings"],
            )
            held = sorted(
                listing for listing, provider in providers.items() if provider is not None
            )
            if not held:
                return {}
            firsts = {
                listing: cast(date, tables[listing].column("session_date")[0].as_py())
                for listing in held
            }
            actions = {
                listing: listing_actions
                for listing, (_provider, listing_actions) in market._provider_actions(
                    reading, held, named
                ).items()
            }
            adjusted = (
                cast(
                    pa.Table,
                    reading.sql(
                        f"""
                        SELECT adjusted.listing_id, adjusted.session_date, adjusted.adjusted_close
                        FROM {named["adjusted"]} AS adjusted
                        JOIN (
                            SELECT unnest(?::VARCHAR[]) AS listing_id,
                                   unnest(?::VARCHAR[]) AS provider,
                                   unnest(?::DATE[]) AS first_session
                        ) AS scope USING (listing_id, provider)
                        WHERE adjusted.session_date BETWEEN ? AND ?
                          AND adjusted.session_date >= scope.first_session
                        ORDER BY adjusted.listing_id, adjusted.session_date
                        """,
                        params=[
                            held,
                            [providers[listing] for listing in held],
                            [firsts[listing] for listing in held],
                            min(firsts.values()),
                            through,
                        ],
                    ).to_arrow_table(),
                )
                if self._resolve_installed_catalog().reads_provider_series
                else None
            )
        connection = _connection or market._connect(read_only=True)
        try:
            raw_hashes = market._raw_evidence_hashes(
                connection,
                {
                    listing: (cast(str, providers[listing]), firsts[listing], through)
                    for listing in held
                },
            )
        finally:
            if _connection is None:
                connection.close()
        closes = {} if adjusted is None else _closes_by_listing(adjusted, held)
        out: dict[str, FeatureSourceInputs] = {}
        for listing in held:
            manifest = starts[listing][0]
            out[listing] = FeatureSourceInputs(
                listing_id=listing,
                bars=tables[listing],
                actions=actions[listing],
                adjusted_close=closes.get(listing),
                daily_price_basis=manifest.profile.daily_price_basis,
                allow_missing_adjusted=allow_missing_adjusted,
                as_traded=as_traded,
                raw_hash=raw_hashes[listing],
                action_hash=market._action_set_digest(listing, actions[listing]),
            )
        return out

    @overload
    def feature_rows(self, *, stream: Literal[False] = False, **selection: Any) -> pa.Table: ...

    @overload
    def feature_rows(
        self, *, stream: Literal[True], **selection: Any
    ) -> Iterator[pa.RecordBatch]: ...

    def feature_rows(
        self, *, stream: bool = False, **selection: Any
    ) -> pa.Table | Iterator[pa.RecordBatch]:
        """The factor rows a workspace reads (`_feature_row_query`), as a table or a bounded
        stream of batches; no column at all where no build wrote any."""
        import pyarrow as pa  # lazy: only an empty read needs a table constructor

        if stream:
            return self._feature_row_batches(**selection)
        with self._feature_row_query(**selection) as relation:
            table = pa.table({}) if relation is None else relation.to_arrow_table()
        if "row_hash" not in table.column_names:
            return table
        return _composed_row_hashes(table, selection["catalog_hash"])

    def _feature_row_batches(self, **selection: Any) -> Iterator[pa.RecordBatch]:
        """Stream the same ordered projection with the look at the lake held for the read."""
        with self._feature_row_query(**selection) as relation:
            if relation is not None:
                with relation.to_arrow_reader(_FEATURE_READ_BATCH_ROWS) as reader:
                    yield from reader

    @contextmanager
    def _feature_row_query(
        self,
        *,
        listing_ids: Sequence[str],
        catalog_hash: str,
        start: date,
        end: date,
        factor_ids: Sequence[str] | None = None,
        include_values: bool = True,
        row_hashes: bool = False,
        cutoffs: bool = False,
        _order_rows: bool = True,
    ) -> Iterator[duckdb.DuckDBPyRelation | None]:
        """The rows of these listings in a span of sessions, `listing_id`, `session_date` and
        `input_digest` first; `row_hashes` adds a row's hash under its `catalog_hash`, `cutoffs`
        the text of its input cutoffs, of one part's rows."""
        catalog_factors = self._feature_factor_ids(catalog_hash)
        factors = tuple(factor_ids) if factor_ids is not None else catalog_factors
        if not factors or not set(factors).issubset(catalog_factors):
            raise ValueError("feature row projection contains an unknown factor")
        with self.values.reading() as rows:
            query = (
                None
                if rows is None
                else rows.relation(
                    catalog_hash,
                    listing_ids,
                    (start, end),
                    factors if include_values else (),
                    row_hash=row_hashes,
                    cutoffs=cutoffs,
                )
            )
            if rows is None or query is None:
                yield None
                return
            ordering = " ORDER BY session_date, listing_id" if _order_rows else ""
            named = f"'{catalog_hash}' AS catalog_hash, " if row_hashes else ""
            yield rows.cursor.sql(f"SELECT {named}* FROM ({query}){ordering}")

    def feature_source_prefix_proof(
        self,
        *,
        listing_ids: Sequence[str],
        catalog_hash: str,
        start: date,
        end: date,
        factor_ids: Sequence[str],
    ) -> str:
        """The proof of one prefix (`feature_source_prefix_proofs`)."""
        return self.feature_source_prefix_proofs(
            listing_ids=listing_ids,
            catalog_hash=catalog_hash,
            start=start,
            ends=(end,),
            factor_ids=factor_ids,
        )[0]

    def feature_source_prefix_proofs(
        self,
        *,
        listing_ids: Sequence[str],
        catalog_hash: str,
        start: date,
        ends: Sequence[date],
        factor_ids: Sequence[str],
    ) -> tuple[str, ...]:
        """Prove which factor rows a scope reads over each prefix of its history.

        Each proof (``FeatureSourcePrefixProofV3``) binds its scope and selection and, for every
        calendar year up to its cutoff, the fold of the digests the scope's choices name there
        (`FeatureValueStore.prefix_folds`). A digest is of what a row was worked out from and one
        value row stands under it, so a restated, added or missing row moves the proof, and no
        value is read for it.

        Args:
            listing_ids: Nonempty unique listing scope, normalized to sorted order.
            catalog_hash: Exact installed computing catalog.
            start: First included session.
            ends: Nonempty requested cutoff sequence; duplicate cutoffs are allowed.
            factor_ids: Nonempty unique stored factor selection, normalized to sorted order.

        Returns:
            Exact source proofs in the requested cutoff order.

        Raises:
            ValueError: The request or selected catalog factors are invalid.
        """
        scope, factors, cutoffs = tuple(listing_ids), tuple(factor_ids), tuple(ends)
        if (
            not scope
            or not factors
            or not cutoffs
            or any(not isinstance(value, str) or not value for value in (*scope, *factors))
            or len(set(scope)) != len(scope)
            or len(set(factors)) != len(factors)
            or any(start > end for end in cutoffs)
        ):
            raise ValueError("feature.source_prefix_request_invalid")
        scope, factors = tuple(sorted(scope)), tuple(sorted(factors))
        if not set(factors) <= set(self._feature_factor_ids(catalog_hash)):
            raise ValueError("feature row projection contains an unknown factor")
        folds = self.values.prefix_folds(catalog_hash, scope, start, cutoffs)
        return tuple(
            _canonical_hash(
                {
                    "kind": "FeatureSourcePrefixProofV3",
                    "listing_ids": scope,
                    "catalog_hash": catalog_hash,
                    "start": start,
                    "end": end,
                    "factor_ids": factors,
                    "closed_years": [
                        [year, folds[date(year, 12, 31)]] for year in range(start.year, end.year)
                    ],
                    "open_year": folds[end],
                }
            )
            for end in cutoffs
        )

    def feature_sessions(
        self, *, listing_ids: Sequence[str], catalog_hash: str, start: date, end: date
    ) -> list[date]:
        """Return the bounded panel schedule without loading a feature matrix."""
        with self.values.reading() as rows:
            query = None if rows is None else rows.relation(catalog_hash, listing_ids, (start, end))
            if rows is None or query is None:
                return []
            found = rows.cursor.sql(
                f"SELECT DISTINCT session_date FROM ({query}) ORDER BY session_date"
            ).fetchnumpy()
        return [day.item() for day in found["session_date"].astype("datetime64[D]")]

    def panel_source_state_hash(
        self,
        *,
        listing_ids: Sequence[str],
        catalog_hash: str,
        as_of_session: date,
        allow_missing_market_observations: bool = False,
    ) -> str:
        """Hash current base rows and, when admitted, confirmed source absences.

        Missing Feature computation is never evidence of missing market data.
        Only the current partial-coverage policy may carry an absent raw bar as
        an absent Feature row; its kernel still enforces the nominal coverage
        denominator. A recovered source changes this commitment before reuse.
        """
        if not listing_ids:
            raise ValueError("panel source state requires active listings")
        held = self.feature_rows(
            listing_ids=listing_ids,
            catalog_hash=catalog_hash,
            start=as_of_session,
            end=as_of_session,
            include_values=False,
            row_hashes=True,
        )
        rows: list[tuple[str, str | None]] = []
        if held.num_rows:
            named = (
                held[name].to_numpy(zero_copy_only=False) for name in ("listing_id", "row_hash")
            )
            rows = sorted(zip(*named, strict=True))
        missing = tuple(sorted(set(listing_ids) - {listing for listing, _ in rows}))
        if missing and allow_missing_market_observations:
            with self._market_data.market_reads(listings=missing) as (reading, tables):
                has_source = reading.execute(
                    f"""
                    SELECT DISTINCT listing_id FROM {tables["bars"]}
                    WHERE session_date = ? AND listing_id IN (SELECT unnest(?))
                    """,
                    [as_of_session, missing],
                ).fetchall()
            if has_source:
                raise ValueError("feature.panel_member_row_not_materialized")
            rows = sorted([*rows, *((listing_id, None) for listing_id in missing)])
        if len(rows) != len(set(listing_ids)):
            raise ValueError("panel source state is missing an active as-of feature row")
        return _canonical_hash(
            {
                "catalog_hash": catalog_hash,
                "as_of_session": as_of_session.isoformat(),
                "rows": [
                    (str(row[0]), str(row[1]) if row[1] is not None else None) for row in rows
                ],
            }
        )

    def upsert_market_reference(
        self,
        *,
        reference_id: str,
        listing_id: str,
        provider: str,
        symbol: str,
        revision_hash: str,
        action_audit_receipt_hash: str | None,
        latest_session: date | None,
        observed_at: datetime,
    ) -> None:
        """Keep what an update read of the market reference; the newest reading is in use."""
        reading = {
            "reference_id": reference_id,
            "listing_id": listing_id,
            "provider": provider,
            "symbol": symbol,
            "revision_hash": revision_hash,
            "action_audit_receipt_hash": action_audit_receipt_hash,
            "latest_session": latest_session,
            "updated_at": observed_at,
        }
        with self._market_data.writing():
            connection = self._connect()
            try:
                own_records.record(connection, own_records.REFERENCE, [reading])
            finally:
                connection.close()

    def market_reference(self, reference_id: str = "SPY") -> dict[str, object] | None:
        """Return the current market reference record, if present."""
        connection = self._connect(read_only=True)
        try:
            with own_records.placed(
                connection, self.path, own_records.REFERENCE, "reference_id = ?", [reference_id]
            ) as readings:
                result = connection.execute(f"SELECT * FROM {readings}")
                row = storage.first(result)
                if row is None:
                    return None
                return dict(zip((item[0] for item in result.description), row, strict=True))
        finally:
            connection.close()

    def verified_market_reference(
        self,
        manifest: UniverseManifest,
        *,
        reference_id: str,
        requested_as_of: date,
        listing_id: str | None = None,
    ) -> dict[str, object] | None:
        """Read back an already-published market reference without a TTL fetch.

        ``reusable_action_audit_receipt`` answers an acquisition-budget question:
        whether a recent receipt can suppress a new provider audit.  A published
        market reference is different authority.  It remains reusable after the
        audit TTL expires provided its referenced receipt and every current input
        still verify.  This method therefore recomputes the receipt evidence,
        diagnostics, and reference revision rather than treating age as drift.
        """
        import numpy as np  # lazy: only audit verification compares market columns

        if listing_id is None:
            if len(manifest.listings) != 1:
                raise ValueError("market-reference verification requires one listing")
            listing_id = manifest.listings[0].listing_id
        elif not any(item.listing_id == listing_id for item in manifest.listings):
            raise ValueError("market-reference listing is outside its manifest")
        connection = self._market_data._connect(read_only=True)
        try:
            with own_records.placed(
                connection, self.path, own_records.REFERENCE, "reference_id = ?", [reference_id]
            ) as readings:
                result = connection.execute(
                    f"""
                    SELECT reference.reference_id, reference.listing_id, reference.provider,
                           reference.symbol, reference.revision_hash,
                           reference.action_audit_receipt_hash,
                           reference.latest_session, reference.updated_at
                    FROM {readings} AS reference
                    """
                )
                row = storage.first(result)
            if row is None or row[5] is None:
                return None
            current = dict(
                zip(
                    (
                        "reference_id",
                        "listing_id",
                        "provider",
                        "symbol",
                        "revision_hash",
                        "action_audit_receipt_hash",
                        "latest_session",
                        "updated_at",
                    ),
                    row,
                    strict=True,
                )
            )
            named = self._market_data.audits.named([str(current["action_audit_receipt_hash"])])
            if not named:
                return None
            receipt = named[0]
            provider = str(current["provider"])
            if (
                str(current["listing_id"]) != listing_id
                or current["latest_session"] != requested_as_of
                or receipt.listing_id != listing_id
                or receipt.provider != provider
                or receipt.manifest_revision != manifest.revision_sha256
                or receipt.requested_as_of != requested_as_of
                or receipt.history_end < requested_as_of
                or receipt.diagnostic_policy_hash != ADJUSTED_CLOSE_DIAGNOSTIC_POLICY_HASH
                or receipt.provider_adjusted_close_evidence_hash is None
                or receipt.max_adjusted_close_difference_bps is None
                or receipt.adjusted_close_mismatch_count is None
            ):
                return None
            receipt_payload = {
                key: value for key, value in receipt.__dict__.items() if key != "receipt_hash"
            }
            if _canonical_hash(receipt_payload) != receipt.receipt_hash:
                return None
            if receipt.mapping_revision != self._market_data._mapping_revision(
                connection,
                listing_id=listing_id,
                provider=provider,
                as_of_session=requested_as_of,
            ):
                return None
            if receipt.raw_evidence_hash != self._market_data._raw_evidence_hash(
                connection,
                listing_id=listing_id,
                provider=provider,
                history_start=receipt.history_start,
                history_end=receipt.history_end,
            ):
                return None
            actions = self._market_data._current_actions(connection, listing_id, provider)
            if receipt.action_set_hash != self._market_data._action_set_digest(
                listing_id, actions
            ) or receipt.action_evidence_hash != self._market_data._action_evidence_hash(
                connection, listing_id=listing_id, provider=provider
            ):
                return None
            bars: pa.Table = connection.sql(
                """
                SELECT session_date, close FROM raw_daily_bar_current
                WHERE listing_id = ? AND provider = ? AND session_date BETWEEN ? AND ?
                ORDER BY session_date
                """,
                params=[listing_id, provider, receipt.history_start, receipt.history_end],
            ).to_arrow_table()
            sessions = bars.column("session_date").to_numpy()
            adjusted: pa.Table = connection.sql(
                """
                SELECT session_date, adjusted_close
                FROM provider_adjusted_close_current
                WHERE listing_id = ? AND provider = ? AND session_date BETWEEN ? AND ?
                ORDER BY session_date
                """,
                params=[listing_id, provider, receipt.history_start, receipt.history_end],
            ).to_arrow_table()
            adjusted_days = adjusted["session_date"].combine_chunks()
            adjusted_values = adjusted["adjusted_close"].combine_chunks()
            adjusted_sessions = adjusted_days.to_numpy(zero_copy_only=False)
            if (
                not bars.num_rows
                or not np.array_equal(np.unique(sessions), np.unique(adjusted_sessions))
                or self._market_data._adjusted_evidence_column_digest(
                    listing_id,
                    provider,
                    receipt.history_start,
                    receipt.history_end,
                    adjusted_days,
                    adjusted_values,
                )
                != receipt.provider_adjusted_close_evidence_hash
            ):
                return None
            scoped_actions = tuple(
                item
                for item in actions
                if receipt.history_start <= item.effective_date <= receipt.history_end
            )
            _, compared_sessions, _, _, differences = adjusted_ratio_from_columns(
                sessions,
                bars.column("close").to_numpy(),
                scoped_actions,
                adjusted_sessions,
                adjusted_values.to_numpy(),
                daily_price_basis=manifest.profile.daily_price_basis,
            )
            mismatches = compared_sessions[differences > 5.0]
            if (
                receipt.max_adjusted_close_difference_bps != max(differences.tolist(), default=0.0)
                or receipt.adjusted_close_mismatch_count != len(mismatches)
                or receipt.first_adjusted_close_mismatch_session
                != (mismatches[0].item() if len(mismatches) else None)
            ):
                return None
            all_rows = connection.execute(
                """
                SELECT session_date, close FROM raw_daily_bar_current
                WHERE listing_id = ? AND provider = ? AND session_date <= ?
                ORDER BY session_date
                """,
                [listing_id, provider, requested_as_of],
            ).fetchall()
            if not all_rows or all_rows[-1][0] != requested_as_of:
                return None
            revision = _canonical_hash(
                {
                    "reference": reference_id,
                    "raw_sessions": [
                        (session.isoformat(), float(close)) for session, close in all_rows
                    ],
                    "action_receipt": receipt.receipt_hash,
                }
            )
            return current if revision == current["revision_hash"] else None
        finally:
            connection.close()

    def save_sector_progress(
        self,
        *,
        manifest_revision: str,
        status: str,
        retry_after_at: datetime | None,
        failure_code: str | None,
        observed_at: datetime,
    ) -> None:
        """Tell how a refresh of a list's sectors was put off or stopped, with why."""
        retry_us = None if retry_after_at is None else sector_readings.us(retry_after_at)
        sector_readings.defer(
            self.path,
            manifest_revision,
            {"status": status, "failure_code": failure_code, "retry_us": retry_us},
            sector_readings.us(observed_at),
        )

    def sector_progress(self, manifest_revision: str) -> dict[str, object] | None:
        """How the newest refresh of a list's sectors stands."""
        return sector_readings.progress(self.path, manifest_revision)

    def stage_sector_observations(
        self,
        *,
        manifest_revision: str,
        observations: Sequence[Mapping[str, object]],
        observed_at: datetime,
    ) -> None:
        """Keep the answers a stopped refresh got, so the next one asks for the others alone."""
        if observations:
            names = (*sector_readings.Taken._fields[:6], "listing_id")
            sector_readings.wait(
                self.path,
                manifest_revision,
                [
                    {name: item.get(name) for name in names}
                    | {"retrieved_at": _retrieved_at(item, observed_at)}
                    for item in observations
                ],
            )

    def staged_sector_observations(self, manifest_revision: str) -> list[dict[str, object]]:
        """The answers that wait for a list, by listing identifier, each with its own time."""
        return [*sector_readings.waiting(self.path, manifest_revision).values()]

    def reusable_current_sector_observations(
        self,
        manifest: UniverseManifest,
        *,
        observed_at: datetime,
        every_days: int = _SECTOR_OBSERVATION_MAX_AGE_DAYS,
    ) -> list[dict[str, object]]:
        """Read the Sector evidence that can be carried into a refresh."""
        recorded, _ = self._sector_refresh_inputs(
            manifest, observed_at=observed_at, every_days=every_days
        )
        return recorded

    def _sector_refresh_inputs(
        self,
        manifest: UniverseManifest,
        *,
        observed_at: datetime,
        every_days: int = _SECTOR_OBSERVATION_MAX_AGE_DAYS,
    ) -> tuple[list[dict[str, object]], bool]:
        """Read fresh answers and whether any listing needs a fetch or an activation.

        Of the answer in use, one that waits and one another workspace of this computer was given
        since, the newest is carried; at the same time of retrieval the one in use.
        """
        if every_days < 1:
            raise ValueError("sector reuse interval must be positive")
        symbols = {item.listing_id: item.provider_symbol for item in manifest.listings}
        cutoff = _utc_aware(observed_at) - timedelta(days=every_days)
        in_use = {
            listing: one.observation(listing) | {"retrieved_at": one.retrieved_at}
            for listing, one in sector_readings.taken(self.path, symbols).items()
        }
        waiting = sector_readings.waiting(self.path)
        recorded, activation = list[dict[str, object]](), False
        for listing, symbol in sorted(symbols.items()):
            fresh = [
                (one, one is not in_use.get(listing))
                for one in (in_use.get(listing), waiting.get(listing))
                if one is not None
                and (one["provider"], one["provider_symbol"]) == (manifest.profile.provider, symbol)
                and one["retrieved_at"] > cutoff
            ]
            if fresh:
                one, new = max(fresh, key=lambda two: (two[0]["retrieved_at"], not two[1]))
                recorded.append(one)
                activation |= new
        return recorded, len(recorded) < len(symbols) or activation

    def clear_sector_staging(self, manifest_revision: str) -> None:
        """Say that no answer of this list waits any more, after its membership moved on."""
        if sector_readings.waiting(self.path, manifest_revision):
            sector_readings.wait(self.path, manifest_revision, ())

    def activate_sector_revision(
        self,
        *,
        manifest: UniverseManifest,
        observations: Sequence[Mapping[str, object]],
        observed_at: datetime,
    ) -> tuple[str, bool, str, date | None]:
        """Take a complete set of sectors into use for a list: what is new in it is written to the
        machine's catalog, then one event names what the list took.

        An observation that carries its own ``retrieved_at`` keeps it; the others were
        retrieved at ``observed_at``.

        A listing whose Sector changed is recorded as a reclassification in force from the
        session its update observed it, never on a session the active Panel published;
        with no Panel published yet the new classification is the backfill. What another
        workspace of this computer was told before stays in force up to that session.

        Returns:
            The revision, whether a listing's payload changed, the store receipt and the
            effective session of this revision's reclassifications (None when it has none).
        """
        from ...market_data_ops.sources.sector_forward import (  # lazy: not at start
            sector_effective_session,
        )

        given = {str(item["listing_id"]): item for item in observations}
        if given.keys() != {item.listing_id for item in manifest.listings}:
            raise ValueError("sector revision must be complete for the active manifest")
        answers = {
            listing: company_sectors.Answer(
                listing,
                str(item["sector_name"]),
                str(item["sector_key"]) if item.get("sector_key") else None,
                str(item["provider_symbol"]),
                str(item["payload_hash"]),
                str(item["evidence_hash"]),
            )
            for listing, item in sorted(given.items())
        }
        provider = manifest.profile.provider
        evidence = _sector_evidence(
            manifest, {listing: (provider, one) for listing, one in answers.items()}
        )
        prior = sector_readings.taken(self.path, answers)
        changed = bool(prior) and any(
            listing not in prior or prior[listing].payload_hash != one.payload_hash
            for listing, one in answers.items()
        )
        reclassified = {
            listing for listing, one in prior.items() if one.sector_name != answers[listing].sector
        }
        published = self._published_session(manifest) if reclassified else None
        effective = None
        if published is not None:
            effective = sector_effective_session(
                _utc_aware(observed_at), first_unpublished=published + timedelta(days=1)
            )
        from_session = {} if effective is None else dict.fromkeys(reclassified, effective)
        if unseen := answers.keys() - prior.keys():
            today = sector_effective_session(_utc_aware(observed_at), first_unpublished=date.min)
            from_session |= dict.fromkeys(unseen, today)
        if changed:
            self._require_sector_rebuild(
                manifest, next(iter(prior.values())).sector_revision, evidence, observed_at
            )
        said_at = _utc_aware(observed_at)
        named = company_sectors.tell(
            self.path, provider, [*answers.values()], said_at=said_at, from_session=from_session
        )
        self._take_sectors(
            manifest,
            evidence,
            {
                listing: sector_readings.Named(
                    *named[listing], sector_readings.us(_retrieved_at(item, observed_at))
                )
                for listing, item in given.items()
            },
            read_us=sector_readings.us(said_at),
            occurred_us=sector_readings.us(said_at),
        )
        return evidence.sector_revision, changed, evidence.receipt_hash, effective

    def _take_sectors(
        self,
        manifest: UniverseManifest,
        evidence: BindableSectorEvidence,
        named: Mapping[str, sector_readings.Named],
        *,
        read_us: int,
        occurred_us: int,
    ) -> None:
        sector_readings.take(
            self.path,
            manifest.revision_sha256,
            {
                "sector_revision": evidence.sector_revision,
                "receipt_hash": evidence.receipt_hash,
                "read_us": read_us,
            },
            named,
            occurred_us,
        )

    def _published_session(self, manifest: UniverseManifest) -> date | None:
        """The last session the active Panel published."""
        in_use = world_reads.panels(self.database.path).in_use(manifest.profile.market_profile_id)
        return _as_day((in_use or {}).get("as_of_session"))

    def _require_sector_rebuild(
        self,
        manifest: UniverseManifest,
        prior_revision: str,
        evidence: BindableSectorEvidence,
        observed_at: datetime,
    ) -> None:
        key = [manifest.revision_sha256, prior_revision, evidence.sector_revision]
        connection = self._connect()
        try:
            connection.execute(
                """
                INSERT INTO sector_panel_rebuild_requirement VALUES (?, ?, ?, ?, 'REQUIRED', ?)
                ON CONFLICT DO NOTHING
                """,
                [_canonical_hash(key), *key, _utc_naive(observed_at)],
            )
        finally:
            connection.close()

    def bindable_sector_evidence(self, manifest: UniverseManifest) -> BindableSectorEvidence | None:
        """Return exactly what a rebinding would carry over, without mutating.

        The closure ledger must publish a derived sector map *before* the
        rebinding activates its revision, and it can only do that honestly from
        the same answers under the same construction.
        """
        expected = {item.listing_id: item.provider_symbol for item in manifest.listings}
        held = sector_readings.taken(self.path, expected)
        if len(held) != len(expected) or any(
            (one.provider, one.provider_symbol) != (manifest.profile.provider, expected[listing])
            or not one.sector_name.strip()
            for listing, one in held.items()
        ):
            return None
        return _sector_evidence(
            manifest,
            {
                listing: (
                    one.provider,
                    company_sectors.Answer(
                        listing,
                        *(one.sector_name, one.sector_key, one.provider_symbol),
                        *(one.payload_hash, one.evidence_hash),
                    ),
                )
                for listing, one in held.items()
            },
            max(one.retrieved_at for one in held.values()),
        )

    def bind_current_sector_evidence_to_manifest(
        self,
        manifest: UniverseManifest,
        observed_at: datetime,
    ) -> tuple[str, str] | None:
        """Bind unchanged current-sector evidence to one derived manifest.

        A quality-governance child changes membership authority, not the
        provider observation time. Taking the same answers again therefore
        preserves every ``retrieved_at`` value and the moment they are read at,
        writes nothing to the catalog and never resets the sector freshness clock. The list takes
        them at ``observed_at``, its update's hour, as all else that update decides.

        The revision it activates is bound to manifest identity, so the closure
        ledger needs a sector map for it. Reach this through
        ``SectorRevisionMapActivationCoordinator.bind_to_manifest`` rather than
        directly, or the ledger will hold no map for the activated revision.
        """
        evidence = self.bindable_sector_evidence(manifest)
        if evidence is None:
            return None
        held = sector_readings.taken(self.path, [one.listing_id for one in manifest.listings])
        progress = self.sector_progress(manifest.revision_sha256)
        if {one.sector_revision for one in held.values()} != {evidence.sector_revision} or (
            progress is None or progress["status"] != "COMPLETED"
        ):
            self._take_sectors(
                manifest,
                evidence,
                {listing: one.named for listing, one in held.items()},
                read_us=max(one.read_us for one in held.values()),
                occurred_us=sector_readings.us(_utc_aware(observed_at)),
            )
        return evidence.sector_revision, evidence.receipt_hash

    def current_sector_revision(
        self, manifest: UniverseManifest
    ) -> tuple[str, dict[str, str]] | None:
        """Return a complete current sector revision and its listing map."""
        state = self.current_sector_state(manifest)
        if state is None:
            return None
        return state.sector_revision, state.sector_by_listing_id

    def current_sector_state(self, manifest: UniverseManifest) -> SectorReferenceState | None:
        """Return sector state only when every manifest listing shares one revision."""
        held = sector_readings.taken(self.path, [one.listing_id for one in manifest.listings])
        if len(held) != len(manifest.listings):
            return None
        revisions = {one.sector_revision for one in held.values()}
        if len(revisions) != 1:
            return None
        sectors = {listing: one.sector_name for listing, one in held.items()}
        return SectorReferenceState(
            sector_revision=revisions.pop(),
            sector_by_listing_id=sectors,
            sector_observed_at=max(one.retrieved_at for one in held.values()),
            sector_distribution=dict(sorted(Counter(sectors.values()).items())),
        )

    def sector_history(
        self, manifest: UniverseManifest, *, listing_ids: Sequence[str] = ()
    ) -> SectorHistory | None:
        """The Sector each session reads, for a manifest's members and these listings.

        Args:
            manifest: The manifest whose current classification the history ends at.
            listing_ids: Listings outside the manifest (a Panel axis's former members).

        Returns:
            The history, or None when the manifest has no complete current classification.
        """
        state = self.current_sector_state(manifest)
        if state is None:
            return None
        members = sector_readings.taken(self.path, state.sector_by_listing_id)
        read_us = max(one.read_us for one in members.values())
        names = tuple(dict.fromkeys((*state.sector_by_listing_id, *listing_ids)))
        read = company_sectors.at(self.path, names, [read_us])[read_us]
        return SectorHistory(
            current_revision=state.sector_revision,
            current=read.current,
            reclassifications=tuple(read.changes),
        )

    def sector_classifications(self, listing_ids: Sequence[str]) -> dict[str, str]:
        """Return the current sector of listings outside the manifest's own state.

        A Panel's calculation axis holds every listing that is a member of
        some session of its history, and a listing that has left the manifest
        keeps its last observed classification here: the current
        classification applied across history, exactly as for a member. An
        axis listing with no answer, or with answers from more than one provider,
        is reported absent and the caller refuses rather than guesses.
        """
        latest = world_reads.LATEST
        found = company_sectors.at(self.path, listing_ids, [latest])[latest].current
        return dict(sorted(found.items()))

    def sector_revision_refresh_due(
        self,
        manifest: UniverseManifest,
        *,
        observed_at: datetime,
        every_days: int = _SECTOR_OBSERVATION_MAX_AGE_DAYS,
    ) -> bool:
        """Return whether a manifest needs Sector answers or a staged activation."""
        _, due = self._sector_refresh_inputs(
            manifest, observed_at=observed_at, every_days=every_days
        )
        return due


def _actor(receipt: object) -> object:
    """Who gave a resolution receipt, `HUMAN` or `HOST_FALLBACK`; None where there is none."""
    submission = receipt.get("actor_submission") if isinstance(receipt, Mapping) else None
    return submission.get("actor_kind") if isinstance(submission, Mapping) else None


def _retrieved_at(observation: Mapping[str, object], observed_at: datetime) -> datetime:
    """When a Sector observation was retrieved: its own time, else the caller's now."""
    own = observation.get("retrieved_at")
    return own if isinstance(own, datetime) else observed_at


def _as_day(text: str | None) -> date | None:
    return None if text is None else date.fromisoformat(text)


def _sector_evidence(
    manifest: UniverseManifest,
    answers: Mapping[str, tuple[str, company_sectors.Answer]],
    source_observed_at: datetime | None = None,
) -> BindableSectorEvidence:
    """What a list takes when it takes these answers, each with its source: the revision and the
    receipt that name them, over the same words as every release before."""
    records = tuple(
        {
            "listing_id": listing,
            "provider": source,
            "provider_symbol": one.source_symbol,
            "sector_name": one.sector,
            "sector_key": one.sector_key,
            "payload_hash": one.payload_hash,
            "evidence_hash": one.evidence_hash,
        }
        for listing, (source, one) in sorted(answers.items())
    )
    revision = sector_revision_hash(
        manifest_revision=manifest.revision_sha256, observations=records
    )
    receipt = {"manifest": manifest.revision_sha256, "sector_revision": revision}
    return BindableSectorEvidence(
        observations=records,
        sector_revision=revision,
        receipt_hash=_canonical_hash({**receipt, "items": len(records)}),
        source_observed_at=source_observed_at or datetime.min.replace(tzinfo=UTC),
    )


_PANEL_MADE_FROM: Final = (
    *("manifest_revision", "sector_revision", "catalog_hash", "spy_revision", "policy_hash"),
)
_PANEL_PROVED_BY: Final = (
    *("materialization_receipt_hash", "admission_summary_hash", "temporal_risk_hash"),
    *("temporal_identity_hash", "source_state_hash"),
)


class PanelStateRepository(WorkspaceRepository):
    """Own panel snapshots, activation, and input-quality state."""

    def __init__(
        self,
        workspace: Path | WorkspaceDatabase,
        *,
        market_data: MarketDataRepository | None = None,
    ) -> None:
        """Initialize Panel storage with its market-data repository."""
        super().__init__(workspace)
        self._market_data = market_data or MarketDataRepository(self.database)

    @property
    def _panels(self) -> Panels:
        """The workspace's Panels on the log; for a research input's copy, as it knew them."""
        return world_reads.panels(self._market_data.path)

    def active_feature_panel(self, market_profile_id: str) -> dict[str, object] | None:
        """Return the active Feature Panel binding for a market profile."""
        told = self._panels.in_use(market_profile_id)
        if told is None:
            return None
        binding = told.get("panel_binding_hash")
        return {
            "market_profile_id": market_profile_id,
            **{name: str(told[name]) for name in _PANEL_MADE_FROM},
            "panel_hash": told.get("panel_hash", binding),
            "panel_binding_hash": binding,
            "panel_content_hash": told.get("panel_content_hash"),
            "history_start": _as_day(told.get("history_start")),
            "as_of_session": _as_day(told.get("as_of_session")),
            **{name: told.get(name) for name in _PANEL_PROVED_BY},
            "knowledge_cutoff_at": panel_moment(told.get("knowledge_cutoff_us")),
            "activated_at": panel_moment(told["activated_us"]),
        }

    def record_panel_materialization(
        self,
        *,
        receipt_hash: str,
        market_profile_id: str,
        manifest_revision: str,
        sector_revision: str,
        catalog_hash: str,
        spy_revision: str,
        policy_hash: str,
        panel_binding_hash: str,
        content: PanelContentIdentity,
        availability: pa.Table,
        admission_summary: Mapping[str, object],
        temporal_risk: Mapping[str, object],
        source_state_hash: str,
        temporal_identity_hash: str,
        knowledge_cutoff_at: datetime,
        observed_at: datetime,
    ) -> None:
        """Admit what the build measured of the Panel's factors, `availability`, in the commit that
        names the Panel: what it was made from and what proves it."""
        panels = self._panels
        named = panels.named(
            receipt_hash,
            {
                "market_profile": market_profile_id,
                "manifest_revision": manifest_revision,
                "sector_revision": sector_revision,
                "catalog_hash": catalog_hash,
                "spy_revision": spy_revision,
                "policy_hash": policy_hash,
                "panel_binding_hash": panel_binding_hash,
                "panel_content_hash": content.panel_content_hash,
                "history_start": content.history_start,
                "as_of_session": content.as_of_session,
                "row_count": content.row_count,
                "availability_count": content.availability_count,
                "admission": json.loads(json.dumps(admission_summary, default=str)),
                "temporal_risk": json.loads(json.dumps(temporal_risk, default=str)),
                "source_state_hash": source_state_hash,
                "temporal_identity_hash": temporal_identity_hash,
                "knowledge_cutoff_at": knowledge_cutoff_at,
            },
            began=observed_at,
        )
        panel_availability.keep(str(panels.workspace_id), availability, observed_at, named=named)

    def panel_availability_rows(
        self,
        *,
        catalogs: Sequence[str],
        policy_hash: str,
        start: date,
        end: date,
        cross_sections: Sequence[PanelCrossSectionRange],
    ) -> pa.Table:
        """What was measured of a Panel's factors on its sessions.

        ``cross_sections`` names, per range of sessions, the cross-section identity the Panel holds
        there. The first of ``catalogs`` is the Panel's own; the others are those it only adds
        columns to, whose rows it reads where it has none.
        """
        return panel_availability.standing(
            self._panels.workspace_id,
            catalogs=catalogs,
            policy_hash=policy_hash,
            cross_sections=cross_sections,
            start=start,
            end=end,
        )

    def register_feature_panel_snapshot(
        self,
        *,
        snapshot_hash: str,
        panel_binding_hash: str,
        panel_content_hash: str,
        manifest_uri: str,
        metadata_hash: str,
        history_start: date,
        as_of_session: date,
        knowledge_cutoff_at: datetime,
        temporal_identity_hash: str,
        active_listing_count: int,
        chunk_count: int,
        observed_at: datetime,
    ) -> None:
        """Register an available Feature Panel snapshot by content hash.

        Every other snapshot is judged against the Panels in use in the same unit, not at the next
        workspace open: what the reader admits by says what stands. A snapshot under yesterday's
        binding is no current one once today's is registered; its bytes and manifest stay readable
        to closure, recovery and retention, which never consult lifecycle for that.
        """
        panels = self._panels
        with panels.telling() as telling:
            telling.publish(
                snapshot_hash,
                {
                    "panel_binding_hash": panel_binding_hash,
                    "panel_content_hash": panel_content_hash,
                    "manifest_uri": manifest_uri,
                    "metadata_hash": metadata_hash,
                    "history_start": history_start,
                    "as_of_session": as_of_session,
                    "knowledge_cutoff_at": knowledge_cutoff_at,
                    "temporal_identity_hash": temporal_identity_hash,
                    "active_listing_count": active_listing_count,
                    "chunk_count": chunk_count,
                },
                observed_at,
            )
        self._tell_readiness(
            WorkspaceReadinessRepository.research_ready_for_snapshot,
            panels,
            snapshot_hash,
            observed_at,
        )

    def _tell_readiness(
        self,
        moves: Callable[..., None],
        panels: Panels,
        snapshot_hash: str,
        observed_at: datetime,
    ) -> None:
        """Move the readiness of the markets whose Panel in use this snapshot is of, where it
        stands as `moves` says: to be read, or not any more."""
        serves = moves is WorkspaceReadinessRepository.research_ready_for_snapshot
        markets = panels.served_by(snapshot_hash, to_be_read=serves)
        if not markets:
            return
        connection = self._connect()
        try:
            for market in markets:
                moves(connection, market_profile_id=market, observed_at=observed_at)
        finally:
            connection.close()

    def feature_panel_snapshot_for_active(self, market_profile_id: str) -> dict[str, object] | None:
        """Resolve the immutable snapshot that exactly matches the active panel."""
        panels = self._panels
        told = panels.in_use(market_profile_id)
        found = None if told is None else panels.of_the_one_in_use(told)
        if told is None or found is None:
            return None
        return {
            **{name: found[name] for name in ("snapshot_hash", "manifest_uri", "metadata_hash")},
            "panel_content_hash": found["panel_content_hash"],
            "as_of_session": _as_day(found["as_of_session"]),
            "knowledge_cutoff_at": panel_moment(found["knowledge_cutoff_us"]),
            "temporal_identity_hash": found["temporal_identity_hash"],
            **{name: str(told[name]) for name in _PANEL_MADE_FROM},
            "panel_binding_hash": told["panel_binding_hash"],
            "temporal_risk_hash": told.get("temporal_risk_hash"),
        }

    def supersede_unbound_feature_panel_snapshots(self, *, observed_at: datetime) -> None:
        """Supersede every ACTIVE snapshot no active binding names: Feature's one rule.

        Args:
            observed_at: When the rule ran, recorded with each snapshot it moves.
        """
        with self._panels.telling() as telling:
            telling.retire_unused(observed_at)

    def feature_panel_snapshot_lifecycles(self) -> tuple[dict[str, object], ...]:
        """How every published snapshot stands, by its hash."""
        return lifecycles(self._panels.snapshots())

    def set_feature_panel_snapshot_lifecycle(
        self,
        *,
        snapshot_hash: str,
        lifecycle: str,
        reason: str,
        observed_at: datetime,
    ) -> None:
        """Retire or quarantine one registered snapshot; reactivation is publication-owned."""

        if lifecycle not in {"SUPERSEDED", "QUARANTINED"}:
            raise ValueError("snapshot lifecycle maintenance cannot activate a snapshot")
        if not reason.strip():
            raise ValueError("snapshot lifecycle maintenance requires a reason")
        panels = self._panels
        with panels.telling() as telling:
            telling.move(snapshot_hash, lifecycle, reason, observed_at)
        self._tell_readiness(
            WorkspaceReadinessRepository.blocked_by_inactive_snapshot,
            panels,
            snapshot_hash,
            observed_at,
        )

    def feature_input_quality_disclosure(
        self, *, result_manifest_revision: str
    ) -> dict[str, object]:
        """Return a safe quality-universe disclosure for a panel snapshot."""
        found = world_reads.decisions(self._market_data.path).admissions(
            manifest_revision=result_manifest_revision
        )
        read = [(one, json.loads(one.document)) for one in found]
        # One revision can hold admissions of two scopes: a Sector-only
        # exclusion derives the revision, and the Gateway's full-quality
        # admission re-satisfies it as the same manifest (the obligations
        # already name the Gateway's policy). A full-quality admission is
        # what qualifies the revision, whichever was recorded last.
        whole = [
            item for item in read if item[1].get("evidence_scope", "FULL_QUALITY") == "FULL_QUALITY"
        ]
        if read:
            admission, payload = (whole or read)[0]
            return {
                "gateway_qualified": bool(whole),
                "quality_admission_hash": admission.admission_hash,
                "candidate_listing_count": admission.admitted + admission.set_aside,
                "admitted_listing_count": admission.admitted,
                "quality_exclusion_count": admission.set_aside,
                "quarantine_reason_counts": dict(
                    sorted(payload.get("quarantine_reason_counts", {}).items())
                ),
                "caveated_listing_count": len(payload.get("caveat_receipts", [])),
                "caveat_receipts": payload.get("caveat_receipts", []),
            }
        connection = self._connect(read_only=True)
        try:
            count_row = storage.first(
                connection.execute(
                    """
                SELECT listing_count FROM universe_manifest WHERE revision_sha256 = ?
                ORDER BY as_of_date DESC LIMIT 1
                """,
                    [result_manifest_revision],
                )
            )
        finally:
            connection.close()
        admitted_count = int(count_row[0]) if count_row is not None else 0
        return {
            "gateway_qualified": False,
            "quality_admission_hash": None,
            "candidate_listing_count": admitted_count,
            "admitted_listing_count": admitted_count,
            "quality_exclusion_count": 0,
            "quarantine_reason_counts": {},
        }

    def _lineage_admissions(
        self,
        *,
        candidate_revision: str | None,
        result_revision: str,
        as_of_session: date,
        recorded_at: datetime | None = None,
    ) -> list[tuple[str, dict[str, object]]]:
        """Read the verified admissions deriving ``result_revision`` at a session.

        They are reached through the gateway's own chain of admissions from
        ``candidate_revision``; a stored admission whose identity does not verify is refused.
        """
        verified = []
        for one in world_reads.decisions(self._market_data.path).admissions(
            manifest_revision=result_revision,
            candidate_revision=candidate_revision,
            market_session=as_of_session.isoformat(),
        ):
            if recorded_at is not None and one.created_us != _us(recorded_at):
                continue
            payload = json.loads(one.document)
            actual = payload.pop("admission_hash")
            if actual != one.admission_hash or _canonical_hash(payload) != one.admission_hash:
                raise ValueError("feature.baseline_admission_identity_mismatch")
            verified.append((one.admission_hash, payload))
        return verified

    def deriving_admission(
        self, *, candidate_revision: str, result_revision: str, as_of_session: date
    ) -> str | None:
        """Read the gateway's admission deriving ``result_revision`` from ``candidate_revision``.

        Returns:
            Its verified hash at the session, or None when the gateway's own chain of
            admissions does not link the two revisions.
        """
        found = self._lineage_admissions(
            candidate_revision=candidate_revision,
            result_revision=result_revision,
            as_of_session=as_of_session,
        )
        return min(admission for admission, _ in found) if found else None

    def admits_feature_candidate_subset(
        self,
        *,
        candidate_revision: str,
        result_revision: str,
        as_of_session: date,
        qualification_hash: str | None = None,
        allow_sector_preparation: bool = False,
    ) -> bool:
        """Read a dated candidate admission; Sector proof permits preparation only."""
        for _expected, payload in self._lineage_admissions(
            candidate_revision=candidate_revision,
            result_revision=result_revision,
            as_of_session=as_of_session,
        ):
            if (
                allow_sector_preparation
                and qualification_hash is None
                and payload.get("evidence_scope") == "SECTOR_ONLY"
                and payload.get("candidate_manifest_revision") == candidate_revision
            ):
                return True  # Declared preparation, never baseline/ENTRY qualification.
            if (
                payload.get("evidence_scope") == "BASE_FEATURE_CANDIDATES"
                and payload.get("feature_qualification_hash")
                and (
                    qualification_hash is None
                    or payload["feature_qualification_hash"] == qualification_hash
                )
            ):
                return True
        return False

    def feature_panel_reachability_roots(self) -> tuple[str, ...]:
        """Return authority-owned snapshot roots without exposing physical paths."""
        prefix = "playpen://feature-panel/manifests/"
        roots: set[str] = set()

        def collect(value: object) -> None:
            if isinstance(value, str):
                if value.startswith(prefix):
                    roots.add(value)
                return
            if isinstance(value, dict):
                for nested in value.values():
                    collect(nested)
                return
            if isinstance(value, list):
                for nested in value:
                    collect(nested)

        roots.update(
            str(one["manifest_uri"]) for one in self._panels.snapshots() if one["state"] == ACTIVE
        )
        connection = self._connect(read_only=True)
        try:
            table_names = {
                str(row[0])
                for row in connection.execute(
                    "SELECT table_name FROM information_schema.tables"
                ).fetchall()
            }
            if "research_task_artifact" in table_names:
                roots.update(
                    str(row[0])
                    for row in connection.execute(
                        """
                        SELECT uri FROM research_task_artifact
                        WHERE uri LIKE 'playpen://feature-panel/manifests/%'
                        """
                    ).fetchall()
                )
            if {"research_task", "research_task_execution"}.issubset(table_names):
                projections = connection.execute(
                    """
                    SELECT execution.status_projection_json
                    FROM research_task_execution AS execution
                    JOIN research_task AS task USING (task_id)
                    WHERE task.lifecycle IN (
                        'running', 'deferred', 'review_pending', 'completed'
                    ) AND execution.status_projection_json IS NOT NULL
                    """
                ).fetchall()
                for (payload,) in projections:
                    collect(json.loads(str(payload)))
        finally:
            connection.close()
        return tuple(sorted(roots))

    def activate_feature_panel(
        self,
        *,
        market_profile_id: str,
        manifest_revision: str,
        sector_revision: str,
        catalog_hash: str,
        spy_revision: str,
        policy_hash: str,
        panel_binding_hash: str,
        panel_content_hash: str,
        history_start: date,
        as_of_session: date,
        materialization_receipt_hash: str,
        admission_summary_hash: str,
        temporal_risk_hash: str,
        temporal_identity_hash: str,
        source_state_hash: str,
        knowledge_cutoff_at: datetime,
        observed_at: datetime,
    ) -> None:
        """Put one complete Panel in use. Readiness says its features are building before that, so
        a stop between the two leaves nothing that says it is ready."""
        connection = self._connect()
        try:
            WorkspaceReadinessRepository.feature_building(
                connection, market_profile_id=market_profile_id, observed_at=observed_at
            )
        finally:
            connection.close()
        with self._panels.telling() as telling:
            telling.activate(
                market_profile_id,
                {
                    "manifest_revision": manifest_revision,
                    "sector_revision": sector_revision,
                    "catalog_hash": catalog_hash,
                    "spy_revision": spy_revision,
                    "policy_hash": policy_hash,
                    "panel_binding_hash": panel_binding_hash,
                    "panel_content_hash": panel_content_hash,
                    "history_start": history_start,
                    "as_of_session": as_of_session,
                    "materialization_receipt_hash": materialization_receipt_hash,
                    "admission_summary_hash": admission_summary_hash,
                    "temporal_risk_hash": temporal_risk_hash,
                    "temporal_identity_hash": temporal_identity_hash,
                    "source_state_hash": source_state_hash,
                    "knowledge_cutoff_at": knowledge_cutoff_at,
                },
                observed_at,
            )

    def freeze_snapshot(
        self,
        manifest: UniverseManifest,
        output_path: Path,
        *,
        as_of_session: date,
        observed_at: datetime,
        requested_listing_ids: Sequence[str] | None = None,
        run_scoped_alias_overrides: Mapping[str, Mapping[str, str]] | None = None,
    ) -> str:
        """Write a feature-only immutable handoff after deterministic admission.

        A provider adapter must first call :meth:`complete_action_audit`.  This
        method only accepts a matching receipt, produces no adjusted table in
        DuckDB, and blocks all listed inputs on known ambiguity or a same-source
        adjusted-close mismatch greater than five basis points.
        """
        import pyarrow as pa  # lazy: only freezing a snapshot builds its Arrow table

        observed_at = _utc_naive(observed_at)
        selected = tuple(manifest.listings)
        if requested_listing_ids is not None:
            requested = set(requested_listing_ids)
            self._market_data._assert_manifest_scope(manifest, requested)
            selected = tuple(item for item in selected if item.listing_id in requested)
        if not selected:
            raise ValueError("feature snapshot must request at least one listing")
        rows: list[dict[str, object]] = []
        hashes: set[str] = set()
        receipt_hashes: set[str] = set()
        failures: list[FailureEvidence] = []
        prepared: list[tuple[str, tuple[object, ...], ActionAuditReceipt]] = []
        bars_by_listing = self._market_data.raw_bar_tables(
            dict.fromkeys(item.listing_id for item in selected), through=as_of_session
        )
        ready: list[tuple[ManifestListing, pa.Table, ActionAuditReceipt]] = []
        for listing in selected:
            bars = bars_by_listing[listing.listing_id]
            if not bars.num_rows:
                failures.append(
                    FailureEvidence(
                        listing.listing_id,
                        manifest.profile.market_profile_id,
                        "DATA_UNREADY",
                        as_of_session,
                        as_of_session,
                        observed_at,
                    )
                )
                continue
            receipt = self._market_data.reusable_action_audit_receipt(
                manifest,
                listing_id=listing.listing_id,
                provider=manifest.profile.provider,
                requested_as_of=as_of_session,
                now=observed_at,
            )
            if receipt is None:
                failures.append(
                    FailureEvidence(
                        listing.listing_id,
                        manifest.profile.market_profile_id,
                        "ACTION_AUDIT_REQUIRED",
                        bars.column("session_date")[0].as_py(),
                        as_of_session,
                        observed_at,
                    )
                )
                continue
            ready.append((listing, bars, receipt))
        held_actions = self._market_data.actions_by_listing(
            [listing.listing_id for listing, _bars, _receipt in ready]
        )
        for listing, bars, receipt in ready:
            try:
                projection = project_research_series(
                    bars,
                    held_actions[listing.listing_id],
                    daily_price_basis=manifest.profile.daily_price_basis,
                )
            except FeatureAdmissionBlocked as exc:
                failures.append(
                    FailureEvidence(
                        listing.listing_id,
                        manifest.profile.market_profile_id,
                        exc.code,
                        bars.column("session_date")[0].as_py(),
                        as_of_session,
                        observed_at,
                    )
                )
                continue
            if receipt.adjusted_close_mismatch_count:
                failures.append(
                    FailureEvidence(
                        listing.listing_id,
                        manifest.profile.market_profile_id,
                        "LISTING_REQUIRES_REVIEW:ADJ_CLOSE_RATIO_MISMATCH",
                        bars.column("session_date")[0].as_py(),
                        as_of_session,
                        observed_at,
                    )
                )
                continue
            prepared.append((listing.listing_id, projection, receipt))
        if failures:
            self._market_data.record_failures(failures)
            codes = ", ".join(sorted({item.failure_code for item in failures}))
            raise FeatureAdmissionBlocked("FEATURE_ADMISSION_BLOCKED", codes)
        for _listing_id, projection, receipt in prepared:
            hashes.add(projection[0].action_set_hash)
            receipt_hashes.add(receipt.receipt_hash)
            rows.extend(
                {
                    "listing_id": item.listing_id,
                    "session_date": item.session_date,
                    "open_raw": item.open_raw,
                    "high_raw": item.high_raw,
                    "low_raw": item.low_raw,
                    "close_raw": item.close_raw,
                    "volume_raw": item.volume_raw,
                    "cash_dividend": item.cash_dividend,
                    "new_shares_per_old_share": item.new_shares_per_old_share,
                    "split_ratio": item.split_ratio,
                    "open_split_adjusted": item.open_split_adjusted,
                    "high_split_adjusted": item.high_split_adjusted,
                    "low_split_adjusted": item.low_split_adjusted,
                    "close_split_adjusted": item.close_split_adjusted,
                    "volume_split_adjusted": item.volume_split_adjusted,
                    "close_total_return_adjusted": item.close_total_return_adjusted,
                    "action_set_hash": item.action_set_hash,
                    "action_audit_receipt_hash": receipt.receipt_hash,
                    "anchor_session": item.anchor_session,
                    "manifest_revision": manifest.revision_sha256,
                    "daily_price_basis": manifest.profile.daily_price_basis,
                }
                for item in projection
            )
        alias_overrides = {
            str(listing_id): {
                str(key): str(value)
                for key, value in sorted(override.items(), key=lambda item: str(item[0]))
            }
            for listing_id, override in sorted(
                (run_scoped_alias_overrides or {}).items(), key=lambda item: str(item[0])
            )
        }
        alias_override_hash = _canonical_hash(alias_overrides)
        snapshot_hash = _canonical_hash(
            {
                "manifest": manifest.revision_sha256,
                "universe_membership_basis": manifest.universe_membership_basis,
                "is_point_in_time_historical": manifest.is_point_in_time_historical,
                "actions": sorted(hashes),
                "receipts": sorted(receipt_hashes),
                "run_scoped_alias_overrides": alias_overrides,
                "rows": rows,
            }
        )
        table = pa.Table.from_pylist(rows)
        metadata = dict(table.schema.metadata or {})
        metadata[b"alphalattice.snapshot_kind"] = b"FeatureInputSnapshot"
        metadata[b"alphalattice.manifest_revision"] = manifest.revision_sha256.encode("utf-8")
        metadata[b"alphalattice.universe_membership_basis"] = (
            manifest.universe_membership_basis.encode("utf-8")
        )
        metadata[b"alphalattice.is_point_in_time_historical"] = (
            b"true" if manifest.is_point_in_time_historical else b"false"
        )
        metadata[b"alphalattice.daily_price_basis"] = manifest.profile.daily_price_basis.encode(
            "utf-8"
        )
        metadata[b"alphalattice.action_set_hashes"] = ",".join(sorted(hashes)).encode("utf-8")
        metadata[b"alphalattice.action_audit_receipts"] = ",".join(sorted(receipt_hashes)).encode(
            "utf-8"
        )
        metadata[b"alphalattice.run_scoped_alias_overrides"] = json.dumps(
            alias_overrides, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        metadata[b"alphalattice.alias_override_hash"] = alias_override_hash.encode("utf-8")
        metadata[b"alphalattice.snapshot_hash"] = snapshot_hash.encode("utf-8")
        publish_feature_input_file(output_path, table.replace_schema_metadata(metadata))
        return snapshot_hash

    def record_feature_input_gateway_result(
        self,
        *,
        candidate_manifest: UniverseManifest,
        result: object,
        temporal_boundary: object,
        observed_at: datetime,
        still_waiting: Collection[str] = (),
    ) -> None:
        """Persist only typed Gateway identities and safe summaries, all in one decision.

        `still_waiting` names the earlier cases no longer asked whose choice may still have its
        effect; no reader of open questions counts them.

        The method intentionally accepts the playpen contract as ``object`` so
        this low-level store does not own the Feature Input policy module.  It
        validates the exact expected types locally before anything is written.
        """
        if not isinstance(result, _FeatureInputGatewayResultLike):
            raise TypeError("result is not a FeatureInputGatewayResult")
        if not isinstance(temporal_boundary, TemporalKnowledgeBoundary):
            raise TypeError("temporal boundary has the wrong contract")
        if observed_at.tzinfo is None:
            raise ValueError("feature-input persistence time must be timezone-aware")
        self._market_data.bootstrap(candidate_manifest)
        if result.research_manifest is not None:
            self._market_data.bootstrap(result.research_manifest)
        at, revision = _us(observed_at), candidate_manifest.revision_sha256
        with world_reads.decisions(self._market_data.path).deciding() as decided:
            # A continued row is recorded with its continuation record by
            # ``record_quarantine_continuation`` before the result is assessed; the
            # result only carries it forward.
            for quarantine in result.quarantines:
                if quarantine.continued_from_quarantine_hash is None:
                    decided.set_aside(
                        _set_aside(
                            quarantine,
                            revision,
                            candidate_manifest.profile.market_profile_id,
                            at_us=at,
                            first_session=temporal_boundary.market_as_of_session,
                        )
                    )
            if result.deferred is not None:
                deferred = result.deferred
                decided.put_off(
                    deferred.deferred_retry_id,
                    revision,
                    {
                        "provider": deferred.provider,
                        "failure_code": deferred.failure_code,
                        "retry_us": _us(deferred.retry_after_at),
                        "observed_workers": deferred.observed_workers,
                        "next_workers": deferred.next_workers,
                        "evidence_hash": deferred.evidence_hash,
                        "policy_hash": deferred.policy_hash,
                    },
                    at,
                    deferred.affected_listing_ids,
                )
            for case in result.agent_cases:
                decided.ask(
                    case.case_token,
                    {
                        "manifest_revision": case.manifest_revision,
                        "case_kind": case.case_kind,
                        "failure_code": case.failure_code,
                        "evidence_hash": case.evidence_hash,
                        "option_catalog_hash": _canonical_hash(
                            [(option.option_id, option.option_hash) for option in case.options]
                        ),
                        "rediagnosis_count": case.rediagnosis_count,
                        "case_hash": _canonical_hash(case.document()),
                    },
                    at,
                    json.dumps(case.document(), sort_keys=True, separators=(",", ":")),
                )
            # Open cases are cleared by evidence whenever the result names no
            # case for them: an admission, or a refusal on grounds other than
            # a listing's failure (Panel impact, incomplete Sector evidence
            # over failures that are gone).
            cleared_by_refusal = result.deferred is None and bool(result.failure_reasons)
            if (
                result.agent_cases
                or cleared_by_refusal
                or (
                    result.admission is not None
                    and result.admission.evidence_scope == "FULL_QUALITY"
                )
            ):
                asked = [case.case_token for case in result.agent_cases]
                decided.settle(
                    revision,
                    at,
                    asked=asked,
                    waiting=still_waiting,
                    otherwise="superseded" if asked else "cleared_by_evidence",
                )
            if result.admission is not None:
                if result.research_manifest is None:
                    raise ValueError("feature-input admission has no research manifest")
                admission = result.admission
                admission_payload = {
                    "candidate_manifest_revision": admission.candidate_manifest_revision,
                    "admitted_listing_ids": admission.admitted_listing_ids,
                    "quarantined_listing_ids": admission.quarantined_listing_ids,
                    "quarantine_reason_counts": admission.quarantine_reason_counts,
                    "quality_policy_hash": admission.quality_policy_hash,
                    "temporal_identity_hash": admission.temporal_identity_hash,
                    "knowledge_cutoff_at": admission.knowledge_cutoff_at.isoformat(),
                    "admission_hash": admission.admission_hash,
                }
                if admission.evidence_scope != "FULL_QUALITY":
                    admission_payload["evidence_scope"] = admission.evidence_scope
                if admission.caveat_receipts:
                    admission_payload["caveat_receipts"] = admission.caveat_receipts
                if admission.feature_qualification_hash is not None:
                    admission_payload["feature_qualification_hash"] = (
                        admission.feature_qualification_hash
                    )
                if admission.nominal_membership_hash is not None:
                    admission_payload["nominal_membership_hash"] = admission.nominal_membership_hash
                decided.admit(
                    admission.admission_hash,
                    {
                        "candidate_revision": admission.candidate_manifest_revision,
                        "manifest_id": result.research_manifest.manifest_id,
                        "manifest_revision": result.research_manifest.revision_sha256,
                        "quality_policy_hash": admission.quality_policy_hash,
                        "temporal_identity_hash": admission.temporal_identity_hash,
                        "market_session": temporal_boundary.market_as_of_session.isoformat(),
                        "knowledge_us": _us(admission.knowledge_cutoff_at),
                        "admitted": len(admission.admitted_listing_ids),
                        "set_aside": len(admission.quarantined_listing_ids),
                    },
                    at,
                    json.dumps(
                        admission_payload, sort_keys=True, separators=(",", ":"), default=str
                    ),
                )

    def record_feature_input_delegation(self, document: dict[str, object]) -> None:
        """Persist a Human-issued grant through the Data decision owner.

        Only the same-origin Human operation calls this writer. The hash detects
        accidental record changes; it is not an authorization supplied by a caller. The log keeps
        the digest of the folder the grant names, never the folder.
        """
        grant_hash = str(document["grant_hash"])
        body = {key: value for key, value in document.items() if key != "grant_hash"}
        if _canonical_hash(body) != grant_hash:
            raise ValueError("feature_input.delegation_invalid")
        told = {key: value for key, value in document.items() if key != "workspace"}
        grant = Grant(
            grant_hash,
            str(document["case_token"]),
            str(document["preparation_task_id"]),
            json.dumps(told, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
            _canonical_hash(document),
            blake3_digest(str(document.get("workspace")).encode()),
            revoked=False,
        )
        with world_reads.decisions(self._market_data.path).deciding() as decided:
            previous = decided.granted(grant_hash)
            if previous is None:
                decided.grant(grant, _us(datetime.fromisoformat(str(document["issued_at"]))))
            elif previous._replace(revoked=False) != grant:
                raise ValueError("feature_input.delegation_conflict")

    def feature_input_delegation_documents(
        self, grant_hash: str | None = None
    ) -> tuple[tuple[dict[str, object], bool], ...]:
        """Read stored grants and revocation state; no external manifest is accepted. A grant given
        in another folder names none here, so its owner refuses it."""
        if not self.path.is_file():
            return ()
        here = str(self.workspace.resolve())
        named = {blake3_digest(here.encode()): here}
        documents = []
        for stored in world_reads.decisions(self._market_data.path).grants(grant_hash):
            document = json.loads(stored.document)
            if not isinstance(document, dict):
                raise ValueError("feature_input.delegation_record_tampered")
            if stored.workspace_digest not in named:
                documents.append((document, stored.revoked))
                continue
            document["workspace"] = named[stored.workspace_digest]
            body = {key: value for key, value in document.items() if key != "grant_hash"}
            if (
                document.get("grant_hash") != stored.grant_hash
                or document.get("case_token") != stored.case_token
                or document.get("preparation_task_id") != stored.task_id
                or _canonical_hash(body) != stored.grant_hash
                or _canonical_hash(document) != stored.document_hash
            ):
                raise ValueError("feature_input.delegation_record_tampered")
            documents.append((document, stored.revoked))
        return tuple(documents)

    def revoke_feature_input_delegation(self, grant_hash: str, at: datetime) -> None:
        """Revoke a Feature input delegation, failing if its grant is absent."""
        with world_reads.decisions(self._market_data.path).deciding() as decided:
            if not decided.revoke(grant_hash, _us(at)):
                raise ValueError("feature_input.delegation_not_found")

    def feature_input_case_documents(
        self,
        manifest_revision: str | None,
        *,
        lifecycle: Literal["OPEN", "WAITING", "RESOLVED"] = "OPEN",
        limit: int | None = None,
        after_token: str | None = None,
    ) -> tuple[str, ...]:
        """Exact stored catalogs; legacy summary-only cases require a fresh assessment."""
        if limit is not None and not 1 <= limit <= 51:
            raise ValueError("feature_input.case_limit_invalid")
        newest = lifecycle == "RESOLVED"
        with _case_store():
            found = world_reads.decisions(self._market_data.path).questions(
                manifest_revision=manifest_revision,
                status=lifecycle.lower(),
                after_token=after_token,
                order="created_us DESC, case_token" if newest else "case_token",
                limit=limit,
            )
        for one in found:
            payload = json.loads(one.case)
            if _canonical_hash(payload) != one.case_hash or (
                payload.get("case_token") != one.case_token
            ):
                raise ValueError("feature_input.case_record_tampered")
        return tuple(one.case for one in found)

    def feature_input_decision_for_receipt(
        self, execution_receipt_hash: str
    ) -> tuple[str, dict[str, object]] | None:
        """Return the case and resolution whose executed effect sealed this receipt.

        A quarantine carries the receipt of the decision that authorized it;
        this is the way back from the row to the decision, verified by the
        same record hashes every other reader checks.
        """
        with _case_store():
            found = world_reads.decisions(self._market_data.path).questions(
                execution_receipt_hash=execution_receipt_hash, decided=True, limit=1
            )
        return self._verified_feature_input_decision(found[0]) if found else None

    @staticmethod
    def _verified_feature_input_decision(found: Question) -> tuple[str, dict[str, object]]:
        """One seal check for both exact receipt lookup and the joined decision list."""
        case_payload = json.loads(found.case)
        if (
            _canonical_hash(case_payload) != found.case_hash
            or case_payload.get("case_token") != found.case_token
        ):
            raise ValueError("feature_input.case_record_tampered")
        return found.case, _resolution(found)

    def feature_input_decisions(
        self, *, effect_status: str | None = None
    ) -> tuple[tuple[str, dict[str, object]], ...]:
        """Read verified case/resolution pairs, optionally limited to one effect status."""
        # A workspace before data preparation holds no retention decisions.
        if not self.path.exists():
            return ()
        with _case_store():
            found = world_reads.decisions(self._market_data.path).questions(
                effect_status=effect_status, decided=True
            )
        return tuple(self._verified_feature_input_decision(one) for one in found)

    def feature_input_resolution(self, case_token: str) -> dict[str, object] | None:
        """Return a hash-verified resolution for a Feature input case."""
        found = world_reads.decisions(self._market_data.path).questions(
            case_token=case_token, decided=True
        )
        return _resolution(found[0]) if found else None

    def record_feature_input_resolution(self, case_token: str, receipt: dict[str, object]) -> None:
        """Store the Host-sealed choice, not a claim that its effect has run."""
        self._record_feature_input_resolution(case_token, "receipt", receipt)

    def record_feature_input_effect(self, case_token: str, effect: dict[str, object]) -> None:
        """Keep the decision intact and bind its one completed deterministic effect."""
        self._record_feature_input_resolution(case_token, "effect", effect)

    def _record_feature_input_resolution(
        self, case_token: str, field: Literal["receipt", "effect"], value: dict[str, object]
    ) -> None:
        with world_reads.decisions(self._market_data.path).deciding() as decided:
            asked = decided.decided(case_token)
            if asked is None:
                raise ValueError("feature_input.case_not_available")
            status, answer, answer_hash = asked
            payload = json.loads(answer) if answer is not None else {}
            if answer is not None and _canonical_hash(payload) != answer_hash:
                raise ValueError("feature_input.resolution_tampered")
            # A refused option and an elapsed wait are decisions that ran
            # their course without resolving the case; a new choice archives
            # them, it does not conflict with them. (Whether a wait has
            # elapsed is the application's to judge before it records.)
            if (
                field == "receipt"
                and payload.get("receipt") != value
                and (
                    payload.get("effect", {}).get("failure_reasons")
                    or payload.get("effect", {}).get("retry_after_at")
                )
            ):
                payload.setdefault("prior_decisions", []).append(
                    {"receipt": payload.pop("receipt"), "effect": payload.pop("effect")}
                )
            elif (
                field == "receipt"
                and _actor(value) == "HUMAN"
                and _actor(payload.get("receipt")) == "HOST_FALLBACK"
                and "effect" not in payload
            ):
                # The person's own choice stands over the Host rule's that is not in effect.
                payload.setdefault("prior_decisions", []).append(
                    {"receipt": payload.pop("receipt")}
                )
            if field in payload and payload[field] != value:
                raise ValueError("feature_input.resolution_conflict:" + field)
            if field == "effect" and "receipt" not in payload:
                raise ValueError("feature_input.resolution_absent")
            if field == "receipt" and field not in payload and status != "open":
                raise ValueError("feature_input.case_no_longer_pending")
            if field not in payload:
                payload[field] = value
                ended = {
                    "raw_value_retained_with_caveat",
                    "quarantine_ready",
                    "requalification_ready",
                }
                decided.decide(
                    case_token,
                    json.dumps(payload, sort_keys=True, separators=(",", ":")),
                    _canonical_hash(payload),
                    _us(utc_now()),
                    resolved=field == "effect"
                    and value.get("status") in ended
                    and not value.get("failure_reasons"),
                )

    def feature_input_effect_documents(self, manifest_revision: str) -> tuple[str, ...]:
        """Return verified effect documents for a manifest revision."""
        effects = []
        for one in world_reads.decisions(self._market_data.path).questions(
            manifest_revision=manifest_revision, decided=True
        ):
            payload = _resolution(one)
            if payload.get("effect") is not None:
                effects.append(json.dumps(payload["effect"], sort_keys=True, separators=(",", ":")))
        return tuple(effects)

    def has_unresolved_feature_input(self, manifest_revision: str) -> bool:
        """Check for an unresolved incident despite any previous admission."""
        return world_reads.decisions(self._market_data.path).unresolved(manifest_revision)

    def active_listing_quarantines(
        self,
        candidate_manifest_revision: str,
        *,
        include_profile_history: bool = False,
        qualification_domain: QualificationDomain | None = None,
    ) -> tuple[ListingQuarantine, ...]:
        """Return recoverable quarantine contracts, each company's newest."""
        profile = (
            self._list_market(candidate_manifest_revision) if include_profile_history else None
        )
        latest: dict[str, ListingQuarantine] = {}
        for one in world_reads.decisions(self._market_data.path).set_aside(
            manifest_revision=candidate_manifest_revision, market_profile=profile
        ):
            if one.cleared_us is None and qualification_domain in {
                None,
                quarantine_qualification_domain(tuple(json.loads(one.reasons))),
            }:
                latest[one.listing_id] = _quarantine(one)
        return tuple(latest[key] for key in sorted(latest))

    def quarantine_lineage(
        self, *, market_profile_id: str, listing_id: str
    ) -> tuple[tuple[ListingQuarantine, str, str | None], ...]:
        """Every quarantine row of one listing in the profile, oldest first.

        Each item is the row, its lifecycle, and the continuation document
        the row carries when it continues another row (a JSON string the
        Gateway's record reads back and verifies). The readback chains them by
        ``continued_from_quarantine_hash``.
        """
        return tuple(
            (_quarantine(one), _LIFECYCLE[one.cleared_by], one.continuation)
            for one in world_reads.decisions(self._market_data.path).set_aside(
                market_profile=market_profile_id, listing_ids=(listing_id,)
            )
        )

    def panel_source_exclusions(
        self, *, market_profile_id: str, sessions: Sequence[date], listing_ids: Sequence[str]
    ) -> tuple[PanelSourceExclusion, ...]:
        """Freeze the dated quality projection, independently of nominal membership."""
        if not sessions or not listing_ids:
            return ()
        exclusions = []
        for one in world_reads.decisions(self._market_data.path).set_aside(
            market_profile=market_profile_id, listing_ids=listing_ids
        ):
            reasons, last = [*map(str, json.loads(one.reasons))], sessions[-1]
            if one.first_session is None:
                if one.cleared_by == "evidence":
                    continue
                reasons.append("LEGACY_UNDATED_QUALITY_SCOPE")
            if one.cleared_us is not None:
                if one.cleared_session is None:
                    reasons.append("LEGACY_QUALITY_CLEARANCE_DATE")
                    cleared = _at(one.cleared_us).date()
                else:
                    cleared = date.fromisoformat(one.cleared_session)
                last = min(last, cleared - timedelta(days=1))
            effective = date.fromisoformat(one.first_session or sessions[-1].isoformat())
            first = max(effective, sessions[0])
            if first <= last:
                exclusions.append(
                    PanelSourceExclusion(
                        one.listing_id, first, last, one.quarantine_hash, tuple(reasons)
                    )
                )
        return tuple(exclusions)

    def record_quarantine_continuation(
        self,
        *,
        candidate_manifest_revision: str,
        continuation: object,
        observed_at: datetime,
        effective_session: date | None = None,
    ) -> None:
        """Append one continued quarantine row chained to the active row it continues.

        The continued row keeps the original execution receipt; the row it
        continues stays as recorded (its own hash covers its recheck time, so
        nothing is rewritten) and is cleared with the chain by the same
        requalification. Idempotent by the continued row's hash.
        """
        if not isinstance(continuation, _QuarantineContinuationLike):
            raise TypeError("continuation is not a QuarantineContinuation")
        item = continuation.quarantine
        document = continuation.document()
        if (
            item.continued_from_quarantine_hash != continuation.continued_from_quarantine_hash
            or document.get("continuation_hash") != continuation.continuation_hash
            or not is_blake3(continuation.continuation_hash)
        ):
            raise ValueError("feature_input.continuation_identity_mismatch")
        profile = self._list_market(candidate_manifest_revision)
        with world_reads.decisions(self._market_data.path).deciding() as decided:
            previous = decided.one_aside(continuation.continued_from_quarantine_hash)
            if (
                previous is None
                or previous.cleared_us is not None
                or previous.listing_id != item.listing_id
                or previous.execution_receipt_hash != item.execution_receipt_hash
            ):
                raise ValueError("feature_input.continuation_source_not_active")
            decided.set_aside(
                _set_aside(
                    item,
                    candidate_manifest_revision,
                    profile,
                    at_us=_us(observed_at),
                    first_session=effective_session,
                    continuation=json.dumps(document, sort_keys=True, separators=(",", ":")),
                )
            )

    def record_listing_quarantines(
        self,
        *,
        candidate_manifest_revision: str,
        quarantines: Sequence[object],
        observed_at: datetime,
        effective_session: date | None = None,
    ) -> None:
        """Append recoverable quarantine facts; never alter manifest membership."""
        if not quarantines or any(not isinstance(item, ListingQuarantine) for item in quarantines):
            raise ValueError("listing quarantine write requires typed non-empty input")
        profile = self._list_market(candidate_manifest_revision)
        with world_reads.decisions(self._market_data.path).deciding() as decided:
            for item in quarantines:
                if isinstance(item, ListingQuarantine):
                    decided.set_aside(
                        _set_aside(
                            item,
                            candidate_manifest_revision,
                            profile,
                            at_us=_us(observed_at),
                            first_session=effective_session,
                        )
                    )

    def clear_listing_quarantine(
        self,
        *,
        quarantine_hash: str,
        qualification_receipt_hash: str | None,
        cleared_at: datetime,
        effective_session: date | None = None,
        qualification_domain: QualificationDomain | None = None,
        taken_back: bool = False,
        person_withdrawal_id: str | None = None,
    ) -> bool:
        """End the quarantine by evidence or record a person's dated withdrawal.

        `taken_back` undoes a clearance whose update was cancelled before any Panel held it.
        Returns whether the quarantine changed.
        """
        at = _us(cleared_at)
        if person_withdrawal_id is not None and (
            effective_session is None
            or qualification_receipt_hash is not None
            or qualification_domain is not None
            or taken_back
        ):
            raise ValueError("a person's withdrawal requires its own dated ending")
        with world_reads.decisions(self._market_data.path).deciding() as decided:
            if person_withdrawal_id is not None and effective_session is not None:
                first = effective_session.isoformat()
                return decided.withdraw(quarantine_hash, person_withdrawal_id, at, session=first)
            one = decided.one_aside(quarantine_hash)
            if taken_back:
                return _take_back_clearance(decided, one, qualification_receipt_hash, at)
            if one is None:
                raise ValueError("listing quarantine does not exist")
            if one.cleared_us is not None:
                return False
            if (
                qualification_domain is not None
                and quarantine_qualification_domain(tuple(json.loads(one.reasons)))
                != qualification_domain
            ):
                raise ValueError("feature.quarantine_clearance_domain_mismatch")
            if at < one.created_us:
                raise ValueError("quality clearance precedes its observed quarantine")
            session = (effective_session or _at(at).date()).isoformat()
            if one.first_session is not None and session < one.first_session:
                raise ValueError("quality clearance precedes the exclusion session")
            for other in decided.aside_of(one.listing_id):
                if (
                    other.cleared_us is None
                    and other.market_profile == one.market_profile is not None
                    and other.created_us <= at
                    and (other.first_session is None or other.first_session <= session)
                    and qualification_domain
                    in {None, quarantine_qualification_domain(tuple(json.loads(other.reasons)))}
                ):
                    decided.take_back(
                        other.quarantine_hash,
                        at,
                        session=session,
                        receipt=qualification_receipt_hash,
                    )
            return True

    def _list_market(self, manifest_revision: str) -> str | None:
        """The market a list held here is of; None for a list this workspace never held."""
        with closing(self._connect(read_only=True)) as connection:
            (market,) = storage.first(
                connection.execute(
                    "SELECT min(market_profile_id) FROM universe_manifest"
                    " WHERE revision_sha256 = ?",
                    [manifest_revision],
                )
            )
        return None if market is None else str(market)

    def _display_symbols(self, listing_ids: Collection[str]) -> dict[str, str]:
        """The symbol each of these companies is shown by; one not held here has none."""
        if not listing_ids:
            return {}
        with closing(self._connect(read_only=True)) as connection:
            found = connection.execute(
                "SELECT listing_id, display_symbol FROM listing"
                " WHERE listing_id IN (SELECT unnest(?::VARCHAR[]))",
                [sorted(listing_ids)],
            ).fetchnumpy()
        return dict(
            zip(found["listing_id"].tolist(), found["display_symbol"].tolist(), strict=True)
        )

    def front_desk_quarantine_projections(self) -> dict[str, tuple[tuple[str, ...], datetime]]:
        """Project active quarantine reason/time by symbol without evidence details."""
        if not self.path.exists():
            return {}
        standing = world_reads.decisions(self._market_data.path).standing()
        symbols = self._display_symbols({one.listing_id for one in standing})
        projections: dict[str, tuple[tuple[str, ...], datetime]] = {}
        for one in standing:
            if (symbol := symbols.get(one.listing_id)) is not None:
                known = (tuple(json.loads(one.reasons)), _at(one.recheck_us))
                projections.setdefault(symbol, known)
        return dict(sorted(projections.items()))


def read_sector_exclusions(
    market: MarketDataRepository, *, result_revision: str, session: date, recorded_at: datetime
) -> dict[str, str]:
    """Name the listings set aside by the dated Sector admission a cycle made active."""
    panels = PanelStateRepository(market.database, market_data=market)
    names = {}
    for _, payload in panels._lineage_admissions(
        candidate_revision=None,
        result_revision=result_revision,
        as_of_session=session,
        recorded_at=recorded_at,
    ):
        if payload.get("evidence_scope") != "SECTOR_ONLY":
            continue
        parent = market.load_universe_manifest_revision(str(payload["candidate_manifest_revision"]))
        excluded = cast("list[str]", payload["quarantined_listing_ids"])
        names.update(
            (listing.listing_id, listing.provider_symbol)
            for listing in parent.listings
            if listing.listing_id in excluded
        )
    return names


__all__ = [
    "FeatureSourceInputs",
    "FeatureStateRepository",
    "PanelStateRepository",
    "projected_feature_rows",
    "read_sector_exclusions",
]
