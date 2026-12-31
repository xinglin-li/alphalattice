"""A store's named files in memory, for a case that asks what a store writes and never where."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from alphalattice.control.workspace_runtime.artifacts import (
    PANEL_LIFECYCLES,
    ArtifactResolver,
    feature_panel_lifecycles,
)
from alphalattice.kernel.identity import blake3_digest


def lay_lifecycles(resolver: ArtifactResolver, *snapshots: Mapping[str, object]) -> None:
    """Say how the snapshots stand in a folder no workspace has, as a research input's own copy
    of that document does; a workspace's own is worked out from its log."""
    laid: Sequence[Mapping[str, object]] = snapshots
    resolver.panel_files.write(PANEL_LIFECYCLES, feature_panel_lifecycles(laid))


class Documents(dict[str, bytes]):
    """The files by their names, as a store's owner asks for them (`NamedFiles`)."""

    read = dict.get

    def write_sealed(self, name: str, data: bytes, *, about: str | None = None) -> str:
        """Keep the file and return the digest of its bytes."""
        self[name] = data
        return blake3_digest(data)

    def names(self, folder: str) -> list[str]:
        """The names of the files directly in `folder`, sorted."""
        return sorted(name.rpartition("/")[2] for name in self if name.startswith(f"{folder}/"))

    def about(self, folder: str, _what: str) -> list[str]:
        """Every file of the folder, as a folder answers it."""
        return self.names(folder)
