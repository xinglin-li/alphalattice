"""A Panel's semantic index extends by the chunks a next day changed and equals a cold rebuild."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, cast

import pyarrow as pa
import pytest

from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.foundation.feature_engine.panels.semantic_index import (
    FeaturePanelSemanticIndexService,
)
from tests._support.identity_fixtures import fixture_digest as _hash
from tests._support.named_documents import Documents

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/panels/semantic_index.py"


@pytest.mark.proves("feature_engine.panel_semantic_index_extends_by_changed_chunks")
def test_a_next_days_semantic_index_reads_only_its_changed_chunk_and_equals_a_cold_rebuild(
    tmp_path: Path,
) -> None:
    """A next day's index opens only the chunk its Panel changed and keeps the earlier index's
    sessions for every chunk both snapshots claim alike; it equals a cold rebuild, and a chunk
    claimed under another origin binding or metadata hash goes to the qualifier again."""
    schema = pa.schema(
        [("session_date", pa.date32()), ("listing_id", pa.string()), ("row_hash", pa.string())]
    )
    bodies = {  # each chunk's sessions, two listings a session: a year, or the part of one
        "y2025": [date(2025, 12, 30), date(2025, 12, 31)],
        "y2026-day1": [date(2026, 1, 5)],
        "y2026-day2": [date(2026, 1, 5), date(2026, 1, 6)],
    }
    opened: list[str] = []

    def chunk(name: str, origin: str | None = None, metadata: str = "meta") -> dict[str, object]:
        sessions = bodies[name]
        return {
            **({"origin_binding_hash": origin} if origin else {}),
            "chunk_hash": _hash(name),
            "uri": ArtifactResolver.feature_panel_chunk_uri(_hash(name)),
            "metadata_hash": _hash(metadata),
            "first_session": sessions[0].isoformat(),
            "last_session": sessions[-1].isoformat(),
            "row_count": 2 * len(sessions),
        }

    def manifest(
        day: str, names: tuple[str, ...], origin: str | None = None, metadata: str = "meta"
    ) -> tuple[str, dict]:
        snapshot = _hash(f"snapshot-{day}")
        return ArtifactResolver.feature_panel_manifest_uri(snapshot), {
            "snapshot_hash": snapshot,
            "panel_content_hash": _hash(f"content-{day}"),
            "listing_set_hash": _hash("listings"),
            "active_listing_count": 2,
            "safe_summary": {"lineage": {"catalog_hash": _hash("catalog")}},
            "chunks": [
                chunk(name, origin, metadata) if name == "y2025" else chunk(name) for name in names
            ],
        }

    day1, day2 = (
        manifest("day1", ("y2025", "y2026-day1")),
        manifest("day2", ("y2025", "y2026-day2")),
    )
    day3 = manifest("day3", ("y2025", "y2026-day2"), origin=_hash("another-binding"))
    day4 = manifest("day4", ("y2025", "y2026-day2"), metadata="another-metadata")
    manifests = dict([day1, day2, day3, day4])

    class _Manifests(ArtifactResolver):
        def __init__(self) -> None:
            super().__init__(tmp_path)
            self._panel_files = cast(Any, Documents())

        def load_feature_panel_manifest(self, ref: str) -> dict[str, object]:
            return manifests[ref]

    class _Reader:
        def identity_batches(self, _ref: str, *, chunk_hashes: frozenset[str]):
            for name, sessions in bodies.items():
                if _hash(name) in chunk_hashes:
                    opened.append(name)
                    rows = [
                        {"session_date": s, "listing_id": n, "row_hash": _hash(f"{name}{s}{n}")}
                        for s in sessions
                        for n in ("b", "a")
                    ]
                    yield pa.RecordBatch.from_pylist(rows, schema=schema)

    def service() -> FeaturePanelSemanticIndexService:
        owner = FeaturePanelSemanticIndexService(_Manifests())
        owner.reader = cast(Any, _Reader())
        return owner

    daily = service()
    daily.obtain(day1[0])
    extended, _uri, built = daily.obtain(day2[0])
    assert built and opened == ["y2025", "y2026-day1", "y2026-day2"], opened
    opened.clear()
    cold, _cold_uri, _built = service().obtain(day2[0])
    assert opened == ["y2025", "y2026-day2"], opened
    assert extended == cold
    opened.clear()
    daily.obtain(day3[0])  # the same 2025 chunk, claimed under another origin binding
    assert opened == ["y2025"], opened
    opened.clear()
    metadata = service()
    metadata.obtain(day2[0])
    opened.clear()
    metadata.obtain(day4[0])  # the same 2025 chunk, claimed under another metadata hash
    assert opened == ["y2025"], opened
