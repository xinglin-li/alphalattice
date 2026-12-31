"""The strategy's file over positions somebody handed over by day.

A kept table that `analyze table` laid out holds each name's share on every session, and whether the
person gave that day (`tools.table.positions`). The file answers with a given day's shares and
leaves what it holds between two of them, as the person's own portfolio did.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from alphalattice.control.task_control.strategy_rule import literal

GIVEN: Final = "given"
"""The column that says whether a day was given."""
_TEXT: Final = '''"""{title}

`alphalattice strategy check {file}` runs this file on a few made-up days and binds it to the rows
the table has now; other rows are another try, and are checked again.

positions(day) is asked once for each day, at its close, and answers a share for each name it holds
from the next open. day.tables["{table}"] has a row for each name: its share, and whether the
positions handed over give this day.
"""

name = {name}
universe = "names: {names}"  # every name the table ever holds
tables = {tables}  # the kept table it reads, with its columns
rows_within = 0  # a row counts on its own day alone
parts = 1
largest_name = 1.0  # the shares are the table's own


'''
_CODE: Final = """def positions(day):
    rows = day.tables[next(iter(tables))]
    if not rows[{given}].gt(0).any():
        return day.held  # the table gives no shares today
    share = rows[{weight}]
    share = share[share.gt(0)]
    whole = max(share.sum(), 1.0)
    # A name without a price today cannot be bought: its share stays cash.
    priced = day.returns.iloc[-1].reindex(share.index).notna()
    return (share[priced] / whole).to_dict()
"""


def text(names: Sequence[str], *, file: str, table: str, weight: str) -> str:
    """The strategy's file over the shares a kept `table` holds.

    Args:
        names: Every name the table ever holds, which are the file's list.
        file: The file's name, without `.py`.
        table: The kept table's name.
        weight: Its column of shares.
    """
    head = _TEXT.format(
        title=f"Hold the shares the table {table} gives for each day.",
        name=literal(file),
        file=file,
        table=table,
        names=", ".join(names),
        tables=literal({table: [weight, GIVEN]}),
    )
    return head + _CODE.replace("{weight}", literal(weight)).replace("{given}", literal(GIVEN))


__all__ = ["GIVEN", "text"]
