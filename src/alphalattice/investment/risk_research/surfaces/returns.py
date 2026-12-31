"""Data-owned causal log-return surface for the Risk Desk."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import compress, pairwise
from pathlib import Path
from typing import Any, Literal, cast, overload

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
from numpy.typing import NDArray

from alphalattice.capabilities.domain_contracts.arrow_identity import (
    canonical_hash_with_row_lists,
    canonical_row_hashes,
)
from alphalattice.capabilities.domain_contracts.identity import canonical_hash, canonical_json
from alphalattice.capabilities.domain_contracts.spans import spanned
from alphalattice.control.workspace_runtime.artifacts import ArtifactDescriptor, ArtifactResolver
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.control.workspace_runtime.verified_facts import verified_bytes, write_sealed_file
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.root import link_body
from alphalattice.foundation.feature_engine.contracts import panel_source_manifest_revision
from alphalattice.foundation.feature_engine.panels.market_observation import (
    panel_market_observation,
)
from alphalattice.foundation.feature_engine.panels.reader import FeaturePanelReader
from alphalattice.foundation.feature_engine.panels.semantic_index import (
    FeaturePanelSemanticIndexService,
)
from alphalattice.foundation.market_data_ops.publication.projection import (
    ProjectedBar,
    project_research_series,
)
from alphalattice.foundation.market_data_ops.returns.execution import open_to_open_log_return
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    RawDailyBar,
)
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.risk_research.contracts import (
    CausalRiskReturnChunk,
    CausalRiskReturnSurface,
    RiskReturnOmissions,
    RiskUniverseEpoch,
    seal_contract,
)
from alphalattice.kernel.identity import (
    blake3_digest,
    blake3_filename,
    blake3_from_filename,
    identity_blake3,
    is_blake3,
    tagged_blake3,
)

type FloatArray = NDArray[np.float64]
_PREFIX = "playpen://data-operations/risk-returns/"
_SCHEMA_ID = "causal-risk-open-return"
_KIND = "risk_return"
_READ_WINDOW_CACHE_CAP_BYTES = 64 * 1024 * 1024


def _chunk_identity(ordered: pa.Table) -> str:
    return canonical_hash_with_row_lists(
        {"schema": _SCHEMA_ID},
        key="rows",
        table=ordered.select(["formation_session", "listing_id", "row_hash"]),
    )


def _schema() -> pa.Schema:
    return pa.schema(
        [
            pa.field("formation_session", pa.date32(), nullable=False),
            pa.field("return_start_session", pa.date32(), nullable=False),
            pa.field("listing_id", pa.string(), nullable=False),
            pa.field("symbol", pa.string(), nullable=False),
            pa.field("open_total_return_log", pa.float64(), nullable=False),
            pa.field("entry_source_row_hash", pa.string(), nullable=False),
            pa.field("exit_source_row_hash", pa.string(), nullable=False),
            pa.field("action_set_hash", pa.string(), nullable=False),
            pa.field("row_hash", pa.string(), nullable=False),
        ]
    )


def carried_chunk_check(_workspace: Path, digest: str, profile: object, table: pa.Table) -> None:
    """Refuse a carried Risk return chunk that carries a profile, as none is written for one, or
    whose rows are not the ones `digest` names: each row's hash over its cells, and the chunk's
    over its rows' (session, listing, row hash)."""
    ordered = table.select(_schema().names).cast(_schema()).combine_chunks()
    identities = pa.array(
        canonical_row_hashes(ordered.drop_columns(["row_hash"])), type=pa.string()
    )
    if (
        profile is not None
        or not ordered.column("row_hash").combine_chunks().equals(identities)
        or _chunk_identity(ordered) != digest
    ):
        raise RiskReturnSurfaceError("risk_research.return_chunk_tampered")


class RiskReturnSurfaceError(ValueError):
    """Stable Data-owned failure for the Risk return boundary."""


@dataclass(frozen=True, slots=True)
class RiskReturnClosure:
    """Compact proof that a return-surface manifest and all chunks reopened."""

    surface_hash: str
    chunk_count: int
    closure_hash: str


@dataclass(frozen=True, slots=True)
class RiskReturnWindow:
    """A complete return window and the listings excluded for recorded gaps."""

    ordered_listing_ids: tuple[str, ...]
    excluded_listing_ids: tuple[str, ...]
    returns: FloatArray


@dataclass(frozen=True, slots=True)
class _CachedReturnWindow:
    surface_hash: str
    formation_sessions: tuple[date, ...]
    matrix: FloatArray


class RiskReturnArtifactStore:
    """Admit return chunks to the catalog and publish one content-addressed manifest; a
    chunk a 0.2.10 workspace keeps as Parquet is proved once and admitted."""

    def __init__(self, artifact_root: Path) -> None:
        """Bind Risk return publication and readback to the caller artifact root.

        Args:
            artifact_root: Caller root containing the data-operations/risk-returns store.
        """
        self.root = artifact_root.resolve() / "data-operations" / "risk-returns"

    @staticmethod
    def _require_hash(value: str) -> None:
        if not is_blake3(value):
            raise RiskReturnSurfaceError("risk_research.return_artifact_identity_invalid")

    def _chunk_path(self, content_hash: str) -> Path:
        self._require_hash(content_hash)
        return self.root / "chunks" / f"{blake3_filename(content_hash)}.parquet"

    def _manifest_path(self, surface_hash: str) -> Path:
        self._require_hash(surface_hash)
        return self.root / "manifests" / f"{blake3_filename(surface_hash)}.json"

    @staticmethod
    def chunk_uri(content_hash: str) -> str:
        """Name the Risk return chunk URI for a declared content identity.

        Args:
            content_hash: Chunk content identity used in the URI.

        Returns:
            Identity-addressed return chunk URI.
        """
        return f"{_PREFIX}chunks/{content_hash}"

    @staticmethod
    def manifest_uri(surface_hash: str) -> str:
        """Name the Risk return manifest URI for a declared surface identity.

        Args:
            surface_hash: Surface identity used in the URI.

        Returns:
            Identity-addressed return manifest URI.
        """
        return f"{_PREFIX}manifests/{surface_hash}"

    def publish_chunk(self, table: pa.Table) -> CausalRiskReturnChunk:
        """Admit sorted causal-return rows as one identity-addressed chunk in the catalog.

        Identity binds schema and ordered formation/listing/row-hash tuples. A chunk already
        admitted, by this store or another, is held for this workspace and not written again.

        Args:
            table: Nonempty return rows sorted by formation and listing before publication.

        Returns:
            Year, coverage, content/metadata identities and URI of the published chunk.

        Raises:
            RiskReturnSurfaceError: Rows are empty.
        """
        ordered = (
            table.select(_schema().names)
            .cast(_schema())
            .combine_chunks()
            .sort_by([("formation_session", "ascending"), ("listing_id", "ascending")])
        )
        if ordered.num_rows == 0:
            raise RiskReturnSurfaceError("risk_research.return_chunk_empty")
        content_hash = _chunk_identity(ordered)
        history.write_surface_chunk(_KIND, content_hash, ordered)
        sessions = ordered.column("formation_session")
        return CausalRiskReturnChunk(
            year=sessions[0].as_py().year,
            row_count=ordered.num_rows,
            first_formation_session=sessions[0].as_py(),
            last_formation_session=sessions[-1].as_py(),
            content_hash=content_hash,
            metadata_hash=canonical_hash(  # over the metadata its 0.2.10 Parquet file carried
                {
                    "alphalattice.snapshot_kind": "CausalRiskReturnChunk",
                    "alphalattice.chunk_hash": content_hash,
                }
            ),
            uri=self.chunk_uri(content_hash),
        )

    def publish_manifest(
        self, surface: CausalRiskReturnSurface, *, origin: RiskReturnArtifactStore | None = None
    ) -> ArtifactDescriptor:
        """Publish a sealed return manifest with exact-byte replay admission.

        Args:
            surface: Validated causal-return surface to serialize.
            origin: The store its chunks were taken from: its equal manifest is named again,
                as the chunks are, never written twice.

        Returns:
            Artifact descriptor binding surface identity, serialized metadata digest and URI.

        Raises:
            RiskReturnSurfaceError: An existing manifest at that identity contains different bytes.
        """
        content = canonical_json(surface.model_dump(mode="json")).encode("utf-8")
        target = self._manifest_path(surface.surface_hash)
        held = origin._manifest_path(surface.surface_hash) if origin is not None else None
        if target.exists():
            existing, metadata_hash = verified_bytes(target)
            if existing != content:
                raise RiskReturnSurfaceError("risk_research.return_surface_identity_reused")
        else:
            digest = blake3_digest(content) if held is not None and held.is_file() else None
            if (
                held is not None
                and digest is not None
                and link_body(held, target, equal_to=content, equal_to_digest=digest)
            ):
                metadata_hash = digest
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                metadata_hash = write_sealed_file(target, content, digest=digest, published=True)
        return ArtifactDescriptor(
            kind="causal-risk-return-surface",
            content_hash=surface.surface_hash,
            metadata_hash=metadata_hash,
            uri=self.manifest_uri(surface.surface_hash),
        )

    def load_manifest(self, surface_hash: str) -> CausalRiskReturnSurface:
        """Load and validate the return manifest stored under a requested surface identity.

        Args:
            surface_hash: Identity selecting the stored manifest filename.

        Returns:
            Model-validated causal-return surface from the stored JSON.

        Raises:
            FileNotFoundError: The selected manifest is absent.
            pydantic.ValidationError: The stored manifest violates the surface contract.
        """
        target = self._manifest_path(surface_hash)
        if not target.is_file():
            raise FileNotFoundError("Risk return surface is missing")
        return cast(
            CausalRiskReturnSurface,
            CausalRiskReturnSurface.model_validate_json(target.read_bytes()),
        )

    def verify_closure(self, surface_hash: str) -> RiskReturnClosure:
        """Open the manifest and admit every chunk it names (`admit`)."""
        surface = self._closure_surface(surface_hash)
        for chunk in surface.chunks:
            self.admit(chunk)
        return self._closure(surface)

    def _closure_surface(self, surface_hash: str) -> CausalRiskReturnSurface:
        surface = self.load_manifest(surface_hash)
        if surface.surface_hash != surface_hash:
            raise RiskReturnSurfaceError("risk_research.return_surface_identity_mismatch")
        return surface

    @staticmethod
    def _closure(surface: CausalRiskReturnSurface) -> RiskReturnClosure:
        identity = {
            "kind": "RiskReturnClosure",
            "surface_hash": surface.surface_hash,
            "chunks": tuple(chunk.content_hash for chunk in surface.chunks),
        }
        return RiskReturnClosure(
            surface_hash=surface.surface_hash,
            chunk_count=len(surface.chunks),
            closure_hash=canonical_hash(identity),
        )

    def find_manifest(
        self, *, panel_snapshot_hash: str, source_watermark_hash: str
    ) -> CausalRiskReturnSurface | None:
        """Find the first stored manifest matching both Panel and source watermark.

        Args:
            panel_snapshot_hash: Required source Panel identity.
            source_watermark_hash: Required market-source watermark identity.

        Returns:
            First match in sorted manifest path order, or None when no manifest matches.
        """
        root = self.root / "manifests"
        for path in sorted(root.glob("*.json")) if root.is_dir() else ():
            digest = blake3_from_filename(path.stem)
            if digest is None:
                raise RiskReturnSurfaceError("risk_research.return_artifact_identity_invalid")
            surface = self.load_manifest(digest)
            if (
                surface.epoch.panel_snapshot_hash == panel_snapshot_hash
                and surface.source_watermark_hash == source_watermark_hash
            ):
                return surface
        return None

    def _uri(self, chunk: CausalRiskReturnChunk) -> None:
        if chunk.uri != self.chunk_uri(chunk.content_hash):
            raise RiskReturnSurfaceError("risk_research.return_chunk_uri_invalid")

    def admit(self, chunk: CausalRiskReturnChunk) -> None:
        """Hold the chunk for the Host's workspace, admitting it first when a 0.2.10 workspace
        keeps it as Parquet (`read_chunk`)."""
        self._uri(chunk)
        if not history.hold_surface_chunk(_KIND, chunk.content_hash):
            self.read_chunk(chunk, ["formation_session"])

    def read_chunk(
        self, chunk: CausalRiskReturnChunk, columns: list[str] | None = None
    ) -> pa.Table:
        """The chunk's rows from the catalog, in formation and listing order.

        A chunk no artifact names is one a 0.2.10 workspace keeps as Parquet under this store:
        it is proved once (`_stored`) and, in a Host, admitted under the same identity, so every
        later read, under this name or another, takes the catalog's rows.

        Raises:
            RiskReturnSurfaceError: URI, schema, metadata, row identity, session type/count/bounds
                or year differs from the declaration.
        """
        self._uri(chunk)
        table = history.surface_rows(
            _KIND, chunk.content_hash, chunk.row_count, lambda: self._stored(chunk), columns
        )
        if table.num_rows != chunk.row_count:
            raise RiskReturnSurfaceError("risk_research.return_chunk_tampered")
        return table.cast(pa.schema([_schema().field(name) for name in table.column_names]))

    def _stored(self, chunk: CausalRiskReturnChunk) -> pa.Table:
        """Prove a chunk a 0.2.10 workspace keeps as Parquet: its metadata, every row's identity,
        the chunk's identity and its declared coverage."""
        target = self._chunk_path(chunk.content_hash)
        try:
            table = history.read_legacy_surface_chunk(target, _schema().names, verify_bytes=True)
        except Exception as error:
            raise RiskReturnSurfaceError("risk_research.return_chunk_tampered") from error
        metadata = table.schema.metadata or {}
        if metadata.get(b"alphalattice.chunk_hash") != chunk.content_hash.encode():
            raise RiskReturnSurfaceError("risk_research.return_chunk_tampered")
        metadata_hash = canonical_hash(
            {key.decode(): value.decode() for key, value in metadata.items()}
        )
        if metadata_hash != chunk.metadata_hash:
            raise RiskReturnSurfaceError("risk_research.return_chunk_metadata_tampered")
        ordered = table.sort_by([("formation_session", "ascending"), ("listing_id", "ascending")])
        if ordered.num_rows == 0 or ordered.num_rows != chunk.row_count:
            raise RiskReturnSurfaceError("risk_research.return_chunk_tampered")
        # Every row's identity re-derived from its cells -- the hash the
        # publisher sealed, computed from the columns rather than from one
        # Python object per row -- then the chunk's identity from the sequence
        # of (session, listing, row hash) the publisher hashed.
        recorded = ordered.column("row_hash")
        identities = pa.array(
            canonical_row_hashes(ordered.drop_columns(["row_hash"])), type=pa.string()
        )
        if not recorded.combine_chunks().equals(identities):
            raise RiskReturnSurfaceError("risk_research.return_chunk_tampered")
        sessions = ordered.column("formation_session")
        if not pa.types.is_date(sessions.type) or sessions.null_count:
            raise RiskReturnSurfaceError("risk_research.return_chunk_tampered")
        if (
            _chunk_identity(ordered) != chunk.content_hash
            or sessions[0].as_py() != chunk.first_formation_session
            or sessions[-1].as_py() != chunk.last_formation_session
            or not pc.all(pc.equal(pc.year(sessions), chunk.year)).as_py()
        ):
            raise RiskReturnSurfaceError("risk_research.return_chunk_tampered")
        return ordered.replace_schema_metadata(None)


def derive_risk_return_rows(
    *,
    manifest: UniverseManifest,
    listing_id: str,
    symbol: str,
    bars: Sequence[RawDailyBar] | pa.Table,
    actions: Sequence[CorporateActionEvent],
    required_sessions: tuple[date, ...],
    traded_sessions: Sequence[date] | None = None,
) -> tuple[dict[str, object], ...]:
    """Derive adjacent-session log gross returns from split-adjusted opens and dividends.

    Args:
        manifest: Universe manifest declaring split-adjusted daily price basis.
        listing_id: Listing identity attached to each return row.
        symbol: Display symbol retained in each sealed row.
        bars: Raw daily bars projected through the declared price basis.
        actions: Corporate actions used by the source projection.
        required_sessions: Ordered source sessions whose adjacent pairs form return rows.
        traded_sessions: Sessions the Panel says traded; None retains strict complete coverage.

    Returns:
        Sealed row mappings with entry/exit/action source identities and canonical row_hash.

    Raises:
        RiskReturnSurfaceError: Price basis is unsupported, projected sessions repeat or a required
            source session is absent.
    """
    return tuple(
        _derive_risk_return_table(
            manifest=manifest,
            listing_id=listing_id,
            symbol=symbol,
            bars=bars,
            actions=actions,
            required_sessions=required_sessions,
            traded_sessions=traded_sessions,
        ).to_pylist()
    )


def _derive_risk_return_table(
    *,
    manifest: UniverseManifest,
    listing_id: str,
    symbol: str,
    bars: Sequence[RawDailyBar] | pa.Table,
    actions: Sequence[CorporateActionEvent],
    required_sessions: tuple[date, ...],
    traded_sessions: Sequence[date] | None,
) -> pa.Table:
    """Derive the existing scalar returns and seal their source and result columns."""
    if manifest.profile.daily_price_basis != "split_adjusted":
        raise RiskReturnSurfaceError("risk_research.return_price_basis_unsupported")
    projected = project_research_series(
        bars,
        actions,
        daily_price_basis=manifest.profile.daily_price_basis,
    )
    by_session = {row.session_date: row for row in projected}
    if len(by_session) != len(projected):
        raise RiskReturnSurfaceError("risk_research.return_source_duplicate")
    entries: list[ProjectedBar] = []
    exits: list[ProjectedBar] = []
    returns: list[float] = []
    traded = None if traded_sessions is None else set(traded_sessions)
    for previous_session, formation_session in pairwise(required_sessions):
        previous = by_session.get(previous_session)
        current = by_session.get(formation_session)
        if previous is None or current is None:
            if (
                traded is None
                or (previous is None and previous_session in traded)
                or (current is None and formation_session in traded)
            ):
                raise RiskReturnSurfaceError("risk_research.return_source_session_missing")
            continue
        returns.append(
            open_to_open_log_return(
                entry_open=previous.open_split_adjusted,
                exit_open=current.open_split_adjusted,
                period_dividend=current.cash_dividend,
            )
        )
        entries.append(previous)
        exits.append(current)
    listing = pa.repeat(pa.scalar(listing_id, type=pa.string()), len(returns))
    symbols = pa.repeat(pa.scalar(symbol, type=pa.string()), len(returns))
    entry_days = pa.array([bar.session_date for bar in entries], type=pa.date32())
    exit_days = pa.array([bar.session_date for bar in exits], type=pa.date32())
    entry_source = pa.table(
        {
            "listing_id": listing,
            "session": entry_days,
            "open_split_adjusted": pa.array(
                [bar.open_split_adjusted for bar in entries], type=pa.float64()
            ),
            "action_set_hash": pa.array([bar.action_set_hash for bar in entries], type=pa.string()),
        }
    )
    exit_actions = pa.array([bar.action_set_hash for bar in exits], type=pa.string())
    exit_source = pa.table(
        {
            "listing_id": listing,
            "session": exit_days,
            "open_split_adjusted": pa.array(
                [bar.open_split_adjusted for bar in exits], type=pa.float64()
            ),
            "period_dividend": pa.array([bar.cash_dividend for bar in exits], type=pa.float64()),
            "action_set_hash": exit_actions,
        }
    )
    schema = _schema()
    rows = pa.Table.from_arrays(
        [
            exit_days,
            entry_days,
            listing,
            symbols,
            pa.array(returns, type=pa.float64()),
            pa.array(canonical_row_hashes(entry_source), type=pa.string()),
            pa.array(canonical_row_hashes(exit_source), type=pa.string()),
            exit_actions,
        ],
        schema=pa.schema(list(schema)[:-1]),
    )
    return pa.Table.from_arrays(
        [*rows.columns, pa.array(canonical_row_hashes(rows), type=pa.string())],
        schema=schema,
    )


def listing_sources(
    store: Any,
    listings: Sequence[Any],
    sessions: tuple[date, ...],
    *,
    known_us: int | None = None,
) -> dict[str, tuple[pa.Table, tuple[CorporateActionEvent, ...]]]:
    """Each listing's bars over `sessions` and its actions within them, from the store's bars and
    actions of every listing read at once: as they stand, or as they were known at a moment."""
    ids = [listing.listing_id for listing in listings]
    known = {} if known_us is None else {"cutoff_us": known_us}
    bars = store.raw_bar_tables(dict.fromkeys(ids, sessions[0]), through=sessions[-1], **known)
    actions = store.actions_by_listing(ids, **known)
    return {
        listing_id: (
            bars[listing_id],
            tuple(
                v for v in actions[listing_id] if sessions[0] <= v.effective_date <= sessions[-1]
            ),
        )
        for listing_id in ids
    }


def listing_returns(
    manifest: UniverseManifest,
    listing: Any,
    sessions: tuple[date, ...],
    sources: Mapping[str, tuple[pa.Table, tuple[CorporateActionEvent, ...]]],
    traded_sessions: Sequence[date] | None = None,
) -> tuple[dict[str, object], ...]:
    """One listing's causal returns over `sessions`, from its bars and actions in `sources`."""
    bars, actions = sources[listing.listing_id]
    return derive_risk_return_rows(
        manifest=manifest,
        listing_id=listing.listing_id,
        symbol=listing.symbol,
        bars=bars,
        actions=actions,
        required_sessions=sessions,
        traded_sessions=traded_sessions,
    )


def causal_forecast_returns(
    store: Any,
    manifest: UniverseManifest,
    *,
    ordered_listing_ids: tuple[str, ...],
    raw_sessions: tuple[date, ...],
) -> tuple[FloatArray, str]:
    """Read the requested causal window, binding the exact source rows and action hashes."""
    listings = store.listing_scope(manifest, listing_ids=ordered_listing_ids)
    if tuple(item.listing_id for item in listings) != ordered_listing_ids:
        raise RiskReturnSurfaceError("risk_research.forecast_listing_scope_unavailable")
    sources = listing_sources(store, listings, raw_sessions)
    sessions = pa.array(raw_sessions[1:], type=pa.date32())
    values: FloatArray = np.empty((len(sessions), len(listings)), dtype=np.float64)
    parts = []
    for index, listing in enumerate(listings):
        bars, actions = sources.pop(listing.listing_id)
        rows = _derive_risk_return_table(
            manifest=manifest,
            listing_id=listing.listing_id,
            symbol=listing.symbol,
            bars=bars,
            actions=actions,
            required_sessions=raw_sessions,
            traded_sessions=None,
        )
        if not rows["formation_session"].combine_chunks().equals(sessions):
            raise RiskReturnSurfaceError(
                f"risk_research.forecast_return_window_missing:{listing.listing_id}"
            )
        values[:, index] = rows["open_total_return_log"].to_numpy()
        parts.append(_chunk_identity(rows))
    window = canonical_json([manifest.revision_sha256, raw_sessions, ordered_listing_ids, parts])
    return values, tagged_blake3(identity_blake3(window.encode("utf-8")))


class CausalRiskReturnSurfacePublisher:
    """Compile current-universe causal Risk returns from the clean market store."""

    def __init__(
        self,
        *,
        store: MarketDataRepository,
        resolver: ArtifactResolver,
        artifact_root: Path,
        mutation_gate: WorkspaceMutationGate,
        progress: Callable[[str], None] | None = None,
    ) -> None:
        """Bind causal-return publication to source readers, artifact resolver and mutation gate.

        Args:
            store: Market-data repository providing revision-bound source reads.
            resolver: Resolver for the source Panel manifest and semantic index.
            artifact_root: Caller-owned destination for Risk return artifacts.
            mutation_gate: Workspace publication mutation owner.
            progress: Optional textual source-read progress callback.
        """
        self.store = store
        self.resolver = resolver
        self.artifacts = RiskReturnArtifactStore(artifact_root)
        self.index_service = FeaturePanelSemanticIndexService(resolver)
        self.mutation_gate = mutation_gate
        self.progress = progress or (lambda _message: None)

    @spanned("materialize", "risk_returns")
    def publish(
        self,
        *,
        panel_manifest_ref: str,
        market_profile_id: str,
        required_sessions: tuple[date, ...] | None = None,
        required_listing_ids: tuple[str, ...] | None = None,
    ) -> tuple[CausalRiskReturnSurface, ArtifactDescriptor]:
        """Publish complete scoped causal returns against an exact Panel and market revision.

        The publisher requires at least 316 ordered source sessions, yielding at least 315 returns.
        Optional listings preserve the Panel subsequence order; optional sessions form a complete
        index interval. Read-only source access precedes gated chunk/manifest publication and
        manifest readback.

        Args:
            panel_manifest_ref: Source Panel manifest reference.
            market_profile_id: Required source market profile.
            required_sessions: Optional complete ordered source-session interval.
            required_listing_ids: Optional nonempty ordered subsequence of the Panel listing axis.

        Returns:
            Sealed causal-return surface and its published artifact descriptor.

        Raises:
            RiskReturnSurfaceError: Profile, listing/session scope, source returns or publication
                readback violates the contract.
        """
        panel = self.resolver.load_feature_panel_manifest(panel_manifest_ref)
        index, _index_ref, _created = self.index_service.obtain(panel_manifest_ref)
        manifest = self.store.load_universe_manifest_revision(panel_source_manifest_revision(panel))
        if manifest.profile.market_profile_id != market_profile_id:
            raise RiskReturnSurfaceError("risk_research.return_universe_unavailable")
        listing_ids = FeaturePanelReader(self.resolver).listing_ids(panel_manifest_ref)
        absent_sessions = self._observed_absences(manifest, panel, listing_ids)
        if required_listing_ids is not None:
            requested_listings = set(required_listing_ids)
            if (
                not required_listing_ids
                or tuple(listing for listing in listing_ids if listing in requested_listings)
                != required_listing_ids
            ):
                raise RiskReturnSurfaceError("risk_research.return_listing_scope_invalid")
            listing_ids = required_listing_ids
        listings = self.store.listing_scope(manifest, listing_ids=listing_ids)
        sessions = tuple(item.session_date for item in index.sessions)
        if required_sessions is not None:
            if not required_sessions or required_sessions != tuple(sorted(set(required_sessions))):
                raise RiskReturnSurfaceError("risk_research.return_session_axis_invalid")
            scoped = tuple(
                day for day in sessions if required_sessions[0] <= day <= required_sessions[-1]
            )
            if scoped != required_sessions:
                raise RiskReturnSurfaceError("risk_research.return_session_axis_invalid")
            sessions = scoped
        if len(sessions) < 316 or sessions != tuple(sorted(set(sessions))):
            raise RiskReturnSurfaceError("risk_research.return_session_axis_invalid")
        epoch = seal_contract(
            RiskUniverseEpoch,
            "epoch_hash",
            market_profile_id=market_profile_id,
            universe_manifest_revision=manifest.revision_sha256,
            panel_snapshot_hash=str(panel["snapshot_hash"]),
            ordered_listing_ids=listing_ids,
        )
        watermark = self.store.execution_source_watermark(
            manifest, through=sessions[-1], listing_ids=listing_ids
        )
        source_watermark_hash = str(watermark["watermark_hash"])
        tables_by_year: dict[int, list[pa.Table]] = {}
        formation_axis = pa.array(sessions[1:], type=pa.date32())
        sources = listing_sources(self.store, listings, sessions)
        omissions: list[RiskReturnOmissions] = []
        for index_value, listing in enumerate(listings, start=1):
            absent = set(absent_sessions.get(listing.listing_id, ()))
            bars, actions = sources[listing.listing_id]
            listing_rows = _derive_risk_return_table(
                manifest=manifest,
                listing_id=listing.listing_id,
                symbol=listing.symbol,
                bars=bars,
                actions=actions,
                required_sessions=sessions,
                traded_sessions=tuple(day for day in sessions if day not in absent)
                if absent
                else None,
            )
            observed = listing_rows["formation_session"].combine_chunks()
            missing = pc.invert(pc.is_in(formation_axis, value_set=observed)).to_numpy(
                zero_copy_only=False
            )
            pairs = tuple(compress(pairwise(sessions), missing))
            if pairs:
                omissions.append(
                    RiskReturnOmissions(
                        listing_id=listing.listing_id, count=len(pairs), pairs=pairs
                    )
                )
            years = pc.year(observed)
            for value in pc.unique(years).to_numpy():
                year = int(value)
                tables_by_year.setdefault(year, []).append(
                    listing_rows.filter(pc.equal(years, year))
                )
            self.progress(f"risk_return_source {index_value}/{len(listing_ids)}")
        omissions.sort(key=lambda item: listing_ids.index(item.listing_id))
        chunks: list[CausalRiskReturnChunk] = []
        with self.mutation_gate.try_hold(timeout_seconds=30.0):
            for _year, tables in sorted(tables_by_year.items()):
                chunks.append(self.artifacts.publish_chunk(pa.concat_tables(tables)))
            surface = seal_contract(
                CausalRiskReturnSurface,
                "surface_hash",
                epoch=epoch,
                first_formation_session=sessions[1],
                last_formation_session=sessions[-1],
                formation_count=len(sessions) - 1,
                source_watermark_hash=source_watermark_hash,
                chunks=tuple(chunks),
                limitations=(
                    (
                        "Historical return coverage is not formation eligibility; "
                        "use the paired Panel's dated members. Initial backfill is non-PIT."
                        if isinstance(panel.get("safe_summary"), dict)
                        and panel["safe_summary"].get("membership")
                        else "Current-universe research surface; membership is not point-in-time."
                    ),
                    "Valid market tail returns are retained without winsorization.",
                ),
                **({"omissions": tuple(omissions)} if omissions else {}),
            )
            descriptor = self.artifacts.publish_manifest(surface)
        if self.artifacts.load_manifest(surface.surface_hash) != surface:
            raise RiskReturnSurfaceError("risk_research.return_surface_readback_failed")
        return surface, descriptor

    def _observed_absences(
        self, manifest: UniverseManifest, panel: Mapping[str, object], listing_ids: tuple[str, ...]
    ) -> Mapping[str, tuple[date, ...]]:
        """The sessions the Panel recorded its listings had no bar for, while the source holds them.

        The record is the Panel's own, bound by its snapshot hash; it is evidence only while the
        market source still holds what the Panel read, so its watermark is recomputed over the
        Panel's whole listing axis through the recorded session. A Panel without a record has no
        absence, and every missing bar stays refused.
        """
        try:
            observation = panel_market_observation(panel)
        except ValueError as error:
            raise RiskReturnSurfaceError(
                "risk_research.return_market_observation_unverified"
            ) from error
        if observation is None:
            return {}
        current = self.store.execution_source_watermark(
            manifest, through=observation.through, listing_ids=listing_ids
        )
        if current["watermark_hash"] != observation.source_watermark_hash:
            raise RiskReturnSurfaceError("risk_research.return_market_observation_unverified")
        return observation.absent_sessions


class CausalRiskReturnReader:
    """Read only bounded formation slices into a canonical dense matrix."""

    def __init__(self, artifact_root: Path) -> None:
        """Bind verified causal-return reads and bounded caches to an artifact root.

        Args:
            artifact_root: Caller root containing the persisted causal-return store.
        """
        self.artifacts = RiskReturnArtifactStore(artifact_root)
        self._admitted: dict[str, CausalRiskReturnChunk] = {}
        self._available_cache: tuple[str, tuple[date, ...]] | None = None
        self._window_cache: _CachedReturnWindow | None = None

    def verify_closure(self, surface_hash: str) -> RiskReturnClosure:
        """The store's closure verification: every chunk admitted, once per reader."""
        surface = self.artifacts._closure_surface(surface_hash)
        for chunk in surface.chunks:
            self._admit(chunk)
        return self.artifacts._closure(surface)

    def _admit(self, chunk: CausalRiskReturnChunk) -> None:
        # One digest names one chunk for the life of this reader -- one execution.
        cached = self._admitted.get(chunk.content_hash)
        if cached is not None:
            if cached != chunk:
                raise RiskReturnSurfaceError("risk_research.return_chunk_identity_conflict")
            return
        self.artifacts.admit(chunk)
        self._admitted[chunk.content_hash] = chunk

    def _read(self, chunk: CausalRiskReturnChunk, columns: list[str]) -> pa.Table:
        self._admit(chunk)
        return self.artifacts.read_chunk(chunk, columns)

    def available_sessions(self, surface: CausalRiskReturnSurface) -> tuple[date, ...]:
        """Read the sorted unique formation axis from verified chunks and cache by surface identity.

        Args:
            surface: Sealed return surface whose published coverage is being read.

        Returns:
            Sorted unique formation sessions across the surface chunks.

        Raises:
            RiskReturnSurfaceError: Verified chunk sessions do not match the declared formation
                count.
        """
        if self._available_cache is not None and self._available_cache[0] == surface.surface_hash:
            return self._available_cache[1]
        sessions: set[date] = set()
        for chunk in surface.chunks:
            table = self._read(chunk, ["formation_session"])
            sessions.update(pc.unique(table.column("formation_session")).to_pylist())
        sessions.update(end for item in surface.omissions or () for _start, end in item.pairs)
        ordered = tuple(sorted(sessions))
        if len(ordered) != surface.formation_count:
            raise RiskReturnSurfaceError("risk_research.return_session_count_invalid")
        self._available_cache = (surface.surface_hash, ordered)
        return ordered

    @overload
    def read_sessions(
        self,
        surface: CausalRiskReturnSurface,
        formation_sessions: tuple[date, ...],
        *,
        _mode: Literal["matrix"] = "matrix",
    ) -> FloatArray: ...

    @overload
    def read_sessions(
        self,
        surface: CausalRiskReturnSurface,
        formation_sessions: tuple[date, ...],
        *,
        _mode: Literal["window"],
    ) -> RiskReturnWindow: ...

    @overload
    def read_sessions(
        self,
        surface: CausalRiskReturnSurface,
        formation_sessions: tuple[date, ...],
        *,
        _mode: Literal["prepare"],
    ) -> None: ...

    def read_sessions(
        self,
        surface: CausalRiskReturnSurface,
        formation_sessions: tuple[date, ...],
        *,
        _mode: Literal["matrix", "window", "prepare"] = "matrix",
    ) -> FloatArray | RiskReturnWindow | None:
        """Read verified returns; finite subsets are exposed through read_window."""
        if not formation_sessions or formation_sessions != tuple(sorted(set(formation_sessions))):
            raise RiskReturnSurfaceError("risk_research.return_read_axis_invalid")
        matrix: FloatArray | None = None
        cached = self._window_cache
        if cached is not None and cached.surface_hash == surface.surface_hash:
            try:
                start = cached.formation_sessions.index(formation_sessions[0])
            except ValueError:
                start = -1
            stop = start + len(formation_sessions)
            if start >= 0 and cached.formation_sessions[start:stop] == formation_sessions:
                matrix = cached.matrix[start:stop]
                matrix.setflags(write=False)
        if matrix is None:
            # A complete axis from verified chunks already names every stored session.
            complete = self._available_cache == (surface.surface_hash, formation_sessions)
            wanted = pa.array(formation_sessions, type=pa.date32())
            chunks = tuple(
                chunk
                for chunk in surface.chunks
                if chunk.first_formation_session <= formation_sessions[-1]
                and chunk.last_formation_session >= formation_sessions[0]
            )
            read = (
                self._read(chunk, ["formation_session", "listing_id", "open_total_return_log"])
                for chunk in chunks
            )
            tables = tuple(
                table
                if complete
                else table.filter(pc.is_in(table["formation_session"], value_set=wanted))
                for table in read
            )
            if not tables:
                raise RiskReturnSurfaceError("risk_research.return_read_empty")
            table = pa.concat_tables(tables).combine_chunks()
            listing_ids = surface.epoch.ordered_listing_ids
            row_indexes = pc.index_in(
                table["formation_session"], value_set=pa.array(formation_sessions, type=pa.date32())
            )
            column_indexes = pc.index_in(table["listing_id"], value_set=pa.array(listing_ids))
            if row_indexes.null_count or column_indexes.null_count:
                raise RiskReturnSurfaceError("risk_research.return_read_axis_mismatch")
            values = np.asarray(
                pc.cast(table.column("open_total_return_log"), pa.float64()).to_numpy(
                    zero_copy_only=False
                ),
                dtype=np.float64,
            )
            session_positions = {value: index for index, value in enumerate(formation_sessions)}
            listing_positions = {value: index for index, value in enumerate(listing_ids)}
            matrix = np.full(
                (len(formation_sessions), len(listing_positions)), np.nan, dtype=np.float64
            )
            positions = np.ravel_multi_index(
                (row_indexes.to_numpy(), column_indexes.to_numpy()), matrix.shape
            )
            if np.unique(positions).size != table.num_rows:
                raise RiskReturnSurfaceError("risk_research.return_read_duplicate")
            matrix.flat[positions] = values
            declared = {
                (session_positions[end], listing_positions[item.listing_id])
                for item in surface.omissions or ()
                for _start, end in item.pairs
                if end in session_positions
            }
            if (
                matrix.size - table.num_rows != len(declared)
                or any(np.isfinite(matrix[key]) for key in declared)
                or not np.isfinite(values).all()
            ):
                raise RiskReturnSurfaceError("risk_research.return_read_incomplete")
            matrix.setflags(write=False)
            if matrix.nbytes <= _READ_WINDOW_CACHE_CAP_BYTES:
                self._window_cache = _CachedReturnWindow(
                    surface_hash=surface.surface_hash,
                    formation_sessions=formation_sessions,
                    matrix=matrix,
                )
        if _mode == "prepare":
            return None
        if _mode == "window":
            requested = set(formation_sessions)
            excluded = {
                item.listing_id
                for item in surface.omissions or ()
                if any(end in requested for _start, end in item.pairs)
            }
            axis = surface.epoch.ordered_listing_ids
            selected = tuple(item for item in axis if item not in excluded)
            if not selected:
                raise RiskReturnSurfaceError("risk_research.return_read_empty")
            values = matrix[:, [index for index, item in enumerate(axis) if item not in excluded]]
            if not np.isfinite(values).all():
                raise RiskReturnSurfaceError("risk_research.return_read_incomplete")
            values.setflags(write=False)
            return RiskReturnWindow(
                selected, tuple(item for item in axis if item in excluded), values
            )
        if not np.isfinite(matrix).all():
            raise RiskReturnSurfaceError("risk_research.return_read_incomplete")
        return matrix

    def read_window(
        self, surface: CausalRiskReturnSurface, formation_sessions: tuple[date, ...]
    ) -> RiskReturnWindow:
        """Read a finite window, excluding listings with recorded gaps in it."""
        return self.read_sessions(surface, formation_sessions, _mode="window")

    def prepare_windows(
        self, surface: CausalRiskReturnSurface, formation_sessions: tuple[date, ...]
    ) -> None:
        """Verify and retain the bounded source for subsequent finite window reads."""
        self.read_sessions(surface, formation_sessions, _mode="prepare")


__all__ = [
    "CausalRiskReturnReader",
    "CausalRiskReturnSurfacePublisher",
    "RiskReturnArtifactStore",
    "RiskReturnClosure",
    "RiskReturnSurfaceError",
    "RiskReturnWindow",
    "derive_risk_return_rows",
]
