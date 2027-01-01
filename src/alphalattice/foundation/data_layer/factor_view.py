"""A workspace's factor values as an agent's statement reads them: the view `factor` (sql_read.py).

The values stand in the lake for the whole machine, and what one workspace reads of them is its own
choice, so the view is made for the workspace that asks and for no other. Its Host hands the
reading process one query a catalog part (`Part`), written by the owner of the rows, with a line
for each factor; `lay` makes the view of them and enters it in the register, and a question that
comes with none takes it out again. Making it takes some hundredths of a second, so nothing of it
is kept from one question to the next.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final, NamedTuple

from alphalattice.capabilities.data.errors import DataError
from alphalattice.foundation.data_layer.world_tables import FACTOR, MARKS, SURFACE, marks_of
from alphalattice.kernel import storage

_ASKED: Final = re.compile(r"factor|feature|signal", re.IGNORECASE)
"""What a statement says that may mean this view, by its name or one it is also asked for by."""
_NAMED: Final = 4
"""The most factors, and the most days, a note names one by one."""
_EXAMPLE: Final = "mom_252_21"
"""The shipped factor the register's questions are put with."""
_BUILDS: Final = "SELECT event_id, occurred_us FROM log.event WHERE type = 'feature.built'"


class Part(NamedTuple):
    """The rows one part of the workspace's catalog has for it, each query a listing and session
    once: `listing_id`, `session_date` and the `build` that chose the row."""

    factors: tuple[str, ...]
    chosen: str
    """Its choices alone."""
    valued: str
    """Them with a column a factor."""


class Factors(NamedTuple):
    """What one workspace may ask of its factors."""

    parts: tuple[Part, ...]
    """The parts it reads a row of, the shipped catalog's first."""
    lines: Mapping[str, str]
    """What each factor of its catalog is, by its id."""
    own: frozenset[str]
    """Those of them the workspace added itself."""


def may_name(statement: str) -> bool:
    """Whether a statement may mean the view: its workspace's factors are looked up only then."""
    return _ASKED.search(statement) is not None


def lay(con: Any, factors: Factors | None) -> None:
    """Make the view of a workspace's factors in the statements' session `con` and enter it in the
    register with a column for each factor that has values here; with None, for a question of no
    workspace, the register holds no such view."""
    SURFACE["market"].pop(FACTOR, None)
    MARKS.pop(FACTOR, None)
    if factors is None:
        return
    held = {name: factors.lines[name] for part in factors.parts for name in sorted(part.factors)}
    entry = _ENTRY | {
        "columns": _ENTRY["columns"] | held,
        "waiting": sorted(factors.lines.keys() - held),
        "own": factors.own,
        "parts": factors.parts,
        "asks": _ENTRY["asks"] if _EXAMPLE in held else [],
    }
    if factors.parts:
        con.execute(_view(factors.parts)).complete()
    SURFACE["market"][FACTOR], MARKS[FACTOR] = entry, marks_of(entry)


def _view(parts: tuple[Part, ...]) -> str:
    """The view over the parts: a row where the first has one, under the symbols `price` has."""
    columns = "".join(
        f', p{at}."{name}"' for at, part in enumerate(parts) for name in sorted(part.factors)
    )
    beside = "".join(
        f" LEFT JOIN ({part.valued}) p{at} ON p{at}.listing_id = p0.listing_id"
        f" AND p{at}.session_date = p0.session_date"
        for at, part in enumerate(parts[1:], start=1)
    )
    told = "".join(
        f" LEFT JOIN ({_BUILDS}) b{at} ON b{at}.event_id = p{at}.build" for at in range(len(parts))
    )
    newest = ", ".join(f"b{at}.occurred_us" for at in range(len(parts)))
    return (
        f"CREATE OR REPLACE TEMP VIEW {FACTOR} AS"
        " SELECT m.symbol, p0.session_date AS day,"
        f" CAST(timezone(t.zone, make_timestamptz(greatest({newest}))) AS DATE) AS known_since"
        f"{columns} FROM ({parts[0].valued}) p0{beside}{told}"
        " JOIN (SELECT DISTINCT symbol, listing_id, before FROM market_piece) m"
        " ON m.listing_id = p0.listing_id"
        " AND p0.session_date < coalesce(m.before, DATE '9999-12-31')"
        " LEFT JOIN market_quote_terms t ON t.listing_id = p0.listing_id"
    )


def needed(named: Iterable[str]) -> None:
    """Refuse a statement that names the view where the workspace has no value yet."""
    if FACTOR in named and not SURFACE["market"][FACTOR]["parts"]:
        raise DataError(
            "this workspace had been told no factor value by then: prepare its data first, or ask"
            " as of a later day where the question names one",
            code="experience.no_factor_values",
        )


def no_workspace() -> DataError:
    """The refusal of a statement that names the view and comes from no workspace."""
    return DataError(
        f"`{FACTOR}` holds the values one workspace chose, and this question names none; ask it"
        " in the workspace whose factors you mean",
        code="experience.sql_names_no_workspace",
    )


def waits(name: str, named: Iterable[str]) -> str | None:
    """What to say of a factor the workspace has and no value of stands yet; None of any other."""
    if FACTOR not in named or name.lower() not in SURFACE["market"][FACTOR]["waiting"]:
        return None
    return (
        f"{name} is a factor of this workspace with no value here yet: the next data update works"
        " it out"
    )


def notes(con: Any, columns: Iterable[str] | None, named: Iterable[str]) -> list[str]:
    """Of each part an answer reads: whose its values are, the days they stand on, the trading days
    between with none, and the day the newest were told. `columns` are the names the statement
    reads; None for every one."""
    if FACTOR not in named:
        return []
    entry = SURFACE["market"][FACTOR]
    read = None if columns is None else {name.lower() for name in columns}
    wanted: list[tuple[int, list[str], bool]] = []
    for at, part in enumerate(entry["parts"]):
        asked = [name for name in sorted(part.factors) if read is None or name in read]
        for own in (False, True):
            if names := [name for name in asked if (name in entry["own"]) is own]:
                wanted.append((at, names, own))
    spans = _spans(con, entry["parts"])
    return [_said(spans[at], names, own=own) for at, names, own in wanted or [(0, [], False)]]


def _spans(con: Any, parts: Sequence[Part]) -> list[dict[str, Any]]:
    """Of each part in its place: its first and last day, how many it has, the day its newest
    values were told and the trading days between with none."""
    days = " UNION ALL ".join(
        f"SELECT {at} AS part, c.session_date AS day, max(b.occurred_us) AS told"
        f" FROM ({part.chosen}) c LEFT JOIN ({_BUILDS}) b ON b.event_id = c.build GROUP BY ALL"
        for at, part in enumerate(parts)
    )
    (spans,) = storage.first(
        con.execute(
            f"WITH days AS MATERIALIZED ({days}), span AS ("
            "SELECT part, min(day) AS first, max(day) AS last, count(*) AS held, max(told) AS told"
            " FROM days GROUP BY part), away AS ("
            "SELECT s.part, list(DISTINCT c.session_date::VARCHAR ORDER BY c.session_date::VARCHAR)"
            " AS missing FROM span s"
            " JOIN market_close c ON c.session_date BETWEEN s.first AND s.last"
            " ANTI JOIN days d ON d.part = s.part AND d.day = c.session_date GROUP BY s.part)"
            " SELECT list(struct_pack(first := first::VARCHAR, last := last::VARCHAR, held := held,"
            " told := CAST(timezone(zone, make_timestamptz(told)) AS DATE)::VARCHAR,"
            " missing := missing) ORDER BY part) FROM span LEFT JOIN away USING (part)"
            " CROSS JOIN (SELECT any_value(zone) AS zone FROM market_named WHERE zone IS NOT NULL)"
        )
    )
    return [*spans]


def _said(span: Mapping[str, Any], names: list[str], *, own: bool) -> str:
    first, last, held = span["first"], span["last"], span["held"]
    told, missing = span["told"], span["missing"]
    if own:
        whose = "this workspace's own"
    else:
        whose = "the machine's values, which its workspaces share, as this one chose them"
    who = f"{_listed(names)}: {whose}" if names else f"`{FACTOR}`"
    span = f"on {held:,} days from {first} to {last}" if held > 1 else f"on {first} alone"
    between = (
        "1 trading day" if missing and len(missing) == 1 else f"{len(missing or ()):,} trading days"
    )
    gaps = f"; none on {between} between: {_listed(missing)}" if missing else ""
    since = f"; the newest were told on {told}" if told else ""
    return f"{who}, {span}{gaps}{since}."


def _listed(names: list[str]) -> str:
    more = f" and {len(names) - _NAMED:,} more" if len(names) > _NAMED else ""
    return ", ".join(names[:_NAMED]) + more


_ENTRY: Final[dict[str, Any]] = {
    "line": "One row a share and trading day with the value of each factor this workspace works"
    " out, its own included. A name's number is the trading days it is measured over. A price's"
    " volatility such as `vol_21` is stated for a year, and it and a return are fractions: 0.01 is"
    " 1%. The answer says whose the values are and which days have none.",
    "columns": {
        "symbol": "The symbol the share trades under today, or last did, as in `price`.",
        "day": "The trading day the values are of, worked out from prices up to its close.",
        "known_since": "The day this workspace was told the row's newest value. A day worked out"
        " again after a corrected price or a split has the day of that.",
    },
    "marks": {"day": "day", "unsaid": ["known_since"]},
    "days": ["day", "day"],
    "also": ["factors", "factor_value", "factor_values", "feature", "features", "signals"],
    "asks": [
        [
            "Which ten shares have the strongest momentum on the last day?",
            f"SELECT symbol, {_EXAMPLE} FROM factor WHERE day = (SELECT max(day) FROM factor)"
            f" ORDER BY {_EXAMPLE} DESC NULLS LAST LIMIT 10",
        ],
        [
            "Does a high value today go with a high return the day after?",
            f"SELECT corr(f.{_EXAMPLE}, p.total_return) AS goes_with FROM factor f JOIN price p"
            " ON p.symbol = f.symbol AND p.since = f.day",
        ],
    ],
}
"""The view's entry in the register before a workspace's factors stand in it: the columns every
workspace has, and the questions it is told by."""

__all__ = ["Factors", "Part", "lay", "may_name", "needed", "no_workspace", "notes", "waits"]
