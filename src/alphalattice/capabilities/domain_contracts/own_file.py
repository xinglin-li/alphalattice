"""A person's own file written where a name stands: `prices.csv`, `prices.csv:close`.

A path is told from a name by its ending alone, so no company, list or strategy is ever taken for
a file and no file for one of them. After the ending come, each behind a colon, what is meant of
it: a column, a symbol where its rows are of several, and what its numbers are.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final, NamedTuple

READ: Final = frozenset({".csv", ".parquet"})
"""The endings of a file that is read."""
_FORM: Final = re.compile(
    r"(?P<path>.+?\.(?:csv|parquet|tsv|txt|xlsx?|json|feather))(?P<parts>(?::[^:]+)*)",
    re.IGNORECASE | re.DOTALL,
)
_NAMES: Final = ("names", "pair")
"""The fields of a request that hold names."""


class OwnFile(NamedTuple):
    """A file as it was written: its path, and what is meant of it."""

    path: Path
    parts: tuple[str, ...]

    @property
    def title(self) -> str:
        """What a sentence calls it: the file's name with what was meant of it."""
        return ":".join((self.path.name, *self.parts))


def own_file(name: str) -> OwnFile | None:
    """The file a name asked stands for; None where it is no file's."""
    found = _FORM.fullmatch(name.strip())
    if found is None:
        return None
    parts = tuple(part.strip() for part in found["parts"].split(":")[1:])
    return OwnFile(Path(found["path"]), parts)


def with_whole_paths(document: Mapping[str, Any], folder: Path) -> dict[str, Any]:
    """A request whose files stand by their whole paths, as its caller's folder has them: the Host
    that reads them stands in another."""

    def whole(name: Any) -> Any:
        if not isinstance(name, str) or (own := own_file(name)) is None:
            return name
        return ":".join((str(folder / own.path.expanduser()), *own.parts))

    return {
        field: [whole(name) for name in value]
        if field in _NAMES and isinstance(value, list | tuple)
        else value
        for field, value in document.items()
    }


__all__ = ["READ", "OwnFile", "own_file", "with_whole_paths"]
