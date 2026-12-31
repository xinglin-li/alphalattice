"""The stores whose documents prove a workspace's Panels and its executions' outcomes, which go
together from its folder onto the log (`data_layer.document_move`)."""

from __future__ import annotations

from typing import Final

from alphalattice.control.workspace_runtime.artifacts import PANEL_ABOUT, PANEL_PLACE
from alphalattice.foundation.causal_outcomes.execution.artifacts import ABOUT, PLACE
from alphalattice.foundation.data_layer.document_move import DocumentStore, MovedDocuments
from alphalattice.foundation.data_layer.store_move import MovedFamily

MOVED: Final = MovedDocuments(
    "proof-documents",
    (
        # A Panel built twice has the marker that came first, by which its method is known.
        DocumentStore(PANEL_PLACE, PANEL_ABOUT, frozenset({"preprocessing-markers"})),
        DocumentStore(PLACE, ABOUT),
    ),
)
FOLDERS: Final = MOVED.folders


def moved_family() -> MovedFamily:
    """The family the documents move in."""
    return MOVED.family()


__all__ = ["FOLDERS", "MOVED", "moved_family"]
