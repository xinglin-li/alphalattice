"""The factor rows of a research input an earlier release froze, read from the input's own file.

Such an input's copy of the store holds the rows it was frozen with. They stay there and are read
there, as that release read them: each row's values, hash and cutoffs as they stand, in the file's
own read transaction. `value_reads.InputRows` asks them; no other part of the product knows of it.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import duckdb
import pyarrow as pa

from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.workspace_runtime.database import WorkspaceDatabase, table_columns
from alphalattice.foundation.feature_engine.storage.earlier_rows import ROWS, EarlierRows

if TYPE_CHECKING:
    from alphalattice.foundation.data_layer.inputs import FrozenInput

_ASKED: Final = "factor rows"
UNAVAILABLE: Final = "research_experiment.input_file_unavailable"


@contextmanager
def opened(database: Path) -> Iterator[Any]:
    """The input's own file, read-only, in one transaction of its own."""
    with WorkspaceDatabase(database.parent).read_transaction(bind_relations=False) as store:
        yield store


def holds(database: Path, of: FrozenInput | None) -> bool:
    """Whether the input `of` keeps its factor rows in its own file `database`: asked of the file
    once, and kept with the input's handle.

    Raises:
        DataError: `research_experiment.input_file_unavailable` where the file is gone or does not
            open. That says nothing of its rows: no other source answers for it, and the next read
            asks again.
    """
    if of is None:
        return False
    if _ASKED not in of.asked:
        try:
            if not database.is_file():
                raise FileNotFoundError(database)
            with opened(database) as store:
                there = bool(table_columns(store, ROWS))
        except (OSError, duckdb.Error) as error:
            raise DataError(
                f"the file of the research input {of.binding_hash} is not there or does not open,"
                " so what it holds is not known; put it back, or bring the input up to date and"
                " use its new version",
                code=UNAVAILABLE,
            ) from error
        of.asked[_ASKED] = there
    return of.asked[_ASKED]


def receipts(database: Path) -> pa.Table:
    """What tells of them, the newest first (`lake_values.RECEIPTS`, but for the cutoff sets)."""
    with opened(database) as store:
        told = EarlierRows(store, None).receipts()
    return told.sort_by([("began", "descending"), ("receipt_hash", "ascending")])


__all__ = ["holds", "opened", "receipts"]
