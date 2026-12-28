"""Check what a source brought against the one form of its kind, without admitting it to the lake.

A form is a declaration (`schema/tables/proposed`): its columns, its key and what a row must
satisfy. Whoever brings the rows hands them under the form's column names; here each is typed, held
to those rules and either stands or is refused by its row, its rule and the columns the rule reads.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any, Final, NamedTuple
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from alphalattice.foundation.data_layer.world_tables import Declared, WorldTable, proposed

if TYPE_CHECKING:
    import pyarrow as pa

SUBJECTS: Final = uuid5(NAMESPACE_URL, "alphalattice:observation:subject")
"""The namespace of the ids a form's subjects have here."""
_EVERYWHERE: Final = "Etc/GMT+12"
"""The last place on earth where a day ends: what a day with no zone is taken to end by."""


def subject_of(where: str, name: str) -> UUID:
    """The id of what a source calls `name`: the same for every source of one market (`where`),
    another for the same name in another market, or in a source with no market."""
    return uuid5(SUBJECTS, f"{where}/{name}")


@dataclass(frozen=True, slots=True)
class MarketSessions:
    """The authoritative sessions of one named market."""

    market: str
    days: Collection[date]


class Refused(NamedTuple):
    """A row that may not stand: its place among those handed in, the rule and what it reads."""

    row: int
    why: str
    columns: tuple[str, ...]


def _in_zone(value: datetime, zone: ZoneInfo | None) -> datetime:
    """Give an unzoned time the supplied zone, taking the later occurrence after a clock change."""
    if value.tzinfo is not None:
        return value.astimezone(UTC)
    if zone is None:
        raise ValueError("time_zone_missing")
    moments = [value.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)]
    valid = [one for one in moments if one.astimezone(zone).replace(tzinfo=None) == value]
    if not valid:
        raise ValueError("time_invalid")
    return max(valid)


def public_from(said: str, read_at: datetime, zone: ZoneInfo | None) -> tuple[datetime, str]:
    """When a value was public, by what its source says of it, and what that rests on.

    Args:
        said: A day, public once it has ended, or a time.
        read_at: When it was read: a day that had not ended by then was public at that read.
        zone: Where the day or the time is. A day with none ends when it has ended everywhere.

    Raises:
        ValueError: `time_zone_missing` for a time with no zone of its own or given, and
            `time_invalid` for one that never was.
    """
    if len(said) > len("2026-01-01"):
        return _in_zone(datetime.fromisoformat(said), zone), "source_timestamp"
    ends = datetime.combine(date.fromisoformat(said) + timedelta(days=1), time())
    boundary = _in_zone(ends, zone or ZoneInfo(_EVERYWHERE))
    return (read_at, "first_seen") if read_at < boundary else (boundary, "source_date")


def _statements(table: WorldTable, declared: Declared, given: Collection[str]) -> tuple[str, str]:
    """The typed rows of `supplied`, as they came, and each row that breaks a rule with the first
    it breaks, its market's first: a row of another market or of a day it was closed is wrong in all
    the rest."""
    kinds = {name: column.kind for name, column in declared.columns.items()}
    typed = ", ".join(
        f"try_cast(g.{name} AS {kind}) AS {name}" if name in given else f"NULL::{kind} AS {name}"
        for name, kind in kinds.items()
    )
    invalid = ", ".join(
        f"CASE WHEN g.{name} IS NOT NULL AND try_cast(g.{name} AS {kinds[name]}) IS NULL"
        f" THEN '{name}' END"
        for name in given
    )
    day = declared.session_date
    traded = (
        "WHEN market IS DISTINCT FROM $market THEN 'market_mismatch'"
        f" WHEN list_contains($days::DATE[], {day}) IS NOT TRUE THEN 'no_session'"
        if day
        else ""
    )
    refused = " ".join(
        f"WHEN ({condition}) IS NOT TRUE THEN '{word}'"
        for word, condition in declared.words().items()
    )
    key = (*table.key, "revision")
    of_key = ", ".join(
        f"try_cast(g.{name} AS {kinds[name]}) AS {name}" if name in given else f"NULL AS {name}"
        for name in key
    )
    return (
        f"SELECT {typed} FROM supplied g",
        f"""
        WITH typed AS (
            SELECT {typed}, row_number() OVER () - 1 AS _row, coalesce({invalid}) AS _wrong
            FROM supplied g
        ), judged AS (
            SELECT _row, _wrong,
                CASE WHEN _wrong IS NOT NULL THEN 'value_invalid' {traded} {refused} END AS _why
            FROM typed
        ), twice AS (
            SELECT unnest(list(_row)) AS _row
            FROM (SELECT {of_key}, row_number() OVER () - 1 AS _row FROM supplied g)
            GROUP BY {", ".join(key)} HAVING count(*) > 1
        )
        SELECT _row, coalesce(_why, 'key_twice') AS _why, _wrong
        FROM judged LEFT JOIN twice AS t USING (_row)
        WHERE _why IS NOT NULL OR t._row IS NOT NULL ORDER BY _row
        """,
    )


def checked_rows(
    connection: Any, name: str, supplied: pa.Table, *, sessions: MarketSessions | None = None
) -> tuple[pa.Table, list[Refused]]:
    """The rows of `supplied` that the form `name` takes, typed and with every column it has, and
    each one it refuses.

    Args:
        connection: A DuckDB connection of this process, which only reads the rows.
        name: The form.
        supplied: The rows under the form's column names. One the form has and these lack is empty.
        sessions: The market whose days a form of trading days is held to.

    Raises:
        ValueError: A column the form does not have, or no sessions for a form that needs them.
    """
    import pyarrow as pa  # lazy: a run's rows
    import pyarrow.compute as pc  # lazy: as above

    table = proposed(name)
    declared = table.declared
    assert declared is not None
    if unknown := sorted(set(supplied.column_names) - declared.columns.keys()):
        raise ValueError(f"the form {name} has no column {', '.join(unknown)}")
    asked: dict[str, Any] = {}
    if declared.session_date:
        if sessions is None:
            raise ValueError("market_sessions_required")
        asked = {"market": sessions.market, "days": list(sessions.days)}
    connection.register("supplied", supplied)
    try:
        typed, judged = _statements(table, declared, supplied.column_names)
        wrong = connection.sql(judged, params=asked).to_arrow_table()
        stands = connection.sql(typed).to_arrow_table()
    finally:
        connection.unregister("supplied")
    rules = declared.words() | {
        "key_twice": " ".join(table.key),
        "no_session": declared.session_date or "",
        "market_mismatch": "market",
    }
    refused = [
        Refused(row, why, (bad,) if bad else _read_by(rules[why], declared))
        for row, why, bad in zip(
            *(one.to_numpy(zero_copy_only=False).tolist() for one in wrong.columns), strict=True
        )
    ]
    if refused:
        out = pc.is_in(pa.arange(0, stands.num_rows), value_set=wrong["_row"].combine_chunks())
        stands = stands.filter(pc.invert(out))
    return stands, refused


def _read_by(rule: str, declared: Declared) -> tuple[str, ...]:
    """The form's columns that a rule reads."""
    return tuple(
        name for name in dict.fromkeys(re.findall(r"\w+", rule)) if name in declared.columns
    )


__all__ = ["MarketSessions", "Refused", "checked_rows", "public_from", "subject_of"]
