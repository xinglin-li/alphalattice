"""The hashes and ids the Host has answered a client with, kept for short references.

The client's compact display shows each hash or UUID by its first twelve
characters when the ledger holds no other value with that beginning. The client
reads the beginning back as the whole value before a request leaves it
(`client.whole_references`), from this ledger: the Host keeps every whole hash and id it has
answered a client with, the newest `LIMIT`, in the workspace's runtime, so a restart keeps
them. A line is the value; where a field of its own held it, one more says what it names, as
`<id> task_id`. The Host itself reads only whole values, so no request and no identity changes.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from alphalattice.interface.local_application.client import (
    REFERENCE_LEDGER_NAME,
    WHOLE_REFERENCE,
    reference_kind,
)

LIMIT = 200_000
"""The most lines kept, the newest; an older value is sent whole."""


class ReferenceLedger:
    """The hashes and ids this workspace's Host has answered a client with."""

    def __init__(self, workspace: Path) -> None:
        """Keep the workspace's ledger, read once when first needed.

        Args:
            workspace: The workspace whose runtime holds the ledger.
        """
        self._path = workspace / "runtime" / REFERENCE_LEDGER_NAME
        self._lock = threading.Lock()
        self._values: dict[str, None] | None = None

    def _loaded(self) -> dict[str, None]:
        if self._values is None:
            values: dict[str, None] = {}
            try:
                for line in self._path.read_text(encoding="utf-8").splitlines():
                    if WHOLE_REFERENCE.fullmatch(line.partition(" ")[0]):
                        values[line] = None
            except OSError:
                pass
            self._values = values
        return self._values

    def record(self, answer: object) -> None:
        """Keep every whole hash and id the answer holds, in its strings at any depth.

        Args:
            answer: An owner's answer, as sent to the client.
        """
        found: list[str] = []

        def keep(text: str, name: str) -> None:
            found.extend(WHOLE_REFERENCE.findall(text))
            if (kind := reference_kind(name)) and WHOLE_REFERENCE.fullmatch(text):
                found.append(f"{text} {kind}")

        _strings(answer, "", keep)
        if not found:
            return
        with self._lock:
            values = self._loaded()
            new = [value for value in dict.fromkeys(found) if value not in values]
            if not new:
                return
            values.update(dict.fromkeys(new))
            self._path.parent.mkdir(parents=True, exist_ok=True)
            if len(values) > LIMIT:
                kept = list(values)[-LIMIT:]
                self._values = dict.fromkeys(kept)
                self._path.write_text(
                    "".join(f"{value}\n" for value in kept), encoding="utf-8", newline="\n"
                )
                return
            with self._path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write("".join(f"{value}\n" for value in new))


def _strings(value: object, name: str, visit: Callable[[str, str], None]) -> None:
    """Each string of an answer at any depth, with the name of the field it stands in."""
    if isinstance(value, str):
        visit(value, name)
    elif isinstance(value, dict):
        for key, item in value.items():
            _strings(item, str(key), visit)
    elif isinstance(value, list | tuple):
        for item in value:
            _strings(item, name, visit)
