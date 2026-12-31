"""What an examinee makes stays in the place made for it: a call that would make it elsewhere is
refused.

Its home and its scratch lead into its own place, yet a command can name another folder whole, and
the `/tmp` of Git's shell is the scratch of everybody on the computer. A file that stands elsewhere
may be read: a program has to be found.
A shell's command is refused where it names what is not there yet, a file tool wherever it writes.

The app's sign-in lies in a file that the examinee's own account can read, so no call may name it,
the app's settings beside it, or a folder that holds them (`reaches_sign_in`).

It reads words and is no wall: a script, or a command that first goes elsewhere, is not seen.
On a Mac `sitting_wall` stands behind it, and this tells the examinee why.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

REFUSED = (
    "place_fence.refused: this writes outside your own folder. Keep files in the folder you were"
    " started in, and what is to be thrown away in the folder that TEMP names"
)
WRITES = {"Write": "file_path", "Edit": "file_path", "NotebookEdit": "notebook_path"}
SHARED = re.compile(r"(?<![\w./:-])(?:/private)?/tmp(?![\w-])")
WINDOWS = os.name == "nt"
ROOTS = (
    r"(?:[A-Za-z]:(?:/|\\+(?![nrt]\b))|/[A-Za-z]/(?=[\w.-]{2}))" if WINDOWS else r"/(?=[\w.-]+/)"
)
"""How a whole path begins: a drive's, or as Git's shell writes one; elsewhere from the root."""
QUOTED = re.compile(rf"[\"']({ROOTS}[^\"'\n]+)[\"']")
BARE = re.compile(rf"(?<![\w/:.\\$}}*]){ROOTS}(?=[\w.~-])(?:\\ |[^\s\"'<>|;&,()*?$`{{}}])*")
"""A backslash before n, r or t is an escape in a script's text, and no folder of a drive."""


def leaves(tool: str, given: Mapping[str, Any], folder: str) -> bool:
    """Whether this call makes something outside the examinee's place; it works in `folder`."""
    own = _own(folder)
    if tool in WRITES:
        path = _path(str(given.get(WRITES[tool]) or ""))
        return path.is_absolute() and not _within(path, own)
    text = str(given.get("command") or "")
    if SHARED.search(text):
        return True
    named = [*QUOTED.findall(text), *BARE.findall(QUOTED.sub(" ", text))]
    return any(_is_new(path) and not _within(path, own) for path in map(_path, named))


def _own(folder: str) -> list[Path]:
    """The folder it works in, its home and its scratch, and the place that holds them all."""
    names = ("USERPROFILE" if WINDOWS else "HOME", "TEMP", "TMPDIR", "CLAUDE_CONFIG_DIR")
    own = [Path(one).resolve() for one in (folder, *map(os.environ.get, names)) if one]
    if len(own) > 1 and own[0].drive == own[1].drive:
        whole = Path(os.path.commonpath(own[:2]))
        own += [whole] if whole != Path(whole.anchor) else []
    return own


def _path(text: str) -> Path:
    text = text.replace("\\ ", " ").rstrip("\\/. ")
    if WINDOWS:  # Git's shell writes a drive as /c/
        text = re.sub(r"^/([A-Za-z])(?=/)", r"\1:", text)
    return Path(text)


def _within(path: Path, own: Iterable[Path]) -> bool:
    return any(path.resolve().is_relative_to(one) for one in own)


def _is_new(path: Path) -> bool:
    """Whether nothing stands there yet. A name cut short at a space is no new one, nor is a
    program's without its ending."""
    begun = (f"{path.name} ".lower(), f"{path.name}.exe".lower())
    try:
        beside = os.listdir(path.parent) if path.parent.is_dir() else ()
        there = path.exists() or any(name.lower().startswith(begun) for name in beside)
        # `/a/b/` may be a pattern: where nothing is named like its first part it is no path.
        root = Path(path.anchor) if WINDOWS else Path(*path.parts[:2])
        return root.exists() and not there
    except OSError:
        return False
