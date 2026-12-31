"""A research input as it is kept: its documents, what they seal it with, and its copy's place."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb

from alphalattice.foundation.data_layer import history, inputs
from alphalattice.foundation.data_layer.history_runtime import log_reader
from alphalattice.foundation.market_data_ops.storage import world_reads


def keep_frozen(
    root: Path,
    log: Any,
    workspace: tuple[str, Path],
    digit: str,
    panel_us: int | None,
    selection: str | None = None,
    store: Path | None = None,
) -> Path:
    """Keep an input whose Panel knew all until this hour, or whose Panel's document is gone, and
    which names this market selection, for a workspace by its name and folder, its copy one
    body with `store`, or an empty one; its folder there."""
    name, folder = workspace
    binding = f"blake3:{digit * 64}"
    held = folder / "research-inputs" / f"blake3-{digit * 64}"
    documents = held / "source" / "artifacts" / "feature-panel" / "manifests"
    documents.mkdir(parents=True, exist_ok=True)
    names = {"panel_snapshot_hash": binding, "market_selection_id": selection}
    (held / "manifest.json").write_text(json.dumps(names | {"files": []}), "utf-8")
    if panel_us is not None:
        hour = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=panel_us)
        same = ("panel_binding_hash", "panel_content_hash", "as_of_session")
        said = dict.fromkeys((*same, "temporal_identity_hash"), "of the Panel") | {
            "snapshot_hash": binding,
            "knowledge_cutoff_at": hour.isoformat(),
            "safe_summary": {"lineage": {"manifest_revision": "list"}},
        }
        (documents / f"blake3-{digit * 64}.json").write_text(json.dumps(said), "utf-8")
    copy = held / "source" / "market-data.duckdb"
    if store is not None:
        os.link(store, copy)
    elif not copy.exists():  # a copy that keeps nothing of its own: the shared store answers
        duckdb.connect(copy).close()
    files = [(f"{held.name}/{relative}", path) for relative, path in inputs.folder_files(held)]
    inputs.keep_binding(root, log, binding, files, workspace=name, durable=False)
    return held


def frozen_copy(
    workspace: Path,
    digit: str,
    panel_us: int | None,
    selection: str | None = None,
    store: Path | None = None,
) -> Path:
    """The store's path of the copy of such an input, kept on the open data root."""
    name = world_reads.workspace(workspace / "market-data.duckdb")
    assert name is not None
    opened = history.opened_log()
    assert opened is not None
    with log_reader() as (root, _):
        folder = keep_frozen(root, opened[0], (name, workspace), digit, panel_us, selection, store)
    return folder / "source" / "market-data.duckdb"
