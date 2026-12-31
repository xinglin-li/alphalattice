"""The files an agent's whole tables are taken to: one a take, in the workspace's output/taken.

The statements' reading process writes the file, so no row passes through the Host. It stands
hidden while it is written and takes its name once it is whole, so a table under a name is a whole
one. A take removes its own staging file from the directory it allocated. A folder that a link
leads elsewhere is never written to. What a
script takes is read back at once, and its file goes with it (`once`).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from tempfile import mkdtemp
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
"""The Host permits one take to write at a time."""
_STAGE_PREFIX: Final = ".take-"
_STAGE_SUFFIX: Final = ".partial"


def admits_capped_file(folder: Path | None, target: Path) -> bool:
    """Keep capped writes in the allowed folder or its own staging directory."""
    if folder is None or not target.is_absolute() or target.resolve().parent != target.parent:
        return False
    parent = target.parent
    return parent == folder or (
        parent.parent == folder
        and parent.name.startswith(_STAGE_PREFIX)
        and parent.name.endswith(_STAGE_SUFFIX)
        and target.name == "answer.parquet"
    )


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
    """The next file in the folder, with staging private to this take.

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
    table = None
    try:
        if resolved_path(folder) != path_spelling(folder):
            raise DataError(
                "the workspace's output/taken is a link, or stands in one, so nothing was written;"
                " make it a plain folder",
                code="data_take.folder_is_a_link",
            )
        folder.mkdir(parents=True, exist_ok=True)
        scratch = Path(mkdtemp(prefix=_STAGE_PREFIX, suffix=_STAGE_SUFFIX, dir=folder))
        extension = "parquet" if parquet else "csv"
        name = f"table-{utc_now():%Y%m%dT%H%M%S%f}.{extension}"
        table = Table(scratch / f"answer.{extension}", folder / name)
        yield table
    except OSError as error:
        raise DataError(
            f"the file could not be made in the workspace's output folder ({error.strerror})",
            code="data_take.not_written",
        ) from error
    finally:
        if table is not None:
            with suppress(OSError):  # a reader that is ending can still hold its file
                table.staged.unlink(missing_ok=True)
                table.staged.parent.rmdir()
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


__all__ = ["Table", "admits_capped_file", "once", "staged"]
