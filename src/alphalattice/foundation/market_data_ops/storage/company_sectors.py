"""What a source said of each company's sector, in the lake's table `company_sector`.

A source gives today's sector and dates no change, so each new thing it says is a row with two
clocks: the session it holds from and the moment it was taken into use here. A past session reads
the first; a workspace's own earlier day reads the second (`at`). A store that was not brought over
yet, and a research input frozen before that, answer from their own tables in the same words
(`_held`): which of the two is read follows from the store itself and the upgrade's record of what
it left there (`answers_itself`), never from both.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Final, NamedTuple

import pyarrow as pa

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.capabilities.quant.sector_history import SectorHistory, SectorReclassification
from alphalattice.control.workspace_runtime.database import open_workspace_database, table_columns
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.log import define_in
from alphalattice.foundation.data_layer.store import StorePort, stage
from alphalattice.foundation.data_layer.store_move import left
from alphalattice.kernel import storage
from alphalattice.markets import market

from . import world_reads
from .listing_ids import world_listing
from .world import _log_rows

TABLE: Final = "company_sector"
SOURCE: Final = "sector-answers"
"""The source of its rows, as the log registers it; whose classification a row is, its scheme
says."""
_SOURCE_TEXT: Final = "What the sites of the price sources answered when asked a company's sector."
NOT_KEPT: Final = "strategy_days.sector_not_kept"
UNAVAILABLE: Final = "market_data.sector_catalog_unavailable"
MISSING: Final = "market_data.sector_listing_missing"
OLD: Final = ("sector_classification_current", "sector_classification_revision")
"""The tables an earlier release kept them in, a workspace's own: what stood, and each change."""
UNDATED: Final = datetime.fromtimestamp(0, UTC)
"""When something was said whose hour an earlier release did not keep: before every day here."""
ALWAYS: Final = UNDATED.date()
"""The day a company's first answer holds from: before every session, since a source dates none."""
SCHEMA: Final = pa.schema(
    [
        ("scheme_id", pa.string()),
        ("listing_id", pa.string()),
        ("valid_from", pa.date32()),
        ("observed_at", pa.timestamp("us", tz="UTC")),
        ("sector", pa.string()),
        ("sector_key", pa.string()),
        ("kind", pa.string()),
        ("source_symbol", pa.string()),
        ("payload_hash", pa.string()),
        ("evidence_hash", pa.string()),
    ]
)


class Answer(NamedTuple):
    """What a source said of one company, by the workspace's own id of its listing."""

    listing_id: str
    sector: str | None
    """None where the source does not know."""
    sector_key: str | None
    source_symbol: str
    payload_hash: str
    evidence_hash: str


class SectorsAt(NamedTuple):
    """The sectors of the listings asked for, as they had been said by one moment."""

    current: dict[str, str]
    """Each listing's, by the last session a change holds from; empty where the source did not
    know."""
    changes: list[SectorReclassification]
    """Every change, from the session it holds from."""
    lost: frozenset[str]
    """Those of which it is known only that something had been said."""

    def history(self, listings: Collection[str]) -> SectorHistory:
        """The sectors of these listings alone, by session.

        Raises:
            DataError: `strategy_days.sector_not_kept` names a listing whose sector then was not
                kept.
        """
        own = {name: sector for name, sector in self.current.items() if name in listings}
        gone = (name for name, sector in own.items() if not sector and name in self.lost)
        if (lost := min(gone, default=None)) is not None:
            raise DataError(
                f"the sector listing {lost} had before its last change was not kept", code=NOT_KEPT
            )
        changes = tuple(one for one in self.changes if one.listing_id in listings)
        return SectorHistory("", own, changes)


# In the order they were said: what each change of an earlier store put in place. A row from before
# the column that keeps it is read off the change after it, else off what stands.
_FROM_OLD: Final = """
WITH said AS (
  SELECT listing_id, provider, retrieved_at, revision_kind, {effective} AS effective,
         {prior} AS prior, {named} AS named, next_payload_hash,
         row_number() OVER line AS place, lead({prior}) OVER line AS told_after,
         lead(revision_kind) OVER line IS NULL AS last
  FROM {revision}
  WINDOW line AS (PARTITION BY listing_id, provider ORDER BY retrieved_at, {effective}, revision_id)
), kept AS (
  SELECT s.listing_id, s.provider, s.place, epoch_us(s.retrieved_at) AS told_us,
         max(s.effective) OVER (PARTITION BY s.listing_id, s.provider ORDER BY s.place)
         AS valid_from,
         coalesce(s.named, s.told_after, CASE WHEN s.last THEN c.sector_name END) AS sector,
         CASE WHEN s.effective IS NOT NULL THEN 'changed'
              WHEN s.revision_kind = 'INSERTED' THEN 'first' ELSE 'corrected' END AS kind,
         s.next_payload_hash AS payload_hash,
         s.last AND c.payload_hash = s.next_payload_hash AS stands,
         c.sector_key, c.provider_symbol, c.evidence_hash
  FROM said s LEFT JOIN {current} c USING (listing_id, provider)
  UNION ALL  -- what was there before the first change kept, and what stands with none kept
  SELECT s.listing_id, s.provider, 0, 0, NULL, s.prior, 'first', NULL, false, NULL, NULL, NULL
  FROM said s WHERE s.place = 1 AND s.revision_kind <> 'INSERTED'
  UNION ALL
  SELECT c.listing_id, c.provider, 0, 0, NULL, c.sector_name, 'first', c.payload_hash, true,
         c.sector_key, c.provider_symbol, c.evidence_hash
  FROM {current} c ANTI JOIN said s USING (listing_id, provider)
  UNION ALL  -- what stands where that release lost the change to it, as one said twice
  SELECT c.listing_id, c.provider, s.place + 1,
         greatest(epoch_us(c.retrieved_at), epoch_us(s.retrieved_at) + 1),
         CAST(greatest(c.retrieved_at, s.retrieved_at) AS DATE), c.sector_name, 'changed',
         c.payload_hash, true, c.sector_key, c.provider_symbol, c.evidence_hash
  FROM {current} c JOIN said s USING (listing_id, provider)
  WHERE s.last AND s.next_payload_hash <> c.payload_hash
)
SELECT listing_id, provider AS scheme, valid_from, told_us, nullif(sector, '') AS sector,
       CASE WHEN nullif(sector, '') IS NULL THEN 'lost' ELSE kind END AS kind,
       CASE WHEN stands THEN sector_key END AS sector_key,
       CASE WHEN stands THEN provider_symbol END AS source_symbol, payload_hash,
       CASE WHEN stands THEN evidence_hash END AS evidence_hash, place
FROM kept
"""


def held_before(connection: Any) -> str | None:
    """What an earlier release's store holds, as a query of every answer in the table's own words;
    None where it holds none of its tables, as one that was brought over."""
    current, revision = OLD
    if not table_columns(connection, current):
        return None
    columns = {name for name, _ in table_columns(connection, revision)}

    def kept(name: str, kind: str) -> str:
        return name if name in columns else f"NULL::{kind}"

    return _FROM_OLD.format(
        current=current,
        revision=revision,
        effective=kept("effective_session", "DATE"),
        prior=kept("prior_sector_name", "VARCHAR"),
        named=kept("sector_name", "VARCHAR"),
    )


def answers_itself(database: Path, connection: Any) -> str | None:
    """`held_before` of the store that answers for itself; None too where it was brought over and
    the upgrade left its tables for the release before it."""
    old = held_before(connection)
    return None if old is None or OLD[0] in left(database.parent) else old


@contextmanager
def _held(database: Path, listings: Sequence[str]) -> Iterator[tuple[Any, str, list[object]]]:
    """A session and the query of every answer held of these listings, with its parameters: a
    store's own where it was not brought over, else the lake's, of a research input those the
    lake had when it was frozen."""
    with storage_of(database) as own:
        if own is not None and (old := answers_itself(database, own)) is not None:
            yield (
                own,
                f"SELECT * REPLACE (coalesce(valid_from, DATE '{ALWAYS}') AS valid_from)"
                f" FROM ({old})"
                " WHERE listing_id IN (SELECT unnest(?::VARCHAR[]))",
                [list(listings)],
            )
            return
    until = world_reads.moment(database)
    with world_reads.session() as cursor:
        if cursor is None:
            raise DataError("the machine's catalog is not open", code=UNAVAILABLE)
        yield (cursor, *of_lake(listings, until))


def of_lake(listings: Sequence[str], until: int | None = None) -> tuple[str, list[object]]:
    """The query of every answer the lake holds of these listings, with its parameters: of those
    it had by a moment, where one is given."""
    schemes = (
        json.loads(column)
        for column in _log_rows(
            "SELECT json_group_array(definition_id), json_group_array(name) FROM definition_lineage"
            " WHERE family = 'sector_scheme'",
            (),
        )[0]
    )
    return (
        "SELECT a.listing AS listing_id, n.name AS scheme, r.valid_from,"
        " epoch_us(r.observed_at) AS told_us, r.sector, r.kind, r.sector_key, r.source_symbol,"
        f" r.payload_hash, r.evidence_hash, 0 AS place FROM {TABLE}_latest r"
        " JOIN (SELECT unnest(?::VARCHAR[]) AS id, unnest(?::VARCHAR[]) AS name) n"
        " ON n.id = r.scheme_id"
        " JOIN (SELECT unnest(?::VARCHAR[]) AS listing, unnest(?::UUID[]) AS id) a"
        " ON a.id = r.listing_id"
        + ("" if until is None else f" WHERE epoch_us(r.observed_at) <= {int(until)}"),
        [*schemes, list(listings), list(map(world_listing, listings))],
    )


@contextmanager
def storage_of(database: Path) -> Iterator[Any | None]:
    """A workspace's own store, read only; None where it has none."""
    if not database.is_file():
        yield None
        return
    connection = open_workspace_database(database, read_only=True)
    try:
        yield connection
    finally:
        connection.close()


# Of each moment, what holds from which session: each answer in the order they were said, by every
# workspace here. The first a workspace was given is no company's first where another was told of it
# before: it changes nothing, or it holds from the day it was given. No later answer reaches back
# over one that has a day of its own.
_AT: Final = """
WITH known AS (SELECT unnest(?::BIGINT[]) AS us), told AS (
  SELECT *, lag(sector) OVER line AS before, row_number() OVER line AS nth FROM ({held})
  WINDOW line AS (PARTITION BY listing_id, scheme ORDER BY told_us, place)
), said AS (
  SELECT * REPLACE (max(CASE WHEN kind = 'first' AND nth > 1 AND sector IS DISTINCT FROM before
      THEN CAST(timezone('{zone}', make_timestamptz(told_us)) AS DATE) ELSE valid_from END
    ) OVER (PARTITION BY listing_id, scheme ORDER BY nth) AS valid_from) FROM told
), standing AS (
  SELECT us, listing_id, valid_from, arg_max(struct_pack(sector, kind, scheme), nth) AS one
  FROM said JOIN known ON told_us <= us GROUP BY ALL
), spans AS (
  SELECT us, listing_id, valid_from, one.sector AS sector, one.kind = 'lost' AS lost,
         lag(one.sector) OVER line AS prior, lag(valid_from) OVER line IS NOT NULL AS later,
         lead(valid_from) OVER line IS NULL AS last,
         count(DISTINCT one.scheme) OVER (PARTITION BY us, listing_id) AS schemes
  FROM standing WINDOW line AS (PARTITION BY us, listing_id, one.scheme ORDER BY valid_from)
)
SELECT us, listing_id, valid_from, coalesce(sector, '') AS sector, coalesce(prior, '') AS prior,
       later AND coalesce(sector, '') <> coalesce(prior, '') AS changed, last, lost
FROM spans WHERE schemes = 1 ORDER BY us, valid_from, listing_id
"""


def at(database: Path, listings: Sequence[str], moments: Sequence[int]) -> dict[int, SectorsAt]:
    """The sectors as they had been said by each moment, in microseconds, for the workspace whose
    store is `database`. A company of which nothing had been said by then is absent, and so is one
    two sources classify."""
    if not listings or not moments:
        return {us: SectorsAt({}, [], frozenset()) for us in moments}
    database, key = world_reads.placed(database), None
    if len(moments) == 1 and history.store() is not None:  # a page asks for one
        until = world_reads.moment(database)  # two inputs may share one body and not one moment
        key = (*world_reads.written(database), until, moments[0], frozenset(listings))
    if key is not None and (kept := _AT_ONE.get(key)) is not None:
        return {moments[0]: kept}
    with _held(database, listings) as (session, held, params):
        found = read_at(session, held, params, moments)
    if key is not None:
        _AT_ONE[key] = found[moments[0]]
    return found


_AT_ONE: BoundedMemo[tuple[object, ...], SectorsAt] = BoundedMemo(
    capacity=8, cache_id="market_data_ops.sectors_at_one_moment"
)
"""The sectors last asked for, by the moment, the companies and all that can change an answer."""


def read_at(
    session: Any, held: str, params: Sequence[object], moments: Sequence[int]
) -> dict[int, SectorsAt]:
    """`at`, of the answers a query gives."""
    lost: dict[int, set[str]] = {us: set() for us in moments}
    current: dict[int, dict[str, str]] = {us: {} for us in moments}
    changes: dict[int, list[SectorReclassification]] = {us: [] for us in moments}
    rows = session.execute(
        _AT.format(held=held, zone=market(None).zone.key), [sorted(set(moments)), *params]
    ).fetchnumpy()
    columns = (rows[name].tolist() for name in rows)
    for us, listing, valid_from, sector, prior, changed, last, gone in zip(*columns, strict=True):
        if gone:
            lost[us].add(listing)
        if changed:
            changes[us].append(SectorReclassification(listing, _day(valid_from), prior, sector))
        if last:
            current[us][listing] = sector
    return {us: SectorsAt(current[us], changes[us], frozenset(lost[us])) for us in current}


def _day(value: Any) -> date:
    return value.date() if isinstance(value, datetime) else value


def told(rows: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The rows of a query's columns (`fetchnumpy`), each by the names of them."""
    columns = [rows[name].tolist() for name in rows]
    found = [dict(zip(rows, one, strict=True)) for one in zip(*columns, strict=True)]
    if "valid_from" in rows:
        for one in found:
            one["valid_from"] = one["valid_from"] and _day(one["valid_from"])
    return found


def standing(
    database: Path, listings: Sequence[str], *, until: int = world_reads.LATEST
) -> dict[str, dict[str, Any]]:
    """The last thing said of each listing by a moment; a company nothing was said of is absent."""
    if not listings:
        return {}
    with _held(database, listings) as (session, held, params):
        rows = session.execute(
            "SELECT listing_id, scheme, valid_from, told_us, sector, sector_key, kind,"
            f" source_symbol, payload_hash, evidence_hash FROM ({held}) WHERE told_us <= ?"
            " QUALIFY row_number() OVER (PARTITION BY listing_id, scheme"
            " ORDER BY told_us DESC, place DESC) = 1 ORDER BY listing_id",
            [*params, until],
        ).fetchnumpy()
    return {str(one["listing_id"]): one for one in told(rows)}


def answers(database: Path, named: Mapping[str, Sequence[Any]]) -> dict[str, dict[str, Any]]:
    """The answers named by their listing: each by its source, the session it holds from and when
    it was said.

    Raises:
        DataError: `market_data.sector_listing_missing` where one is not held.
    """
    if not named:
        return {}
    schemes, sessions, moments, *_ = map(list, zip(*named.values(), strict=True))
    with _held(database, list(named)) as (session, held, params):
        rows = session.execute(
            "WITH named AS (SELECT unnest(?::VARCHAR[]) AS listing_id, unnest(?::VARCHAR[]) AS"
            " scheme, unnest(?::DATE[]) AS valid_from, unnest(?::BIGINT[]) AS told_us)"
            f" SELECT * FROM ({held}) h JOIN named USING (listing_id, scheme, valid_from, told_us)",
            [list(named), schemes, sessions, moments, *params],
        ).fetchnumpy()
    found = {str(one["listing_id"]): one for one in told(rows)}
    if len(found) != len(named):
        raise DataError("a sector in use is not in the machine's catalog", code=MISSING)
    return found


def count(database: Path, listings: Sequence[str]) -> tuple[int, int]:
    """How many answers are held of these listings, and how many were not a company's first."""
    if not listings:
        return 0, 0
    with _held(database, listings) as (session, held, params):
        every, later = storage.first(
            session.execute(
                f"SELECT count(*), count(*) FILTER (WHERE kind <> 'first') FROM ({held})", params
            )
        )
    return int(every), int(later)


def tell(
    database: Path,
    scheme: str,
    given: Sequence[Answer],
    *,
    said_at: datetime,
    from_session: Mapping[str, date],
) -> dict[str, tuple[str, date, int]]:
    """Write what is new in the answers, said at one moment, and name the answer that stands of
    each listing, as `answers` reads it. A sector other than the one that stands holds from the
    listing's `from_session`; of a listing with none it takes the place of what stands, for every
    session that read it.

    Raises:
        DataError: `market_data.sector_catalog_unavailable` outside a Host, and
            `data_layer.legacy_anchor_missing` for a company whose market has no session here yet.
    """
    host, port = history.opened_log(), history.store()
    if host is None or port is None:
        raise DataError("the Host's sector catalog is not open", code=UNAVAILABLE)
    stands = standing(database, [one.listing_id for one in given])
    new = [
        one
        for one in given
        if (held := stands.get(one.listing_id)) is None
        or tuple(held[name] for name in Answer._fields[1:]) != one[1:]
    ]
    rows, named = (
        [],
        {one: (scheme, held["valid_from"], int(held["told_us"])) for one, held in stands.items()},
    )
    for one in new:
        held, moves = stands.get(one.listing_id), from_session.get(one.listing_id)
        if held is None:
            valid_from, kind = ALWAYS, "first"
        elif moves is not None and held["sector"] != one.sector:
            valid_from, kind = moves, "changed"
        else:
            valid_from, kind = held["valid_from"], "corrected"
        named[one.listing_id] = (scheme, valid_from, world_reads.cutoff(said_at))
        rows.append(
            {
                "scheme_id": scheme,
                "listing_id": world_listing(one.listing_id),
                "valid_from": valid_from,
                "observed_at": said_at,
                "kind": kind,
                **{name: getattr(one, name) for name in Answer._fields[1:]},
            }
        )
    if rows:
        done = admit(port, host[1], pa.Table.from_pylist(rows, schema=SCHEMA))
        if done.dropped:
            raise ValueError(f"market_data.sector_not_kept: {done.dropped}")
    return named


def admit(port: StorePort, workspace_id: str, rows: pa.Table) -> Any:
    """Write rows of the table, whose `scheme_id` names the source of the classification."""
    with port.log.unit() as con:
        provider = define_in(
            port.log, con, "provider", SOURCE, _SOURCE_TEXT, workspace=workspace_id
        )
        schemes = {
            name: define_in(
                port.log, con, "sector_scheme", name,
                f"The sector classification supplied by {name}.", workspace=workspace_id,
            )
            for name in rows["scheme_id"].unique().to_numpy(zero_copy_only=False)
        }  # fmt: skip
    names = rows["scheme_id"].to_numpy(zero_copy_only=False)
    named = pa.array([schemes[name] for name in names], pa.string())
    place = rows.schema.get_field_index("scheme_id")
    with stage(port.root, TABLE, provider, rows.set_column(place, "scheme_id", named)) as staged:
        return port.commit(staged)


__all__ = [
    "ALWAYS",
    "MISSING",
    "NOT_KEPT",
    "OLD",
    "SCHEMA",
    "SOURCE",
    "TABLE",
    "UNAVAILABLE",
    "UNDATED",
    "Answer",
    "SectorsAt",
    "admit",
    "answers",
    "answers_itself",
    "at",
    "count",
    "held_before",
    "of_lake",
    "read_at",
    "standing",
    "storage_of",
    "tell",
]
