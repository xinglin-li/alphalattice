"""The factor rows of a research input an earlier release froze, read from the input's own file.

Such an input's copy of the store holds the rows it was frozen with. They stay there and are read
there, as that release read them: each row's values, hash and cutoffs as they stand, in the file's
own read transaction. `value_reads.InputRows` asks them; no other part of the product knows of it.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import duckdb
import pyarrow as pa

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.database import WorkspaceDatabase, table_columns
from alphalattice.control.workspace_runtime.verified_facts import (
    file_fact,
    record_file_fact,
    sealed_file_holds,
)
from alphalattice.foundation.feature_engine.storage.earlier_rows import ROWS, EarlierRows

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.inputs import FrozenInput

ROWS_FACT: Final = "input-factor-rows"
"""What a file's seal is known to keep of factor rows, once it was asked: `NONE`."""
NONE: Final = "none"
UNAVAILABLE: Final = "research_experiment.input_file_unavailable"


@contextmanager
def opened(database: Path, of: FrozenInput | None) -> Iterator[tuple[Any, frozenset[str]] | None]:
    """The factor rows the input `of` keeps in its own file `database`: that file, read-only, in
    one transaction that serves all of one read, and the columns those rows have; None where the
    file keeps none, or `of` is none.

    The file is the one the input was kept with, by its digest, at every read. That it keeps no
    rows is a fact of its bytes, asked of them once.

    Raises:
        DataError: `research_experiment.input_file_unavailable` where that file is gone, is
            another, does not open or fails while it is read. That says nothing of its rows: no
            other source answers for it, and the next read asks again.
    """
    if of is None:
        yield None
        return
    with _refused(of):
        seen, kept = os.stat(database), of.store
        if kept is None or not sealed_file_holds(database, kept):
            raise FileNotFoundError(database)
        bare = file_fact(database, ROWS_FACT, _content=kept) == NONE
    if not bare:
        with (
            _refused(of),
            WorkspaceDatabase(database.parent).read_transaction(bind_relations=False) as store,
        ):
            if _file(os.stat(database)) != _file(seen):  # another took its name meanwhile
                raise FileNotFoundError(database)
            if columns := table_columns(store, ROWS):
                yield store, frozenset(name for name, _ in columns)
                return
            record_file_fact(database, ROWS_FACT, NONE, stat=seen, _content=kept)
    yield None


def _file(seen: os.stat_result) -> tuple[int, int, int, int]:
    return seen.st_dev, seen.st_ino, seen.st_size, seen.st_mtime_ns


@contextmanager
def _refused(of: FrozenInput) -> Iterator[None]:
    """Whatever fails of an input's own file is one refusal."""
    try:
        yield
    except (OSError, duckdb.Error) as error:
        raise DataError(
            f"the file of the research input {of.binding_hash} is not there, is another or does"
            " not open, so what it holds is not known; put it back, or bring the input up to date"
            " and use its new version",
            code=UNAVAILABLE,
        ) from error


def receipts(store: Any) -> pa.Table:
    """What tells of the rows of an input's own file, the newest first (`lake_values.RECEIPTS`, but
    for the cutoff sets)."""
    told = EarlierRows(store, None).receipts()
    return told.sort_by([("began", "descending"), ("receipt_hash", "ascending")])


__all__ = ["opened", "receipts"]
