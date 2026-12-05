"""The Data Operations surfaces as 0.2.10 kept them: each chunk a Parquet file under its store.

0.2.10 wrote every Risk return, tradability and session mark chunk as zstd Parquet beside its
manifest; this release admits the rows to the catalog. A workspace a test builds with these files
is a 0.2.10 workspace, read by any data root the way the product reads one, and a test that builds
without a Host records its chunks in a history of the workspace's own.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from alphalattice.capabilities.portfolio_inputs.tradability.contracts import (
    TradabilitySurfaceChunk,
)
from alphalattice.capabilities.portfolio_inputs.tradability.surface import TradabilityArtifactStore
from alphalattice.control.workspace_runtime.artifacts import artifact_metadata_hash
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.panel_storage import (
    PanelArtifactResolver,
    PublishedPanelChunk,
    open_panel_chunk_file,
)
from alphalattice.foundation.market_data_ops.publication.session_marks import (
    SessionMarkArtifactStore,
    SessionMarkChunk,
)
from alphalattice.investment.risk_research.contracts import CausalRiskReturnChunk
from alphalattice.investment.risk_research.surfaces.returns import RiskReturnArtifactStore
from alphalattice.kernel.identity import blake3_filename


@contextmanager
def surface_history(workspace: Path) -> Iterator[None]:
    """A history to admit surface chunks in: this process's while its Host records, else one of
    `workspace`'s own on a data root beside it, closed when the block ends."""
    if history.recording():
        yield
        return
    with history.own_root(workspace.parent / f"{workspace.name}.surfaces-root") as root:
        history.open_history(f"surfaces-{uuid4().hex[:12]}", workspace.name, workspace, root)
        yield


def _write(target: Path, table: pa.Table, metadata: dict[bytes, bytes]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table.replace_schema_metadata(metadata), target, compression="zstd")


def keep_legacy_panel_part(
    resolver: PanelArtifactResolver,
    *,
    table: pa.Table,
    content_hash: str,
    metadata: Mapping[str, str],
) -> PublishedPanelChunk:
    """Author a portable pre-cutover Panel fixture with its original file proof."""
    path = resolver._feature_panel_chunk_path(content_hash)
    if not path.is_file():
        _write(
            path,
            table,
            dict(table.schema.metadata or {})
            | {
                b"alphalattice.snapshot_kind": b"FeaturePanelChunk",
                b"alphalattice.chunk_hash": content_hash.encode(),
                **{
                    f"alphalattice.{key}".encode(): value.encode()
                    for key, value in metadata.items()
                },
            },
        )
    part = open_panel_chunk_file(path, content_hash)
    return PublishedPanelChunk(
        "feature-panel-chunk",
        content_hash,
        artifact_metadata_hash(part.schema.metadata or {}),
        resolver.feature_panel_chunk_uri(content_hash),
        None,
    )


def keep_risk_return(artifact_root: Path, chunk: CausalRiskReturnChunk) -> Path:
    """Write an admitted Risk return chunk as 0.2.10 kept it under `artifact_root`."""
    table = RiskReturnArtifactStore(artifact_root).read_chunk(chunk)
    target = (
        artifact_root
        / "data-operations/risk-returns/chunks"
        / f"{blake3_filename(chunk.content_hash)}.parquet"
    )
    _write(
        target,
        table,
        {
            b"alphalattice.snapshot_kind": b"CausalRiskReturnChunk",
            b"alphalattice.chunk_hash": chunk.content_hash.encode(),
        },
    )
    return target


def keep_tradability(artifact_root: Path, chunk: TradabilitySurfaceChunk) -> Path:
    """Write an admitted tradability chunk as 0.2.10 kept it: the payload its identity names."""
    table = TradabilityArtifactStore(artifact_root).read_chunk(chunk)
    kind = chunk.surface_kind
    target = (
        artifact_root
        / f"data-operations/tradability/{kind.lower()}/chunks"
        / f"{blake3_filename(chunk.content_hash)}.parquet"
    )
    snapshot = (
        "decision-tradability-snapshot"
        if kind == "DECISION"
        else "execution-availability-observation"
    )
    _write(
        target,
        table,
        {
            b"alphalattice.snapshot_kind": snapshot.encode(),
            b"alphalattice.surface_kind": kind.encode(),
        },
    )
    return target


def keep_session_mark(artifact_root: Path, chunk: SessionMarkChunk) -> Path:
    """Write an admitted session mark block as 0.2.10 kept it under `artifact_root`."""
    table = SessionMarkArtifactStore(artifact_root).read_chunk(chunk)
    target = (
        artifact_root
        / "data-operations/session-marks/chunks"
        / f"{blake3_filename(chunk.content_hash)}.parquet"
    )
    _write(
        target,
        table,
        {
            b"alphalattice.snapshot_kind": b"SessionMarkChunk",
            b"alphalattice.schema_id": b"session-open-close-mark",
            b"alphalattice.chunk_hash": chunk.content_hash.encode(),
        },
    )
    return target
