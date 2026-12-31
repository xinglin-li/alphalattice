"""A store's named files in memory, for a case that asks what a store writes and never where."""

from __future__ import annotations

from alphalattice.kernel.identity import blake3_digest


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
