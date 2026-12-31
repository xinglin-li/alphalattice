"""A research input's frozen copy as its readers know it: its place, and what it is sealed with."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path


def frozen_copy(
    workspace: Path, digit: str, panel_us: int | None, selection: str | None = None
) -> Path:
    """The store's path of the copy of an input whose Panel knew all until this hour, or whose
    Panel's document is gone, and which names this market selection."""
    copy = workspace / "research-inputs" / f"blake3-{digit * 64}" / "source"
    documents = copy / "artifacts" / "feature-panel" / "manifests"
    documents.mkdir(parents=True)
    names = {"panel_snapshot_hash": f"blake3:{digit * 64}", "market_selection_id": selection}
    (copy.parent / "manifest.json").write_text(json.dumps(names | {"files": []}), "utf-8")
    if panel_us is not None:
        hour = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=panel_us)
        same = ("panel_binding_hash", "panel_content_hash", "as_of_session")
        said = dict.fromkeys((*same, "temporal_identity_hash"), "of the Panel") | {
            "snapshot_hash": names["panel_snapshot_hash"],
            "knowledge_cutoff_at": hour.isoformat(),
            "safe_summary": {"lineage": {"manifest_revision": "list"}},
        }
        (documents / f"blake3-{digit * 64}.json").write_text(json.dumps(said), "utf-8")
    return copy / "market-data.duckdb"
