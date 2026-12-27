"""Map and check rows against a proposed form without admitting or storing them."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from alphalattice.foundation.data_layer.world_tables import Declared, WorldTable, proposed
from alphalattice.protocols.research_authoring.selection import load_safe_yaml_document

if TYPE_CHECKING:
    import pyarrow as pa


@dataclass(frozen=True, slots=True)
class MarketSessions:
    """The authoritative sessions of one named market."""

    market: str
    days: frozenset[date]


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


def _moment(value: str | None, zone: ZoneInfo | None) -> str:
    """Read an ISO timestamp with its own zone or the mapping's."""
    if value is None or ("T" not in value and " " not in value):
        raise ValueError("time_invalid")
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("time_invalid") from None
    return _in_zone(moment, zone).isoformat()


def _public(row: dict[str, str | None], zone: ZoneInfo | None) -> None:
    """Use the date boundary unless the read already proves earlier availability."""
    fetched = _moment(row["fetched_at"], zone)
    row["fetched_at"] = fetched
    value = row["public_at"]
    match row["public_basis"]:
        case "first_seen" if value is None:
            row["public_at"] = row["fetched_at"]
        case "source_date":
            try:
                following = date.fromisoformat(value or "") + timedelta(days=1)
            except (ValueError, OverflowError):
                raise ValueError("time_invalid") from None
            boundary = _in_zone(datetime.combine(following, time()), zone)
            if datetime.fromisoformat(fetched) < boundary:
                row["public_at"], row["public_basis"] = fetched, "first_seen"
            else:
                row["public_at"] = boundary.isoformat()
        case "source_timestamp" | "first_seen":
            row["public_at"] = _moment(value, zone)


def _map(text: str, declared: Declared) -> tuple[dict[str, str], str | None, ZoneInfo | None]:
    """Read column correspondences and their only two optional defaults."""
    document = load_safe_yaml_document(text)
    if not isinstance(document, dict) or document.keys() - {"columns", "unit", "zone"}:
        raise ValueError("A form mapping says only its columns, unit and zone.")
    columns, unit, zone = document.get("columns"), document.get("unit"), document.get("zone")
    if (
        not isinstance(columns, dict)
        or not columns
        or columns.keys() - declared.columns.keys()
        or any(not isinstance(name, str) or not name.strip() for name in columns.values())
    ):
        raise ValueError("A form mapping names the form's columns and their source names.")
    if unit is not None and (not isinstance(unit, str) or not unit.strip()):
        raise ValueError("A form mapping's unit must be a name.")
    if zone is not None and not isinstance(zone, str):
        raise ValueError("A form mapping's zone must be an IANA time zone.")
    try:
        return columns, unit, None if zone is None else ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError(f"A form mapping's zone is unknown: {zone!r}.") from None


def _scalar(value: object) -> str | None:
    """Keep supplied scalars as text for the declared column's cast."""
    if value is None:
        return None
    if not isinstance(value, (str, int, float, date, UUID)):
        raise ValueError("value_invalid")
    return str(value)


def _require_columns(available: Collection[str], columns: Mapping[str, str]) -> None:
    """Name a missing source column and its declared field."""
    for field, column in columns.items():
        if column not in available:
            raise ValueError(f"mapped_column_missing:{column!r}:{field}")


def _statement(table: WorldTable, declared: Declared) -> str:
    """Type the mapped values and apply the same named checks used by declared tables."""
    names = ", ".join(declared.columns)
    keys = ", ".join(table.key)
    raw = ", ".join(
        f"json_extract_string(value, '$.{name}') AS _{name}" for name in declared.columns
    )
    typed = ", ".join(
        f"try_cast(_{name} AS {column.kind}) AS {name}" for name, column in declared.columns.items()
    )
    invalid = " OR ".join(f"_{name} IS NOT NULL AND {name} IS NULL" for name in declared.columns)
    refused = " ".join(
        f"WHEN ({condition}) IS NOT TRUE THEN '{word}'"
        for word, condition in declared.words().items()
    )
    traded = (
        f"WHEN list_contains(?::DATE[], {declared.session_date}) IS NOT TRUE THEN 'no_session'"
        if declared.session_date
        else ""
    )
    return f"""
        WITH supplied AS (
            SELECT key::BIGINT AS ordinal, {raw} FROM json_each(?::JSON)
        ), typed AS (
            SELECT *, {typed} FROM supplied
        )
        SELECT {names},
            CASE WHEN {invalid} THEN 'value_invalid'
                 {refused}
                 {traded}
                 WHEN count(*) OVER (PARTITION BY {keys}, revision) > 1 THEN 'key_twice'
            END AS _refusal
        FROM typed ORDER BY ordinal
    """


def mapped_rows(
    connection: Any,
    name: str,
    mapping: str,
    rows: Iterable[Mapping[str, object]],
    *,
    sessions: MarketSessions | None = None,
) -> tuple[pa.Table, dict[str, int]]:
    """Return accepted typed rows and counts of refused rows by reason, using a read-only query.

    Source identifiers and dates come from the mapping. A session form takes one market's
    authoritative days and compares the market on each row before checking its date.
    Nothing is put in a workspace or a store.
    """
    import pyarrow.compute as pc  # lazy: the mapping returns columnar results

    table = proposed(name)
    declared = table.declared
    assert declared is not None
    columns, unit, zone = _map(mapping, declared)
    batch = tuple(rows)
    _require_columns({column for source in batch for column in source}, columns)
    market = None
    days = []
    if declared.session_date:
        if not isinstance(sessions, MarketSessions) or not sessions.market.strip():
            raise ValueError("market_sessions_required")
        market, days = sessions.market, sorted(sessions.days)
    selected, refused = [], Counter[str]()
    for source in batch:
        try:
            _require_columns(source, columns)
            row = dict.fromkeys(declared.columns, None) | {
                field: _scalar(source[column]) for field, column in columns.items()
            }
            if "unit" not in columns:
                row["unit"] = unit
            if market is not None:
                supplied_market = row["market"]
                if not supplied_market or not supplied_market.strip():
                    raise ValueError("market_missing")
                if supplied_market != market:
                    raise ValueError(f"market_mismatch:{supplied_market}:{market}")
            _public(row, zone)
        except ValueError as error:
            refused[str(error)] += 1
        else:
            selected.append(row)
    inputs = [json.dumps(selected)]
    parameters = [*inputs, days] if declared.session_date else inputs
    checked = connection.sql(_statement(table, declared), params=parameters).to_arrow_table()
    reasons = checked["_refusal"]
    counts = pc.value_counts(reasons)
    words = counts.field("values").to_numpy(zero_copy_only=False)
    totals = counts.field("counts").to_numpy()
    refused.update({word: int(count) for word, count in zip(words, totals, strict=True) if word})
    return checked.filter(pc.is_null(reasons)).drop_columns(["_refusal"]), dict(refused)
