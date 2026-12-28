"""An answer of rows as a pandas table: a day as a day, a number never rounded, and nothing as
NaN, or as pandas' own missing value beside whole numbers."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from alphalattice.foundation.data_layer import taken

if TYPE_CHECKING:
    import pandas as pd

NUMBERS: Final = (
    "No number is rounded: whole numbers and their sums stay whole, a DECIMAL of up to 15 digits"
    " is a float and one of more a `decimal.Decimal`."
)
"""What the help of a function that gives a table says of its numbers."""


def table(answer: dict[str, Any]) -> pd.DataFrame:
    """The table an answer holds, in the types its SELECT gave: that of the file it names, which
    goes, or of its own rows. What else it says stands in `attrs`."""
    import pandas as pd  # lazy: only a table needs it

    if "file" in answer:
        rows = taken.once(Path(answer.pop("file")))
        made: pd.DataFrame = rows.to_pandas(date_as_object=False)
        kinds = json.loads((rows.schema.metadata or {}).get(b"types", b"[]"))
        for at, kind in enumerate(kinds):
            if (held := _exact(rows.column(at), kind)) is not None:
                made.isetitem(at, held)
    else:
        names, types, cells = (answer.pop(one) for one in ("columns", "types", "rows"))
        held = [_column([row[at] for row in cells], kind) for at, kind in enumerate(types)]
        made = pd.DataFrame(dict(enumerate(held)))
        made.columns = pd.Index(names)
    for at, dtype in enumerate(made.dtypes):
        if str(dtype) in {"object", "str"}:
            column = made.iloc[:, at]
            made.isetitem(at, column.where(column.notna(), float("nan")))
    made.attrs = {one: answer[one] for one in answer if one not in {"open_with", "status"}}
    return made


def _column(cells: list[Any], kind: str) -> Any:
    """A column's cells, which JSON holds a day, a time and a decimal of as text, in its type;
    one with no form of its own keeps what the answer held."""
    import pandas as pd  # lazy: only a table needs them
    import pyarrow as pa  # lazy: only a table needs them

    if (held := _exact(cells, kind)) is not None:
        return held
    if kind == "DATE":
        days = pa.array(cells, pa.string()).cast(pa.date32())
        return days.to_pandas(date_as_object=False)
    if kind.startswith("TIMESTAMP") and not kind.endswith("]"):
        zone = "UTC" if kind.endswith("TIME ZONE") else None
        return pa.array(cells, pa.string()).cast(pa.timestamp("us", zone)).to_pandas()
    if kind in {"DOUBLE", "FLOAT"}:
        return pd.Series(cells, dtype="float64")
    return pd.Series(cells, dtype=object if kind.endswith(("]", ")")) else None)


def _exact(cells: Any, kind: str) -> Any:
    """A column of whole numbers or decimals, of an answer's cells or a file's own column, by the
    type its SELECT gave; None for any other type."""
    import numpy as np  # lazy: only a table needs them
    import pandas as pd  # lazy: only a table needs them
    import pyarrow as pa  # lazy: only a table needs them

    listed = isinstance(cells, list)
    if whole := re.fullmatch(r"U?(?:TINY|SMALL|BIG|HUGE)?INT(?:EGER)?(\[\d*\])?", kind):
        wide = pa.decimal128(38, 0)
        if whole[1]:  # lists of them: pandas would round one that holds a null
            return None if listed else cells.cast(pa.list_(wide)).to_pandas()
        try:
            narrow = pa.array(cells, pa.int64()) if listed else cells.cast(pa.int64())
        except (OverflowError, pa.ArrowInvalid):  # past 64 bits: Python's own
            if listed:
                return pd.Series(cells, dtype=object)
            held = cells.cast(wide).to_pandas()
            there = held.notna()
            held[there] = np.frompyfunc(int, 1, 1)(held[there].to_numpy())
            return held
        mapped = {pa.int64(): pd.Int64Dtype()} if narrow.null_count else {}
        return narrow.to_pandas(types_mapper=mapped.get)
    if digits := re.fullmatch(r"DECIMAL\((\d+),(\d+)\)", kind):
        width, scale = map(int, digits.groups())
        texts = pa.array(cells, pa.string()) if listed else cells.cast(pa.string())
        return texts.cast(
            pa.float64() if width <= _FLOAT_DIGITS else pa.decimal128(width, scale)
        ).to_pandas()
    return None


_FLOAT_DIGITS: Final = 15
"""A float gives back every decimal of this many digits as it was written."""

__all__ = ["NUMBERS", "table"]
