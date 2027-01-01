"""Filesystem paths used to compare where names lead."""

import os
from pathlib import Path

_EXTENDED = "\\\\?\\"


def path_spelling(path: Path) -> Path:
    """Use ordinary drive or UNC spelling for comparison without another filesystem lookup."""
    if os.name != "nt":
        return path
    name = os.fspath(path)
    if not name.startswith(_EXTENDED):
        return path
    tail = name[len(_EXTENDED) :]
    if tail[:4].lower() == "unc\\":
        return Path("\\\\" + tail[4:])
    if tail[1:3] == ":\\" and tail[0].isascii() and tail[0].isalpha():
        return Path(tail)
    return path


def resolved_path(path: str | Path, *, strict: bool = False) -> Path:
    """Follow links and compare the same filesystem name in one spelling.

    Windows realpath can leave an extended prefix behind if its second lookup fails.
    Callers that open an explicitly extended path should retain that spelling for I/O.
    """
    return path_spelling(Path(os.path.realpath(path, strict=strict)))
