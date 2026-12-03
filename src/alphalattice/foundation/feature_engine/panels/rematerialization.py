"""Artifact-only clean-room rematerialization for historical Feature Panels."""

from __future__ import annotations

import json
import tempfile
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, cast

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from alphalattice.capabilities.quant.sector_history import SectorHistory, SectorReclassification
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.verified_facts import verified_file_digest
from alphalattice.foundation.feature_engine.contracts import (
    PANEL_ROW_IDENTITY_BY_BINDING,
    PANEL_ROW_IDENTITY_BY_CROSS_SECTION,
    FeaturePanelBinding,
)
from alphalattice.foundation.feature_engine.panels.artifacts import (
    PanelCompositionBinding,
    PanelYearKeyAxis,
    PreparedPanelChunk,
    panel_content_identity,
)
from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
    PanelClosureArtifactStore,
    ordered_key_hash,
    ordered_value_hash,
)
from alphalattice.foundation.feature_engine.panels.closure_contracts import (
    ExpectedPanelChunk,
    PanelAvailabilityClosure,
    PanelBaseValueClosureManifest,
    PanelDerivationRecipe,
    PanelRowReceiptAssignment,
    SectorRevisionMap,
)
from alphalattice.foundation.feature_engine.panels.identity import (
    CROSS_SECTION_IDENTITY_COLUMN,
    hash_panel_rows_with_recorded_axes,
    panel_chunk_hash,
    panel_schema_hash,
)
from alphalattice.foundation.feature_engine.panels.sector_classification import classified
from alphalattice.foundation.feature_engine.producers.preprocessing.catalog import (
    ROBUST_SECTOR_NEUTRAL_Z,
)
from alphalattice.foundation.feature_engine.producers.preprocessing.contracts import (
    PanelClipObservationRecord,
)
from alphalattice.foundation.feature_engine.producers.preprocessing.robust_cross_section import (
    PanelCrossSectionKernel,
    PanelMaterialization,
    allows_missing_source_rows,
    panel_ordered_members_identity,
)
from alphalattice.kernel.identity import blake3_filename, identity_blake3, tagged_blake3

if TYPE_CHECKING:
    import pandas as pd


class PanelRematerializationMismatch(ValueError):
    """A closure cannot reproduce its admitted Panel exactly."""


@dataclass(frozen=True)
class RematerializedChunkEvidence:
    """Record logical and physical parity evidence for one rebuilt chunk."""

    year: int
    row_count: int
    chunk_hash: str
    metadata_hash: str
    physical_digest: str
    byte_count: int


@dataclass(frozen=True)
class PanelRematerializationResult:
    """Report reconstructed Panel content and chunk parity."""

    snapshot_hash: str
    panel_content_hash: str
    chunks: tuple[RematerializedChunkEvidence, ...]
    logical_parity: bool
    physical_parity: bool


class ArtifactOnlyPanelRematerializer:
    """Rebuild a Panel using immutable closure artifacts and in-memory math only.

    Deliberately pinned to the frozen legacy transformation rather than resolved
    through the installed preprocessing catalog. Rematerialization exists to
    reproduce a Panel that already exists, so it must run the method that Panel
    was built by -- not whichever method is installed today. Resolving here
    would silently rebuild historical evidence under a newer recipe and call the
    result a reproduction.

    This is therefore *not* a general new-method executor, and a new
    preprocessing recipe must not be routed through it. New Panels are built by
    ``SectorNeutralPanelMaterializer``, which resolves the catalog.
    """

    LEGACY_FROZEN_RECIPE_ID = ROBUST_SECTOR_NEUTRAL_Z

    def __init__(self, *, resolver: ArtifactResolver, store: PanelClosureArtifactStore) -> None:
        """Read immutable closure artifacts through the resolver and store."""
        self._resolver = resolver
        self._store = store
        self._kernel = PanelCrossSectionKernel()

    def read_base_formula_values(
        self,
        recipe_hash: str,
        *,
        sessions: tuple[date, ...],
        listing_ids: tuple[str, ...],
        factor_ids: tuple[str, ...],
    ) -> pa.Table:
        """Read an identity-checked subset of the frozen pre-Panel Formula closure.

        The closure already is the durable owner of the Formula values used to
        materialize a Panel.  Downstream development methods sometimes need
        those values *before* the Panel's cross-sectional preprocessing (for
        example, to install a different fold-owned final scale).  Serving that
        surface here avoids making either Alpha or a Campaign a second decoder
        for ``base-values`` bit patterns and validity masks.

        This is read-only and deliberately takes a recipe identity rather than
        a filesystem path.  The recipe binds the catalog, axes and base closure;
        every value chunk is re-hashed by ``_load_base_year`` before release.
        """
        import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

        recipe = self._store.load_model(
            category="recipes", content_hash=recipe_hash, model=PanelDerivationRecipe
        )
        base = self._store.load_model(
            category="base-manifests",
            content_hash=recipe.base_closure_hash,
            model=PanelBaseValueClosureManifest,
        )
        if (
            base.catalog_hash != recipe.base_value_catalog_hash
            or not sessions
            or sessions != tuple(sorted(set(sessions)))
            or not set(sessions).issubset(recipe.sessions)
            or not listing_ids
            or listing_ids != tuple(sorted(set(listing_ids)))
            or set(listing_ids) != set(recipe.listing_ids)
            or not factor_ids
            or factor_ids != tuple(sorted(set(factor_ids)))
            or not set(factor_ids).issubset(recipe.factor_ids)
        ):
            raise PanelRematerializationMismatch("feature_panel.base_formula_request_invalid")
        frames = tuple(
            self._load_base_year(
                base=base,
                year=year,
                sessions=tuple(value for value in sessions if value.year == year),
                listing_ids=listing_ids,
                factor_ids=factor_ids,
                recipe=recipe,
            )
            for year in sorted({value.year for value in sessions})
        )
        frame = pd.concat(frames, ignore_index=True).sort_values(
            ["session_date", "listing_id"], kind="mergesort"
        )
        if len(frame) != recipe.expected_row_count(sessions):
            raise PanelRematerializationMismatch("feature_panel.base_closure_incomplete")
        return pa.Table.from_pandas(frame.reset_index(drop=True), preserve_index=False)

    def rematerialize(
        self,
        recipe_hash: str,
        *,
        progress: Callable[[int, int, int], object] | None = None,
    ) -> PanelRematerializationResult:
        """Rebuild a Panel from its frozen recipe and verify chunk parity."""
        recipe = self._store.load_model(
            category="recipes", content_hash=recipe_hash, model=PanelDerivationRecipe
        )
        base = self._store.load_model(
            category="base-manifests",
            content_hash=recipe.base_closure_hash,
            model=PanelBaseValueClosureManifest,
        )
        sector_map = self._store.load_model(
            category="sector-maps",
            content_hash=recipe.sector_map_hash,
            model=SectorRevisionMap,
        )
        availability = self._store.load_model(
            category="availability-manifests",
            content_hash=recipe.availability_closure_hash,
            model=PanelAvailabilityClosure,
        )
        receipts = self._store.load_model(
            category="row-receipt-manifests",
            content_hash=recipe.row_receipt_assignment_hash,
            model=PanelRowReceiptAssignment,
        )
        self._validate_children(recipe, base, sector_map, availability, receipts)
        availability_table = self._store.load_parquet(
            category="availability", reference=availability.artifact
        ).replace_schema_metadata(None)
        receipt_table = self._store.load_parquet(
            category="row-receipts", reference=receipts.artifact
        ).replace_schema_metadata(None)
        sector_history = recipe_sector_history(recipe, sector_map)
        binding = FeaturePanelBinding.create(
            manifest_revision=recipe.manifest_revision,
            sector_revision=recipe.sector_revision,
            catalog_hash=recipe.catalog_hash,
            spy_revision=recipe.spy_revision,
            policy_hash=recipe.policy_hash,
        )
        if binding.panel_binding_hash != recipe.panel_binding_hash:
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")
        prepared: list[PreparedPanelChunk] = []
        evidence: list[RematerializedChunkEvidence] = []
        temporary_paths: dict[str, Path] = {}
        replays = _Replays(_receipt_groups(availability_table))
        with tempfile.TemporaryDirectory(prefix="panel-rematerialization-") as directory:
            temp_root = Path(directory)
            for expected in recipe.expected_chunks:
                rows, actual_availability = self._rematerialize_year(
                    recipe=recipe,
                    base=base,
                    chunk=expected,
                    sector_history=sector_history,
                    replays=replays,
                )
                self._verify_availability(
                    bounds=expected.bounds,
                    actual=actual_availability,
                    frozen=availability_table,
                )
                raw = self._attach_frozen_receipts(
                    rows=rows,
                    receipt_table=receipt_table,
                    bounds=expected.bounds,
                    factor_ids=recipe.factor_ids,
                )
                if recipe.identity_basis == PANEL_ROW_IDENTITY_BY_CROSS_SECTION:
                    # Each row binds its session's recorded cross-section; the
                    # provenance columns are the writer's, which a reused
                    # partition records as its origin binding's revisions.
                    origin = expected.origin_binding_hash or recipe.panel_binding_hash
                    manifest_revision, sector_revision, _spy = recipe.origin_revisions(origin)
                    dates = raw["session_date"].combine_chunks().dictionary_encode()
                    identities = pa.array(
                        [
                            recipe.cross_section_identity(session)
                            for session in dates.dictionary.to_pylist()
                        ],
                        type=pa.string(),
                    )
                    raw = raw.append_column(
                        CROSS_SECTION_IDENTITY_COLUMN, pc.take(identities, dates.indices)
                    )
                else:
                    manifest_revision = recipe.manifest_revision
                    sector_revision = recipe.sector_revision
                hashed = hash_panel_rows_with_recorded_axes(
                    raw,
                    manifest_revision=manifest_revision,
                    sector_revision=sector_revision,
                    catalog_hash=recipe.catalog_hash,
                    policy_hash=recipe.policy_hash,
                    row_hash_factor_ids=recipe.row_hash_factor_ids,
                    output_factor_ids=recipe.factor_ids,
                    identity_basis=recipe.identity_basis,
                )
                if hashed.num_rows != expected.row_count:
                    raise PanelRematerializationMismatch(
                        "feature_panel.rematerialization_content_mismatch"
                    )
                schema_hash = panel_schema_hash(hashed.schema)
                # The chunk was hashed and written by the build whose binding
                # the recipe records as its origin -- the snapshot's own unless
                # the snapshot reused the partition from an earlier build.
                origin_binding = expected.origin_binding_hash or recipe.panel_binding_hash
                chunk_hash = _chunk_identity(hashed, origin_binding, expected)
                if schema_hash != recipe.schema_hash or chunk_hash != expected.chunk_hash:
                    raise PanelRematerializationMismatch(
                        "feature_panel.rematerialization_content_mismatch"
                    )
                metadata = {
                    b"alphalattice.snapshot_kind": b"FeaturePanelChunk",
                    b"alphalattice.chunk_hash": chunk_hash.encode("ascii"),
                    b"alphalattice.panel_binding_hash": origin_binding.encode("ascii"),
                    **_calendar(expected),
                    b"alphalattice.schema_hash": schema_hash.encode("ascii"),
                }
                output = temp_root / f"{blake3_filename(expected.chunk_hash)}.parquet"
                pq.write_table(hashed.replace_schema_metadata(metadata), output, compression="zstd")
                physical_sha = verified_file_digest(
                    output
                )  # a temporary file: read once, never kept
                metadata_hash = _metadata_hash(output)
                if metadata_hash != expected.metadata_hash:
                    raise PanelRematerializationMismatch(
                        "feature_panel.rematerialization_physical_mismatch"
                    )
                if (
                    physical_sha != expected.physical_digest
                    or output.stat().st_size != expected.byte_count
                ):
                    raise PanelRematerializationMismatch(
                        "feature_panel.rematerialization_physical_mismatch"
                    )
                temporary_paths[chunk_hash] = output
                prepared.append(
                    PreparedPanelChunk(
                        year=expected.year,
                        first_session=expected.first_session,
                        last_session=expected.last_session,
                        row_count=expected.row_count,
                        chunk_hash=chunk_hash,
                        metadata_hash=metadata_hash,
                        uri=f"temporary://{expected.year}",
                    )
                )
                evidence.append(
                    RematerializedChunkEvidence(
                        year=expected.year,
                        row_count=hashed.num_rows,
                        chunk_hash=chunk_hash,
                        metadata_hash=metadata_hash,
                        physical_digest=physical_sha,
                        byte_count=output.stat().st_size,
                    )
                )
                if progress is not None:
                    progress(len(evidence), len(recipe.expected_chunks), expected.year)
            content = panel_content_identity(
                binding=PanelCompositionBinding(
                    manifest_revision=recipe.manifest_revision,
                    sector_revision=recipe.sector_revision,
                    catalog_hash=recipe.catalog_hash,
                    policy_hash=recipe.policy_hash,
                    panel_binding_hash=recipe.panel_binding_hash,
                    history_start=recipe.history_start,
                    as_of_session=recipe.as_of_session,
                    # The current composition contract has a sorted factor
                    # axis. Historical physical order was already replayed for
                    # row hashes, and factor IDs are not part of this legacy
                    # panel-content digest preamble.
                    factor_ids=tuple(sorted(recipe.factor_ids)),
                    row_identity_basis=recipe.identity_basis,
                ),
                chunks=prepared,
                load_table=lambda chunk: pq.read_table(
                    temporary_paths[chunk.chunk_hash]
                ).replace_schema_metadata(None),
                availability=availability_table,
            )
            if content.panel_content_hash != recipe.panel_content_hash:
                raise PanelRematerializationMismatch(
                    "feature_panel.rematerialization_content_mismatch"
                )
        return PanelRematerializationResult(
            snapshot_hash=recipe.snapshot_hash,
            panel_content_hash=recipe.panel_content_hash,
            chunks=tuple(evidence),
            logical_parity=True,
            physical_parity=True,
        )

    def base_closure_probe_matches(self, recipe: PanelDerivationRecipe) -> bool:
        """Check bounded frozen receipts before admitting a recipe's base source.

        A catalog hash alone cannot recover values that were overwritten by a
        later correction within the same generation. The probe is artifact-only
        and replays the earliest frozen materialization receipt group and
        every group that wrote a cell of the latest session; a whole group
        must re-derive its receipt, a partially superseded one must match
        its retained cells one by one. Full chunk parity remains the
        publication authority.
        """
        base = self._store.load_model(
            category="base-manifests",
            content_hash=recipe.base_closure_hash,
            model=PanelBaseValueClosureManifest,
        )
        sector_map = self._store.load_model(
            category="sector-maps",
            content_hash=recipe.sector_map_hash,
            model=SectorRevisionMap,
        )
        availability = self._store.load_model(
            category="availability-manifests",
            content_hash=recipe.availability_closure_hash,
            model=PanelAvailabilityClosure,
        )
        if base.catalog_hash != recipe.base_value_catalog_hash:
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")
        frozen = self._store.load_parquet(
            category="availability", reference=availability.artifact
        ).replace_schema_metadata(None)
        ordered = sorted(_receipt_groups(frozen).items(), key=lambda item: (item[1][0][0], item[0]))
        # The earliest group, plus every group holding a cell of the latest
        # session: a correction's lookback lands there, so the batch that
        # wrote the newest cells is checked whether or not it also owns the
        # latest first session, and a partially superseded batch does not
        # stand in for the batch that superseded it.
        latest_session = pc.max(frozen["session_date"]).as_py()
        selected = [ordered[0]] + [
            group for group in ordered[1:] if group[1][0][-1] == latest_session
        ]
        sector_history = recipe_sector_history(recipe, sector_map)
        cache: OrderedDict[int, pd.DataFrame] = OrderedDict()
        try:
            for receipt_hash, (_, receipt_rows) in selected:
                materialization = self._materialize_receipt(
                    recipe=recipe,
                    base=base,
                    receipt_rows=receipt_rows,
                    sector_history=sector_history,
                    binding=self._receipt_binding(recipe, receipt_rows),
                    base_cache=cache,
                )
                self._verify_receipt_group(
                    receipt_hash,
                    receipt_rows,
                    materialization=materialization,
                    whole=self._group_is_whole(receipt_hash, receipt_rows),
                )
        except PanelRematerializationMismatch:
            return False
        return True

    def _group_is_whole(self, receipt_hash: str, receipt_rows: pa.Table) -> bool:
        """Whether the closure attributes to a receipt every cell its batch measured.

        A batch receipt hashes the availability of the whole batch, so it
        re-derives only from the whole batch. A later build that recomputed
        some of a batch's cells (a correction reaching a few factors of a few
        sessions in a reused year) left the receipt owning the rest, and the
        rest cannot re-derive a receipt that also covered what was replaced;
        those cells are verified one by one against the frozen availability
        and through the chunk's row identities instead. The batch's scope is
        its clip-observation record, persisted under the receipt by the build
        that ran it: every retained cell must lie inside that scope -- a row
        the batch never measured cannot belong to it, whatever the count --
        and the group is whole exactly when the scope is fully retained. A
        receipt without a record predates partition reuse; nothing then
        superseded part of a batch except a same-day retry, and such a group
        must re-derive its receipt as it always had to.
        """
        record = self._receipt_observation(receipt_hash, receipt_rows)
        if record is None:
            return True
        return cast(int, receipt_rows.num_rows) == len(record.sessions) * len(record.factor_ids)

    def _receipt_observation(
        self, receipt_hash: str, receipt_rows: pa.Table
    ) -> PanelClipObservationRecord | None:
        """One reader verifies that every attributed cell belongs to its batch."""
        payload = self._resolver.load_panel_clip_observation(receipt_hash)
        if payload is None:
            return None
        record = PanelClipObservationRecord.model_validate(payload)
        if record.receipt_hash != receipt_hash:
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")
        dates = pc.cast(receipt_rows["session_date"], pa.string())
        in_scope = pc.and_(
            pc.is_in(dates, value_set=pa.array(record.sessions, type=pa.string())),
            pc.is_in(
                receipt_rows["factor_id"], value_set=pa.array(record.factor_ids, type=pa.string())
            ),
        )
        if (
            not pc.all(in_scope).as_py()
            or receipt_rows.group_by(["session_date", "factor_id"], use_threads=False)
            .aggregate([])
            .num_rows
            != receipt_rows.num_rows
        ):
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")
        return record

    def _verify_receipt_group(
        self,
        receipt_hash: str,
        receipt_rows: pa.Table,
        *,
        materialization: PanelMaterialization,
        whole: bool,
    ) -> None:
        """A whole group re-derives its receipt; a partial one matches cell by cell."""
        if whole:
            if materialization.receipt_hash != receipt_hash:
                raise PanelRematerializationMismatch(
                    "feature_panel.rematerialization_content_mismatch"
                )
            return
        self._verifyavailability_rows(
            expected=availability_rows(receipt_rows), actual=materialization.availability
        )

    @staticmethod
    def _receipt_binding(
        recipe: PanelDerivationRecipe, receipt_rows: pa.Table
    ) -> FeaturePanelBinding:
        """The exact binding one materialization batch ran under.

        A batch receipt hashes the binding and the availability it produced,
        and every availability row carries that binding. A snapshot that
        reuses partitions holds batches of several builds, so the binding is
        read from the group's own rows and rebuilt from the recipe's recorded
        origins, under the catalog the origin records when it is another;
        a group whose rows disagree, or whose binding no origin
        explains, cannot be replayed.
        """
        binding_hashes = pc.unique(receipt_rows["panel_binding_hash"])
        if len(binding_hashes) != 1 or binding_hashes.null_count:
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")
        binding_hash = str(binding_hashes[0].as_py())
        try:
            manifest_revision, sector_revision, spy_revision = recipe.origin_revisions(binding_hash)
            catalog_hash = recipe.origin_catalog_hash(binding_hash)
        except ValueError as exc:
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch") from exc
        binding = FeaturePanelBinding.create(
            manifest_revision=manifest_revision,
            sector_revision=sector_revision,
            catalog_hash=catalog_hash,
            spy_revision=spy_revision,
            policy_hash=recipe.policy_hash,
        )
        if binding.panel_binding_hash != binding_hash:
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")
        return binding

    def _rematerialize_year(
        self,
        *,
        recipe: PanelDerivationRecipe,
        base: PanelBaseValueClosureManifest,
        chunk: ExpectedPanelChunk,
        sector_history: SectorHistory,
        replays: _Replays,
    ) -> tuple[pd.DataFrame, list[dict[str, object]]]:
        import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

        year_sessions = tuple(s for s in recipe.sessions if chunk.holds(s))
        axis = PanelYearKeyAxis.from_members(
            year_sessions,
            tuple(sorted(recipe.listing_ids)),
            (lambda session: tuple(sorted(recipe.members(session)))) if recipe.membership else None,
        )
        factor_values: dict[str, np.ndarray] = {
            factor_id: np.full(len(axis.keys), np.nan, dtype=float)
            for factor_id in recipe.factor_ids
        }
        actual_availability: list[dict[str, object]] = []
        for receipt_hash, (receipt_sessions, receipt_rows) in replays.groups.items():
            selected = tuple(s for s in receipt_sessions if chunk.holds(s))
            if not selected:
                continue
            # The cells the closure attributes to this receipt. A group
            # another batch partially superseded is replayed over its own
            # sessions and factors, and only the cells it still owns are
            # taken from that replay; the rest belong to the later batch.
            covered = receipt_rows.filter(_within(receipt_rows["session_date"], chunk.bounds))
            factor_ids = tuple(str(factor.as_py()) for factor in pc.unique(covered["factor_id"]))
            replay = replays.done.get(receipt_hash)
            if replay is None:
                materialization = self._materialize_receipt(
                    recipe=recipe,
                    base=base,
                    receipt_rows=receipt_rows,
                    sector_history=sector_history,
                    binding=self._receipt_binding(recipe, receipt_rows),
                    base_cache=replays.base_cache,
                )
                self._verify_receipt_group(
                    receipt_hash,
                    receipt_rows,
                    materialization=materialization,
                    whole=self._group_is_whole(receipt_hash, receipt_rows),
                )
                replay_keys = pa.table(
                    {
                        "session_date": pc.cast(
                            pa.array(materialization.rows["session_date"]), pa.date32()
                        ),
                        "listing_id": pa.array(
                            materialization.rows["listing_id"], type=pa.string()
                        ),
                    }
                )
                replay = replays.done[receipt_hash] = (materialization, replay_keys)
            materialization, replay_keys = replay
            row_sessions = replay_keys["session_date"]
            targets = axis.positions(replay_keys)
            owned: dict[str, set[str]] = {}
            for factor_id in factor_ids:
                owned_sessions = (
                    covered["session_date"]
                    .filter(pc.equal(covered["factor_id"], factor_id))
                    .combine_chunks()
                )
                owned[factor_id] = {str(day.as_py()) for day in owned_sessions}
                take = pc.is_in(row_sessions, value_set=owned_sessions).to_numpy(
                    zero_copy_only=False
                )
                if (targets[take] < 0).any():
                    raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")
                factor_values[factor_id][targets[take]] = materialization.rows[
                    factor_id
                ].to_numpy()[take]
            for item in materialization.availability:
                sessions = owned.get(str(item["factor_id"]))
                if sessions is not None and str(item["session_date"]) in sessions:
                    actual_availability.append(item)
        days, listings = axis.columns()
        rows = pd.DataFrame(
            {
                "listing_id": listings.to_numpy(zero_copy_only=False),
                "session_date": pc.cast(days, pa.string()).to_numpy(zero_copy_only=False),
                **factor_values,
            }
        )
        if not actual_availability:
            raise PanelRematerializationMismatch("feature_panel.base_closure_incomplete")
        replays.release(through=chunk.last_session)
        return rows, actual_availability

    def _materialize_receipt(
        self,
        *,
        recipe: PanelDerivationRecipe,
        base: PanelBaseValueClosureManifest,
        receipt_rows: pa.Table,
        sector_history: SectorHistory,
        binding: FeaturePanelBinding,
        base_cache: OrderedDict[int, pd.DataFrame],
    ) -> PanelMaterialization:
        import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

        receipt_sessions = tuple(
            sorted(day.as_py() for day in pc.unique(receipt_rows["session_date"]))
        )
        # A build materializes one run of one Sector map at a time, so each receipt's
        # sessions read one map; a receipt across a reclassification is not one this build made.
        runs = sector_history.runs(receipt_sessions)
        if len(runs) != 1:
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")
        sector_by_listing_id = runs[0][1]
        receipt_factors = tuple(
            sorted(str(factor.as_py()) for factor in pc.unique(receipt_rows["factor_id"]))
        )
        legacy_layout = self._legacy_replay_layout(recipe, receipt_rows, binding)
        frame_parts: list[pd.DataFrame] = []
        for batch_year in sorted({session.year for session in receipt_sessions}):
            batch_sessions = tuple(
                session for session in receipt_sessions if session.year == batch_year
            )
            source = self._cached_base_year(
                cache=base_cache,
                base=base,
                recipe=recipe,
                year=batch_year,
            )
            frame_parts.append(source.loc[source["session_date"].isin(batch_sessions)])
        return self._kernel.materialize(
            feature_rows=pd.concat(frame_parts, ignore_index=True),
            active_listing_ids=recipe.listing_ids,
            sector_by_listing_id=sector_by_listing_id,
            factor_ids=receipt_factors,
            binding=binding,
            legacy_epoch_session_counts=legacy_layout,
            members_by_session=(
                {session: recipe.members(session) for session in receipt_sessions}
                if recipe.membership is not None
                else None
            ),
            source_exclusions_by_session=(
                {
                    session: tuple(
                        sorted(
                            {
                                item.listing_id
                                for item in recipe.membership.source_exclusions
                                if item.first_session <= session <= item.last_session
                                and item.listing_id in recipe.members(session)
                            }
                        )
                    )
                    for session in receipt_sessions
                }
                if recipe.membership is not None and recipe.membership.source_exclusions
                else None
            ),
        )

    def _legacy_replay_layout(
        self,
        recipe: PanelDerivationRecipe,
        rows: pa.Table,
        binding: FeaturePanelBinding,
    ) -> dict[date, int] | None:
        """Recover numerical row layout from a bound batch, not the retained slice."""
        if allows_missing_source_rows(binding.policy_hash):
            return None
        receipts = pc.unique(rows["materialization_receipt_hash"])
        if len(receipts) != 1 or receipts.null_count:
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")
        receipt = str(receipts[0].as_py())
        record = self._receipt_observation(receipt, rows)
        if record is None:
            return None  # Historical whole-receipt verification still must pass.
        if record.panel_binding_hash != binding.panel_binding_hash:
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")
        try:
            dates = tuple(date.fromisoformat(day) for day in record.sessions)
        except ValueError as exc:
            raise PanelRematerializationMismatch(
                "feature_panel.legacy_replay_layout_unproven"
            ) from exc
        retained = {day.as_py() for day in pc.unique(rows["session_date"])}
        try:
            members = [recipe.members(day) for day in dates]
        except KeyError as exc:
            raise PanelRematerializationMismatch(
                "feature_panel.legacy_replay_layout_unproven"
            ) from exc
        epochs: list[tuple[int, int, tuple[str, ...]]] = []
        start = 0
        for end in range(1, len(dates) + 1):
            if end == len(dates) or members[end] != members[start]:
                epochs.append((start, end, members[start]))
                start = end
        # A later recipe can have a wider coverage union. Reconstruct possible
        # historical unions from its recorded epochs and require an exact match
        # to the batch's axis identity. No numerical trial or guessed roster.
        axes = {recipe.listing_ids}
        if len(epochs) == 1:
            axes.add(members[0])
        if recipe.membership is not None:
            union: set[str] = set()
            for epoch in recipe.membership.epochs:
                union.update(recipe.members(epoch.first_session))
                axes.add(tuple(name for name in recipe.listing_ids if name in union))
        identities = set()
        for axis in axes:
            positions = {name: i for i, name in enumerate(axis)}
            if any(set(names) - positions.keys() for _, _, names in epochs):
                continue
            identities.add(
                panel_ordered_members_identity(
                    axis,
                    dates,
                    tuple(
                        (a, b, np.asarray([positions[name] for name in names], dtype=np.int64))
                        for a, b, names in epochs
                    ),
                    uniform=all(names == axis for _, _, names in epochs),
                )
            )
        if record.ordered_listing_ids_hash not in identities:
            raise PanelRematerializationMismatch("feature_panel.legacy_replay_layout_unproven")
        return {
            day: stop - begin
            for begin, stop, _ in epochs
            for day in dates[begin:stop]
            if day in retained
        }

    def _cached_base_year(
        self,
        *,
        cache: OrderedDict[int, pd.DataFrame],
        base: PanelBaseValueClosureManifest,
        recipe: PanelDerivationRecipe,
        year: int,
    ) -> pd.DataFrame:
        import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

        if year in cache:
            frame = cache.pop(year)
            cache[year] = frame
            return frame
        sessions = tuple(session for session in recipe.sessions if session.year == year)
        frame = self._load_base_year(
            base=base,
            year=year,
            sessions=sessions,
            listing_ids=recipe.listing_ids,
            factor_ids=recipe.factor_ids,
            recipe=recipe,
        )
        frame["session_date"] = pd.to_datetime(frame["session_date"]).dt.date
        cache[year] = frame
        while len(cache) > 3:
            cache.popitem(last=False)
        return frame

    def _load_base_year(
        self,
        *,
        base: PanelBaseValueClosureManifest,
        year: int,
        sessions: tuple[date, ...],
        listing_ids: tuple[str, ...],
        factor_ids: tuple[str, ...],
        recipe: PanelDerivationRecipe,
    ) -> pd.DataFrame:
        import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

        key_descriptor = next((item for item in base.key_chunks if item.year == year), None)
        if key_descriptor is None:
            raise PanelRematerializationMismatch("feature_panel.base_closure_incomplete")
        keys = self._store.load_parquet(
            category="base-keys", reference=key_descriptor.artifact
        ).replace_schema_metadata(None)
        if ordered_key_hash(keys) != key_descriptor.key_hash:
            raise PanelRematerializationMismatch("feature_panel.base_closure_incomplete")
        mask = pc.and_(
            pc.is_in(keys.column("session_date"), value_set=pa.array(sessions, type=pa.date32())),
            pc.is_in(keys.column("listing_id"), value_set=pa.array(listing_ids)),
        )
        filtered_keys = keys.filter(mask)
        # The closure holds each session's members (the dense grid under the
        # binding rule); the requested listings must be the recipe's axis.
        expected_rows = recipe.expected_row_count(sessions)
        if set(listing_ids) != set(recipe.listing_ids) or filtered_keys.num_rows != expected_rows:
            raise PanelRematerializationMismatch("feature_panel.base_closure_incomplete")
        frame = filtered_keys.to_pandas()
        absent_positions: np.ndarray = np.zeros(len(frame), dtype=bool)
        if base.absent_source_keys is not None:
            absent = self._store.load_parquet(
                category="base-keys", reference=base.absent_source_keys
            ).replace_schema_metadata(None)
            if absent.column_names != ["session_date", "listing_id"]:
                raise PanelRematerializationMismatch("feature_panel.base_absence_axis_invalid")
            days, listings = (column.combine_chunks() for column in absent.columns)
            years = pc.year(days)
            known_years = pa.array([item.year for item in base.key_chunks], type=years.type)
            if (
                not _ordered_keys(days, listings)
                or pc.any(pc.invert(pc.is_in(years, value_set=known_years))).as_py()
            ):
                raise PanelRematerializationMismatch("feature_panel.base_absence_axis_invalid")
            year_absences = absent.filter(pc.equal(pc.year(absent["session_date"]), year))
            if year_absences.join(
                keys, keys=["session_date", "listing_id"], join_type="left anti"
            ).num_rows:
                raise PanelRematerializationMismatch("feature_panel.base_absence_axis_invalid")
            if ordered_key_hash(absent) != base.absent_source_keys.content_hash:
                raise PanelRematerializationMismatch("feature_panel.base_absence_identity_mismatch")
            present_positions = filtered_keys.append_column(
                "_position", pa.array(np.arange(len(frame)))
            )
            matching = present_positions.join(
                year_absences, keys=["session_date", "listing_id"], join_type="left semi"
            )
            absent_positions[matching["_position"].to_numpy(zero_copy_only=False)] = True
            if absent_positions.any() and not allows_missing_source_rows(recipe.policy_hash):
                raise PanelRematerializationMismatch("feature_panel.legacy_base_source_missing")
        for factor_id in factor_ids:
            descriptor = next(
                (
                    item
                    for item in base.value_chunks
                    if item.year == year and item.factor_id == factor_id
                ),
                None,
            )
            if descriptor is None or descriptor.key_hash != key_descriptor.key_hash:
                raise PanelRematerializationMismatch("feature_panel.base_closure_incomplete")
            table = self._store.load_parquet(
                category="base-values", reference=descriptor.artifact
            ).replace_schema_metadata(None)
            bits = table.column("value_bits").combine_chunks().to_numpy(zero_copy_only=False)
            valid = table.column("is_valid").combine_chunks().to_numpy(zero_copy_only=False)
            values = np.asarray(bits, dtype="<u8").view("<f8")
            if (
                ordered_value_hash(
                    factor_id=factor_id,
                    key_hash=descriptor.key_hash,
                    values=values,
                    valid=np.asarray(valid, dtype=np.bool_),
                )
                != descriptor.value_hash
            ):
                raise PanelRematerializationMismatch("feature_panel.base_closure_incomplete")
            filtered_values = values[np.asarray(mask.to_numpy(zero_copy_only=False), dtype=bool)]
            filtered_valid = np.asarray(valid, dtype=bool)[
                np.asarray(mask.to_numpy(zero_copy_only=False), dtype=bool)
            ]
            if filtered_valid[absent_positions].any():
                raise PanelRematerializationMismatch("feature_panel.base_absence_has_value")
            restored = filtered_values.copy()
            restored[~filtered_valid] = np.nan
            frame[factor_id] = restored
        return cast(pd.DataFrame, frame)

    @staticmethod
    def _attach_frozen_receipts(
        *,
        rows: pd.DataFrame,
        receipt_table: pa.Table,
        bounds: tuple[date, date],
        factor_ids: tuple[str, ...],
    ) -> pa.Table:
        import pandas as pd  # lazy: pandas loads where it is used, not at the Host's start

        mask = _within(receipt_table.column("session_date"), bounds)
        receipts = receipt_table.filter(mask).to_pandas()
        receipts["session_date"] = pd.to_datetime(receipts["session_date"]).dt.date
        frame = rows.copy()
        frame["session_date"] = pd.to_datetime(frame["session_date"]).dt.date
        merged = frame.merge(
            receipts,
            on=["session_date", "listing_id"],
            how="left",
            validate="one_to_one",
        )
        if merged["materialization_receipt_hash"].isna().any():
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")
        columns = [
            "session_date",
            "listing_id",
            "materialization_receipt_hash",
            *factor_ids,
        ]
        return pa.Table.from_pandas(merged.loc[:, columns], preserve_index=False)

    @staticmethod
    def _verify_availability(
        *, bounds: tuple[date, date], actual: list[dict[str, object]], frozen: pa.Table
    ) -> None:
        mask = _within(frozen.column("session_date"), bounds)
        ArtifactOnlyPanelRematerializer._verifyavailability_rows(
            expected=availability_rows(frozen.filter(mask)), actual=actual
        )

    @staticmethod
    def _verifyavailability_rows(
        *, expected: list[dict[str, object]], actual: list[dict[str, object]]
    ) -> None:
        """Every frozen availability row must be reproduced, field by field, by the replay."""
        actual_by_key = {
            (str(item["session_date"]), str(item["factor_id"])): item for item in actual
        }
        fields = (
            "universe_size",
            "computed_count",
            "coverage",
            "winsor_lower",
            "winsor_upper",
            "residual_median",
            "residual_mad",
            "status",
            "reason",
            "small_sector_warning",
        )
        expected_keys = {(str(item["session_date"]), str(item["factor_id"])) for item in expected}
        if len(expected_keys) != len(expected) or not expected_keys.issubset(actual_by_key):
            raise PanelRematerializationMismatch("feature_panel.rematerialization_content_mismatch")
        for item in expected:
            key = (str(item["session_date"]), str(item["factor_id"]))
            observed = actual_by_key.get(key)
            if observed is None or any(observed[field] != item[field] for field in fields):
                raise PanelRematerializationMismatch(
                    "feature_panel.rematerialization_content_mismatch"
                )
            if observed["sector_counts"] != json.loads(str(item["sector_counts_json"])):
                raise PanelRematerializationMismatch(
                    "feature_panel.rematerialization_content_mismatch"
                )
            observed_names = cast(tuple[str, ...], observed["small_sector_names"])
            if list(observed_names) != json.loads(str(item["small_sector_names_json"])):
                raise PanelRematerializationMismatch(
                    "feature_panel.rematerialization_content_mismatch"
                )

    @staticmethod
    def _validate_children(
        recipe: PanelDerivationRecipe,
        base: PanelBaseValueClosureManifest,
        sector_map: SectorRevisionMap,
        availability: PanelAvailabilityClosure,
        receipts: PanelRowReceiptAssignment,
    ) -> None:
        # The map's manifest is the one its revision was derived for. Under
        # the binding rule that is the recipe's; under the cross-section rule
        # a snapshot keeps its sector revision across manifests until the map
        # is next refreshed, so only the revision must agree.
        if (
            base.catalog_hash != recipe.base_value_catalog_hash
            or sector_map.sector_revision != recipe.sector_revision
            or (
                recipe.identity_basis == PANEL_ROW_IDENTITY_BY_BINDING
                and sector_map.manifest_revision != recipe.manifest_revision
            )
            or availability.panel_binding_hash != recipe.panel_binding_hash
            or receipts.panel_content_hash != recipe.panel_content_hash
        ):
            raise PanelRematerializationMismatch("feature_panel.recipe_input_mismatch")


def availability_rows(table: pa.Table) -> list[dict[str, object]]:
    return cast(list[dict[str, object]], table.to_pylist())


def _metadata_hash(path: Path) -> str:
    metadata = pq.ParquetFile(path).schema_arrow.metadata or {}
    normalized = {
        key.decode("utf-8"): value.decode("utf-8") for key, value in sorted(metadata.items())
    }
    payload = json.dumps(normalized, sort_keys=True, separators=(",", ":"))
    return tagged_blake3(identity_blake3(payload.encode("utf-8")))


def recipe_sector_history(
    recipe: PanelDerivationRecipe, sector_map: SectorRevisionMap
) -> SectorHistory:
    """The Sector each session of a recipe read: its map, then its reclassifications.

    Args:
        recipe: The Panel's derivation recipe; its reclassifications are its record.
        sector_map: The map the recipe names.

    Returns:
        The history over the map's listings.
    """
    return SectorHistory(
        current_revision=recipe.sector_revision,
        current={item.listing_id: item.sector_name for item in classified(sector_map)},
        reclassifications=tuple(
            SectorReclassification(
                listing_id=item.listing_id,
                effective_session=item.effective_session,
                prior_sector=item.prior_sector,
                sector=item.sector,
            )
            for item in recipe.sector_reclassifications or ()
        ),
    )


__all__ = [
    "ArtifactOnlyPanelRematerializer",
    "PanelRematerializationMismatch",
    "PanelRematerializationResult",
    "RematerializedChunkEvidence",
    "recipe_sector_history",
]


def _ordered_keys(days: pa.Array, listings: pa.Array) -> bool:
    """Check strict ascending key order, including duplicates, with Arrow comparisons."""
    if days.null_count or listings.null_count:
        return False
    if len(days) <= 1:
        return True
    earlier, later = days.slice(0, len(days) - 1), days.slice(1)
    in_order = pc.or_(
        pc.less(earlier, later),
        pc.and_(
            pc.equal(earlier, later),
            pc.less(listings.slice(0, len(listings) - 1), listings.slice(1)),
        ),
    )
    return bool(pc.all(in_order).as_py())


def _within(column: pa.ChunkedArray, bounds: tuple[date, date]) -> pa.ChunkedArray:
    """The rows of a session column inside a chunk's own session range."""
    as_dates = pc.cast(column, pa.date32())
    return pc.and_(
        pc.greater_equal(as_dates, pa.scalar(bounds[0], pa.date32())),
        pc.less_equal(as_dates, pa.scalar(bounds[1], pa.date32())),
    )


def _calendar(chunk: ExpectedPanelChunk) -> dict[bytes, bytes]:
    """A chunk file's calendar footer: its year, and its part when it holds one."""
    found = {b"alphalattice.calendar_year": str(chunk.year).encode("ascii")}
    if chunk.part:
        found[b"alphalattice.calendar_part"] = str(chunk.part).encode("ascii")
    return found


def _chunk_identity(hashed: pa.Table, origin_binding: str, chunk: ExpectedPanelChunk) -> str:
    """The chunk's identity under the binding that wrote it, with its part when it holds one."""
    return panel_chunk_hash(
        hashed, panel_binding_hash=origin_binding, year=chunk.year, part=chunk.span[1]
    )


_ReceiptGroup = tuple[tuple[date, ...], pa.Table]
"""A receipt's frozen availability rows and the sessions they hold, in order."""


@dataclass
class _Replays:
    """Each receipt's frozen group, read once, and its replay while a later chunk reaches it."""

    groups: dict[str, _ReceiptGroup]
    base_cache: OrderedDict[int, pd.DataFrame] = field(default_factory=OrderedDict)
    done: dict[str, tuple[PanelMaterialization, pa.Table]] = field(default_factory=dict)

    def release(self, *, through: date) -> None:
        """Drop the replays no chunk after ``through`` reaches."""
        for receipt_hash in [h for h in self.done if self.groups[h][0][-1] <= through]:
            del self.done[receipt_hash]


def _receipt_groups(availability_table: pa.Table) -> dict[str, _ReceiptGroup]:
    """The frozen availability grouped by the receipt that wrote it, in receipt order."""
    field = "materialization_receipt_hash"
    ordered = availability_table.sort_by([(field, "ascending")])
    runs = pc.run_end_encode(ordered[field].combine_chunks())
    groups: dict[str, _ReceiptGroup] = {}
    start = 0
    for receipt_hash, stop in zip(runs.values.to_pylist(), runs.run_ends.to_pylist(), strict=True):
        rows = ordered.slice(start, stop - start)
        days = pc.unique(rows["session_date"])
        groups[str(receipt_hash)] = (tuple(sorted(days.to_pylist())), rows)
        start = stop
    return groups
