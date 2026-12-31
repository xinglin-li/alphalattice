"""The files an agent's whole tables are taken to: one a take, in the workspace's output/taken.

The statements' reading process writes the file, so no row passes through the Host. It stands
hidden while it is written and takes its name once it is whole, so a table under a name is a whole
one. A take that fails removes its own hidden file, and the next take what a stopped one left:
hidden files of this name alone. A folder that a link leads elsewhere is never written to. What a
script takes is read back at once, and its file goes with it (`once`).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Final
from uuid import uuid4

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.asking import WAIT_SECONDS
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.files import (
    DURABLE_REPLACE_DELAYS,
    path_spelling,
    publish_new,
    resolved_path,
    retry_held,
)

if TYPE_CHECKING:
    import pyarrow as pa

_ONE_TAKE: Final = Lock()
"""A take removes what a stopped one left, so two never write at once."""


_STAGED: Final = re.compile(r"\.table-\d{8}T\d{12}\.(csv|parquet)\.partial")
"""A take's own hidden file, as `staged` names it."""


@dataclass(frozen=True, slots=True)
class Table:
    """One table being taken: the hidden file it is written to and the name it gets whole."""

    staged: Path
    file: Path

    def name_it(self) -> Path:
        """Publish the whole file under the first available name, without replacing a file."""
        target = self.file
        try:
            publish_new(self.staged, target)
        except FileExistsError:
            target = self.file.with_name(f"{self.file.stem}-{uuid4().hex}{self.file.suffix}")
            publish_new(self.staged, target)
        return target


@contextmanager
def staged(folder: Path, *, parquet: bool) -> Iterator[Table]:
    """The next file in `folder`, one take at a time, with what a stopped one left removed.
    Nothing stays of one that is not named by the end.

    Raises:
        DataError: `experience.sql_busy` when the take before it does not end in time;
            `data_take.folder_is_a_link` when a link leads the folder elsewhere, before anything
            is made or removed; `data_take.not_written` when the folder or the file's name cannot
            be made.
    """
    if not _ONE_TAKE.acquire(timeout=WAIT_SECONDS):
        raise DataError(
            f"another table is being taken and did not end within {WAIT_SECONDS:.0f} s; take it"
            " again",
            code="experience.sql_busy",
        )
    name = f"table-{utc_now():%Y%m%dT%H%M%S%f}.{'parquet' if parquet else 'csv'}"
    table = Table(folder / f".{name}.partial", folder / name)
    try:
        if resolved_path(folder) != path_spelling(folder):
            raise DataError(
                "the workspace's output/taken is a link, or stands in one, so nothing was written;"
                " make it a plain folder",
                code="data_take.folder_is_a_link",
            )
        folder.mkdir(parents=True, exist_ok=True)
        for left in list(folder.iterdir()):
            if _STAGED.fullmatch(left.name):
                left.unlink(missing_ok=True)
        yield table
    except OSError as error:
        raise DataError(
            f"the file could not be made in the workspace's output folder ({error.strerror})",
            code="data_take.not_written",
        ) from error
    finally:
        with suppress(OSError):  # held by a process that is ending: the next take removes it
            table.staged.unlink(missing_ok=True)
        _ONE_TAKE.release()


def once(file: Path) -> pa.Table:
    """The rows of a taken Parquet file, which its one reader takes away with it. On Windows a
    scanner may hold a file just written; one it holds past every wait stays, and the rows are
    read all the same."""
    import pyarrow.parquet as pq  # lazy: only a script's own process reads a taken file back

    try:
        return pq.read_table(file)
    finally:
        with suppress(PermissionError):
            retry_held(partial(file.unlink, missing_ok=True), file, delays=DURABLE_REPLACE_DELAYS)


__all__ = ["Table", "once", "staged"]
