"""The kept tables a strategy's file names: bound at its check, held by its try, made for its day.

A check binds each table to the rows it has at that moment, by what they hash to, and writes that
beside the checked bytes (`bind`); the rows stay the store's own. A judge takes just those rows
(`entered`), or stops and says why. At work the file is asked with rows made for the day by the
table's own steps, from what the workspace knew when the update sealed its inputs (`of_the_day`),
and they stand under the table's name only once they are found to be right for its judged days.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import date
from functools import partial
from pathlib import Path
from threading import Lock
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray

from alphalattice.capabilities.data import market_days
from alphalattice.capabilities.data.errors import DataError
from alphalattice.control.product_host.composition import strategy_documents
from alphalattice.control.task_control import handed_positions, strategy_rule
from alphalattice.control.task_control.authored_file import kept_beside, refusal_words
from alphalattice.control.task_control.file_exam import write_new
from alphalattice.control.task_control.file_list import MOST_NAMES, OWN_LIST, read_list, ticker
from alphalattice.control.task_control.strategy_file import (
    MOST_READ,
    STRATEGY,
    TOO_LARGE,
    StrategyFile,
)
from alphalattice.control.task_control.strategy_guard import StrategyRefused
from alphalattice.control.task_control.strategy_rule import Rule
from alphalattice.control.workspace_runtime.paths import resolve_confined
from alphalattice.foundation.data_layer import history, tables
from alphalattice.foundation.data_layer.history_file_results import file_result
from alphalattice.foundation.data_layer.history_file_tries import TableRead, entry_of, ledger
from alphalattice.foundation.data_layer.log import read_committed_log
from alphalattice.foundation.data_layer.tables import Made
from alphalattice.foundation.feature_engine.runtime.strategy_days import sessions_held
from alphalattice.foundation.feature_engine.runtime.strategy_tables import (
    Bearers,
    KeptRows,
    TableDays,
    bearers,
    companies,
    spelled,
)
from alphalattice.foundation.market_data_ops.storage.listing_markets import list_market
from alphalattice.markets import Market
from alphalattice.protocols.plugin_contract.readers import NotHeld, TableColumn

LET_GO: Final = "strategy.table_let_go"
_DAY_BYTES: Final = 1_000_000
"""What a day may hand over of a file's tables."""
_DAY: Final = "day"
_NAME: Final = "symbol"
_MOST_WAIT_SECONDS: Final = 900.0
"""How long a strategy's day waits for the tables another's is making."""
_making: Final = Lock()
"""One table is made at a time: whoever waited for the same sealed read takes what was made."""


def bind(read: tables.Read, root: Path, workspace: str, file: StrategyFile) -> dict[str, TableRead]:
    """Each table a file names, by the rows it has now.

    Raises:
        DataError: `strategy.table_rows_twice`: a company has two rows of one day.
        StrategyRefused: What the file may not read of it, by the table's name, or that its rows
            are gone; each says the one step that goes on.
    """
    found, names = {}, set[str]()
    for name, columns in file.tables.items():
        made = tables.found(read, root, workspace, name)
        if made is None:
            raise _refused("table_unknown", name, "no table is kept under this name")
        rows = _rows(made, name, columns)
        _days(read, workspace, file, [rows], _last(rows))  # refused as the judge would refuse them
        names |= {spelled(one) for one in np.unique(rows.symbols.astype(str))}
        assert made.content is not None  # its rows were just read by it
        found[name] = TableRead(made.content, made.artifact)
    count = sum(map(len, file.tables.values()))
    if (size := 8 * len(names) * count) > _DAY_BYTES:
        words = f"a day of {len(names):,} names and {count} columns takes {size / 1e6:.1f} MB"
        raise StrategyRefused(TOO_LARGE, f"{words}; a day gives at most 1 MB")
    return found


def bound_now(root: Path, workspace: str, file: StrategyFile) -> dict[str, str]:
    """`bind` on a log that no Host need hold open: what the rows of each table hash to."""
    with read_committed_log(root) as con:
        found = bind(con.execute, root, workspace, file)
    return {name: one.content for name, one in found.items()}


def new_by_rule(
    workspace: Path, name: str, factors: Mapping[str, str], rule: Rule, *, root: Path, ident: str
) -> dict[str, Any]:
    """`strategy new --from-table --score`: write the file a rule over a kept table's column is. A
    row may be as old as the longest the table once went without one, and no older.

    Returns:
        As `write_new`; or `FAILED`, with why the rule cannot read the column and what to change.

    Raises:
        ValueError: As `write_new`.
    """

    def text(rows: KeptRows) -> str:
        within = min(rows.known + _longest_gap(rows, ident) - 1, MOST_READ)
        return strategy_rule.text(replace(rule, table=rows.name), file=name, within=within)

    return _new_over(workspace, name, factors, rule.table, (rule.score,), text, (root, ident))


def new_by_positions(
    workspace: Path,
    name: str,
    factors: Mapping[str, str],
    table: str,
    weight: str,
    *,
    root: Path,
    ident: str,
) -> dict[str, Any]:
    """`strategy new --from-table --weight`: write the file that holds the shares a kept table
    gives for each day (`handed_positions`). Its list is every name the table holds.

    Returns:
        As `new_by_rule`.

    Raises:
        ValueError: As `write_new`.
    """

    def text(rows: KeptRows) -> str:
        held = map(spelled, np.unique(rows.symbols.astype(str)))
        names = sorted(set(map(ticker, held)))
        if len(names) > MOST_NAMES:
            why = f"it holds {len(names)} names, and a file's list has {MOST_NAMES} at most"
            raise _refused("table_too_many_names", rows.name, why)
        return handed_positions.text(names, file=name, table=rows.name, weight=weight)

    columns = (weight, handed_positions.GIVEN)
    return _new_over(workspace, name, factors, table, columns, text, (root, ident))


def _new_over(
    workspace: Path,
    name: str,
    factors: Mapping[str, str],
    table: str,
    columns: Sequence[str],
    text: Callable[[KeptRows], str],
    whose: tuple[Path, str],
) -> dict[str, Any]:
    """Write a file over the newest rows of the kept table `whose` workspace has by that name."""
    root, ident = whose
    try:
        with read_committed_log(root) as con:
            made = tables.found(con.execute, root, ident, table)
        if made is None:
            raise _refused("table_unknown", table, "no table is kept under this name")
        written = text(_rows(made, made.name, columns))
    except StrategyRefused as error:
        failed = refusal_words(error, "The file", STRATEGY)
        return {
            "status": "FAILED",
            "strategy": name,
            "failed": failed,
            "next_action": "CHANGE_THE_RULE",
        }
    return write_new(workspace, STRATEGY, name, written, factors)


def _longest_gap(rows: KeptRows, workspace: str) -> int:
    """How many sessions lie at most between a table's one day and its next."""
    days = np.unique(rows.days[rows.scored])
    if len(days) < 2:
        return 1
    at = np.searchsorted(_sessions([rows], days[-1].item(), workspace), days)
    return int(np.diff(at).max(initial=1))


def entered(workspace: Path, file: StrategyFile) -> dict[str, TableRead]:
    """The tables a judge takes a checked file with: those its check bound, which are still the
    newest of their names and still held.

    Raises:
        StrategyRefused: `strategy.table_moved`, with both; or `strategy.table_let_go`.
    """
    if not file.tables:
        return {}
    log, ident = ledger()
    root = history.data_root()
    folder = resolve_confined(workspace, STRATEGY.checked)
    bound: dict[str, TableRead] = {}
    for name, content in json.loads(kept_beside(folder, file) or b"{}").items():
        newest = tables.found(log.read, root, ident, name)
        if newest is None or newest.content != content:
            now = "none" if newest is None else _short(newest.content)
            raise _refused("table_moved", name, f"checked on {_short(content)}, it is {now} now")
        if newest.body is None:
            raise _gone(name)
        bound[name] = TableRead(content, newest.artifact)
    if bound.keys() != file.tables.keys():
        raise StrategyRefused("strategy_file.not_checked", "no check bound the tables it names")
    return bound


def replaced(file: StrategyFile, contents: Mapping[str, str]) -> str | None:
    """The first table a file names whose newest rows are not those of `contents`, what a try of it
    was entered on; None where all are, and for a table that is kept no more, or was kept before
    what its rows hash to was written down."""
    log, ident = ledger()
    for name in file.tables:
        newest = tables.found(log.read, history.data_root(), ident, name)
        if newest is not None and newest.content not in {None, contents.get(name)}:
            return name
    return None


def of_a_try(workspace: Path, file: Any, contents: Mapping[str, str]) -> TableDays | None:
    """What a judge reads of the tables a file names, by the rows its try was entered on; None for
    a file that names none.

    Raises:
        DataError: `strategy.table_let_go`, or `strategy.table_rows_twice`.
    """
    if not contents:
        return None
    log, ident = ledger()
    held = []
    for name, content in contents.items():
        made = tables.found(log.read, history.data_root(), ident, name, content=content)
        if made is None or made.body is None:
            raise _as_data(_gone(name))
        held.append(_rows(made, name, file.tables[name]))
    through = sessions_held(workspace, of=_venue(file))[1]
    return _days(log.read, ident, file, held, max(through, *map(_last, held)))


def keep_for_good(contents: Mapping[str, str]) -> None:
    """Hold the rows a try was judged on for as long as the workspace stands: it passed, or its
    file is put to work."""
    log, ident = ledger()
    for name, content in contents.items():
        made = tables.found(log.read, history.data_root(), ident, name, content=content)
        if made is not None and made.body is not None:
            tables.pin(log, ident, made.artifact)


def require_recipes(file: StrategyFile) -> None:
    """Refuse to put to work a file one of whose tables no steps make again tomorrow.

    Raises:
        StrategyRefused: `strategy.table_has_no_recipe`.
    """
    log, ident = ledger()
    for name in file.tables:
        made = tables.found(log.read, history.data_root(), ident, name)
        if made is None or not _made_again(made.steps):
            raise _refused("table_has_no_recipe", name, "it came from a file or a script")


def of_the_day(
    operations: Any, file: StrategyFile, trial: str, day: date, known_us: int
) -> TableDays | None:
    """What a file at work is asked its day with: its tables made for that day, once their earlier
    rows are found to be the ones it was judged on; None for a file that names none.

    Raises:
        DataError: `strategy.table_not_built`, `strategy.table_not_of_the_day`,
            `strategy.table_changed_its_past`, `strategy.table_has_no_recipe` or
            `strategy.table_let_go`, each with the table's name.
    """
    if not file.tables:
        return None
    log, ident = ledger()
    now = []
    borne: dict[str, Bearers] = {}
    entry = entry_of(log, trial)
    span = date.fromisoformat(entry.first), date.fromisoformat(entry.last)
    verdict = file_result(log, trial)
    assert verdict is not None  # only a judged file is put to work
    said = strategy_documents.read(operations.workspace_session.workspace, verdict.scorecard)
    for name, columns in file.tables.items():
        content = entry.params["tables"][name]
        judged = tables.found(log.read, history.data_root(), ident, name, content=content)
        if judged is None or judged.body is None:
            raise _as_data(_gone(name))
        lacked = said["tables"][name]["without"]
        right = partial(_require_right, file, day, span, judged, lacked, borne)
        now.append(_made_for(operations, judged, columns, (day.isoformat(), known_us), right))
    sessions = _sessions(now, day, ident, of=_venue(file))
    return TableDays(now, borne, sessions=sessions, within=file.rows_within)


def _require_right(
    file: StrategyFile,
    day: date,
    span: tuple[date, date],
    judged: Made,
    lacked: Collection[str],
    borne: dict[str, Bearers],
    rows: KeptRows,
    content: str,
    blocks: str | None,
) -> None:
    """Refuse rows no one of which counts on the day they were made for, or that would have said
    another thing on a day of the `span` the file was judged over than the ones it was `judged` on:
    of the companies those had, or of one of the list that they `lacked`. Whose the symbols are is
    left in `borne` for the day."""
    log, ident = ledger()
    name, without, sides = judged.name, set[str](), []
    was = _rows(judged, name, rows.columns)
    for held, through in ((was, span[1]), (rows, day)):
        borne[name] = _borne(log.read, ident, held, lacked)
        without |= companies(borne[name], lacked)  # one may have another symbol now, or be new
        sessions = _sessions([held], through, ident, of=_venue(file))
        sides.append(TableDays([held], borne, sessions=sessions, within=file.rows_within))
    then, now = sides
    if not now.counts_on(day):
        scored = rows.days[rows.scored]
        why = f"no row counts on {day}; its last is {scored.max() if len(scored) else 'none'}"
        raise _as_data(_refused("table_not_of_the_day", name, why))
    if (apart := now.parts_from(then, *span, without)) is not None:
        by = "" if blocks == judged.blocks else ", by another version of the blocks"
        why = f"{_short(judged.content)} was judged, and {_short(content)}, made now, differs from"
        raise _as_data(_refused("table_changed_its_past", name, f"{why} {apart} on{by}"))


def _made_for(
    operations: Any,
    judged: Made,
    columns: Sequence[str],
    sealed: tuple[str, int],
    right: Callable[[KeptRows, str, str | None], None],
) -> KeptRows:
    """The rows made for an update's day from what it `sealed`: by whoever asked first for just
    that, or now. Either way they are found `right` for this file first, and rows made now are kept
    only then."""
    log, ident = ledger()
    root, name = history.data_root(), judged.name
    if not _making.acquire(timeout=_MOST_WAIT_SECONDS):
        why = f"another strategy's table is still being made after {_MOST_WAIT_SECONDS / 60:.0f}"
        raise _as_data(_refused("table_not_built", name, f"{why} minutes"))
    try:
        made = tables.found(log.read, root, ident, name, sealed=sealed)
        if made is not None and made.body is not None:
            rows = _rows(made, name, columns)
            right(rows, str(made.content), made.blocks)
            return rows
        if not _made_again(judged.steps):
            raise _as_data(_refused("table_has_no_recipe", name, "it came from a file or a script"))

        def checked(held: Mapping[str, TableColumn], content: str, blocks: str) -> None:
            right(_read(name, content, held, columns, judged.steps, sealed[1]), content, blocks)

        day, known_us = sealed
        operations.remake_table(name, judged.steps, day=day, known_us=known_us, right=checked)
        made = tables.found(log.read, root, ident, name, sealed=sealed)
    except NotHeld as error:
        why = error.said.get("statement_error") or str(error)
        raise _as_data(_refused("table_not_built", name, str(why))) from error
    finally:
        _making.release()
    if made is None or made.body is None:
        raise _as_data(_refused("table_not_built", name, "the disk has no room to keep it"))
    return _rows(made, name, columns)


def _made_again(steps: Any) -> bool:
    """Whether every table steps begin from or join is a statement's over the market's views."""
    if isinstance(steps, Mapping):
        source = steps.get("from")
        return (source is None or tables.STATEMENT.match(str(source)) is not None) and all(
            map(_made_again, steps.values())
        )
    return not isinstance(steps, list | tuple) or all(map(_made_again, steps))


def _rows(made: Made, name: str, columns: Sequence[str]) -> KeptRows:
    """A kept table's rows of the columns a file reads.

    Raises:
        StrategyRefused: Its rows are gone, or a column is not one a file may read.
    """
    if made.body is None:
        raise _gone(name)
    held = tables.read_rows(made.body, made.card)
    rows = _read(name, str(made.content), held, columns, made.steps, made.named_us)
    return rows._replace(lists=made.lists)


def _read(
    name: str,
    content: str,
    held: Mapping[str, TableColumn],
    columns: Sequence[str],
    steps: Mapping[str, Any],
    named_us: int,
) -> KeptRows:
    """A table's rows of the columns a file reads, with how late a row was known, and whether its
    symbols are the market's own or a file's."""
    for column in columns:
        if column not in held:
            raise _refused(
                "table_column_unknown", name, f"it has no column {column}: {_list(held)}"
            )
        if spans := held[column].spans:
            ahead = f"{column} runs {spans} sessions ahead of its row"
            raise _refused("table_looks_ahead", name, ahead)
    if missing := {_DAY, _NAME} - held.keys():
        raise _refused("table_column_unknown", name, f"it has no column {_list(missing)}")
    known = []
    for column in (_DAY, _NAME, *columns):
        if (late := held[column].known) is None:
            raise _refused("table_known_unsaid", name, f"nothing says when {column} was known")
        known.append(int(late))
    if words := [column for column in columns if not held[column].number]:
        raise _refused("table_column_unknown", name, f"{_list(words)} holds no numbers")
    cutoff = max(
        (
            origin.knowledge_ends
            for column in (_DAY, _NAME, *columns)
            if (origin := held[column].made_by) is not None
        ),
        default=None,
    )
    return KeptRows(
        *(name, content, tuple(columns)),
        *(held[_DAY].values.astype("datetime64[D]"), held[_NAME].values),
        np.column_stack([held[column].values.astype(np.float64) for column in columns]),
        max(known),
        by_day=tables.STATEMENT.match(str(steps.get("from"))) is None,
        named_us=named_us,
        knowledge_ends=cutoff,
    )


def _borne(
    read: tables.Read, workspace: str, rows: KeptRows, also: Collection[str] = ()
) -> Bearers:
    """Whose the symbols of a table are, at the check, for a judge and at work alike. One the
    market's views had may be a company's that left a named list, which only the listings of its
    older prices tell from the one that has the symbol since."""
    older = {} if rows.by_day else history.older_listings(rows.named_us)
    return bearers(read, workspace, rows, also, older)


def _days(
    read: tables.Read, workspace: str, file: StrategyFile, held: Sequence[KeptRows], through: date
) -> TableDays:
    borne = {rows.name: _borne(read, workspace, rows) for rows in held}
    sessions = _sessions(held, through, workspace, of=_venue(file))
    return TableDays(held, borne, sessions=sessions, within=file.rows_within)


def _venue(file: StrategyFile) -> Market | None:
    """The market of the list a file names, where that keeps a calendar of its own."""
    named = read_list(file.universe)
    return None if named is None else named.venue


def _sessions(
    held: Sequence[KeptRows], through: date, workspace: str, *, of: Market | None = None
) -> NDArray[np.datetime64]:
    """The sessions `of` a market, or of the workspace's own, from the first row of some tables
    through a day."""
    first = min((rows.days.min().item() for rows in held if len(rows.days)), default=through)
    of = of or list_market(workspace, OWN_LIST)
    return market_days.sessions(of, min(first, through), through)


def _last(rows: KeptRows) -> date:
    last: date = rows.days.max().item() if len(rows.days) else date.min.replace(year=1990)
    return last


def _gone(name: str) -> StrategyRefused:
    return StrategyRefused(LET_GO, f"the rows of the table {name} are no longer held")


def _refused(code: str, name: str, why: str) -> StrategyRefused:
    return StrategyRefused(f"strategy.{code}", f"the table {name}: {why}")


def _as_data(error: StrategyRefused) -> DataError:
    """A table's fault while a file runs: none of the file's own, so its try stays open."""
    return DataError(error.detail, code=error.code)


def _short(content: str | None) -> str:
    return str(content).rpartition(":")[2][:12]


def _list(names: Iterable[str]) -> str:
    return ", ".join(sorted(names))


__all__ = [
    "bind",
    "bound_now",
    "entered",
    "keep_for_good",
    "new_by_positions",
    "new_by_rule",
    "of_a_try",
    "of_the_day",
    "require_recipes",
]
