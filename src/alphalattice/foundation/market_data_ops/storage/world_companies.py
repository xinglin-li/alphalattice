"""What world must hold for its prices and companies to be read by themselves: the basis a
provider's prices come in, each company's name, and the index lists it stands in.

The workspace knows all three: its market profile the basis, its candidate list the indexes, and
the owner of the companies' names the names. A reader of the catalog alone holds none of them, so
the Host writes them to world when one differs from what was written last (`admit_companies`)."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from contextlib import closing
from datetime import UTC, date, datetime
from functools import partial
from pathlib import Path
from typing import Any, Final, NamedTuple

import numpy as np

from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.data.market_days import session_of
from alphalattice.control.workspace_runtime.database import open_workspace_database, table_columns
from alphalattice.control.workspace_runtime.storage.readiness import WorkspaceReadinessRepository
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.data_layer.chain import canonical, digest
from alphalattice.foundation.data_layer.store import KNOWN, newest
from alphalattice.foundation.market_data_ops.sources.manifest import FUND, MarketProfile
from alphalattice.kernel import storage
from alphalattice.markets import market

from . import world_reads
from .listing_ids import asked_listing, world_listing
from .price_basis import bases, tell_basis
from .world import (
    DISPLAY_ALIAS,
    LATEST,
    MARKET_OBSERVED,
    _log_rows,
    _record_admission_summary,
)

COMPANIES: Final = "companies"
"""The dataset its admissions are recorded as."""
FUNDS: Final = (FUND, "US_MARKET_REFERENCE")
LIST: Final = "index-list/"
"""What a list's universe is named after, before the list's own name: `index-list/SP500`."""
_FILED: Final = (
    "SELECT DISTINCT j.value FROM event e, json_each(e.attrs, '$.names_filed') j"
    " WHERE e.type = 'admission' AND json_extract(e.attrs, '$.dataset') = ?"
)
"""The listings whose name a register of issuers settled."""
BASIS_NOT_TOLD: Final = "market_data.price_basis_not_told"
_LAST: Final = (
    "SELECT json_extract(attrs, '$.mark'), json_extract(attrs, '$.published_lists'), occurred_us"
    " FROM event WHERE type = 'admission' AND json_extract(attrs, '$.dataset') = ?"
    " AND subject_id = ? ORDER BY seq DESC LIMIT 1"
)
_PUBLISHED: Final = (
    "SELECT published.key, max(published.value) FROM event"
    " JOIN json_each(event.attrs, '$.published_lists') AS published"
    " WHERE event.type = 'admission' AND json_extract(event.attrs, '$.dataset') = ?"
    " AND published.key IN (SELECT value FROM json_each(?)) GROUP BY published.key"
)
_TOLD: Final = (
    "SELECT max(published.value) FROM event"
    " JOIN json_each(event.attrs, '$.published_lists') AS published"
    " WHERE event.type = 'admission' AND json_extract(event.attrs, '$.dataset') = ?"
    " AND published.key = ? AND event.occurred_us <= ?"
)
_LEGACY_PUBLICATIONS: Final = (
    "SELECT json_extract(attrs, '$.lists_as_of') FROM event"
    " WHERE type = 'admission' AND json_extract(attrs, '$.dataset') = ?"
    " AND json_extract(attrs, '$.lists_as_of') IS NOT NULL"
)


def admit_companies(
    database: Path,
    workspace_id: str,
    names: Mapping[str, str],
    filed: Collection[str] | None = None,
) -> dict[str, Any] | None:
    """Write to world the price basis of the workspace's provider, the names of its companies by
    their symbols (`names`), of which those of `filed` are the names they file under and the
    others their list's, and the index lists of its candidate list. With no register of issuers at
    hand (`filed` is None) a name another workspace was told from one stands. None when nothing
    differs from its last admission, and with no Host history, market database or market profile. A
    company world does not hold yet waits for its prices; a list older than the one world took
    last moves none. Another writer is not waited for: while one has world nothing is written, and
    `waits_since` is when the last admission was, None before the first."""
    port = history.store()
    if port is None or not database.is_file():
        return None
    # A company world has no listing of yet is left out of the mark too: once its prices come it
    # stands, the mark differs, and it is named.
    (profiles, providers, bases), listings = _workspace(database, port)
    if not providers:
        return None
    asked = {
        "basis": dict(zip(providers, bases, strict=True)),
        "names": {listings[one]: names[one] for one in names if one in listings},
    }
    if filed is None:
        settled = {one for (one,) in port.log.read(_FILED, (COMPANIES,))}
        asked["names"] = {one: asked["names"][one] for one in asked["names"].keys() - settled}
    lists, observed = _lists(database, profiles, listings)
    held = port.log.read(_LAST, (COMPANIES, workspace_id))
    last_mark, last_lists, last_at = held[0] if held else (None, None, None)
    mark = None
    if last_lists is not None and json.loads(last_lists) == observed:
        mark = digest(canonical([asked, lists, observed]))
        if mark == last_mark:
            return None
    with port.writing_now() as lake:
        if lake is None:
            return {"waits_since": last_at}
        if lists:
            published = dict(port.log.read(_PUBLISHED, (COMPANIES, json.dumps(tuple(lists)))))
            prior_indexes = lists.keys() - published.keys()
            if prior_indexes:
                published.update(_legacy_publications(port, lake, prior_indexes))
            admitted = {
                name: stamp for name, stamp in observed.items() if stamp >= published.get(name, "")
            }
            if admitted != observed:
                observed = admitted
                lists = {name: lists[name] for name in admitted}
                mark = None
        mark = mark or digest(canonical([asked, lists, observed]))
        # The workspace's completed mark describes only what made it through this write.
        current = port.log.read(_LAST, (COMPANIES, workspace_id))
        if current and current[0][0] == mark:
            return None
        started = port.log.clock()
        named_by = sorted(listings[one] for one in filed or () if one in listings)
        for provider, basis in asked["basis"].items():
            tell_basis(workspace_id, provider, basis)
        with port.admitting():
            known = f'{started} AS "{KNOWN}"'
            lineage = port.log.require_lineage("provider", min(asked["basis"]))
            rows = {"listing": _name(port, lake, lineage, asked["names"], known)}
            if lists:
                rows["universe_member"] = _place(port, lake, lineage, lists, observed, known)
            port.after_commit(
                partial(
                    _record_admission_summary,
                    workspace_id,
                    sorted(asked["basis"]),
                    {
                        "dataset": COMPANIES,
                        "mark": mark,
                        "published_lists": observed,
                        "rows": rows,
                        "names_filed": named_by,
                    },
                    started,
                )
            )
    return {"rows": rows}


def name_asked(profile: MarketProfile, names: Mapping[str, str]) -> None:
    """Write to world what a statement needs of companies no list holds: the basis the prices of
    `profile`'s provider come in, and each company's name, by its listing."""
    if (port := history.store()) is None:
        return
    opened = history.opened_log()
    with port.writing() as lake:
        if opened is not None:
            tell_basis(opened[1], profile.provider, profile.daily_price_basis)
        lineage = port.log.require_lineage("provider", profile.provider)
        with port.admitting():
            known = f'{port.log.clock()} AS "{KNOWN}"'
            _name(port, lake, lineage, {asked_listing(one): names[one] for one in names}, known)


def indexes() -> tuple[str, ...]:
    """The index lists the store holds, each by its name."""
    rows = _log_rows(
        "SELECT substr(name, ?) FROM definition_lineage"
        " WHERE family = 'universe' AND name LIKE ? ORDER BY name",
        (len(LIST) + 1, f"{LIST}%"),
    )
    return tuple(name for (name,) in rows)


class IndexDays(NamedTuple):
    """An index on some days, by the store's own listings."""

    members: dict[date, frozenset[str]]
    symbols: dict[str, str]
    """What each of its companies is called today."""
    known_from: date | None
    """The first of the days that has its own members, where those first known stand in on others;
    None where every day has its own, or none has."""
    stood_in: int
    """On how many of the days they stand in."""
    read_from: dict[date, tuple[date, int]]
    """Of which day each one's members are, and the moment they are read at."""


class Unlisted(NamedTuple):
    """What the workspace's newest list of an index names and world has no listing of."""

    symbols: tuple[str, ...]
    day: date
    """The session day the list is of."""
    read_us: int
    """When it was read, in microseconds."""


def index_days(index: str, known: Mapping[date, int]) -> IndexDays:
    """Who was in `index` on each of `known`'s days, as known at the day's moment, in
    microseconds. Before the store first knew the index, or for a day before its first members,
    those first members stand in, which is said of each day by itself."""
    port = history.store()
    assert port is not None  # it holds the index
    with storage.cursor(port.lake) as cursor:
        rows = cursor.execute(
            "SELECT m.listing_id::VARCHAR AS listing, m.valid_from AS since,"
            " coalesce(m.valid_to, DATE '9999-12-31') AS until,"
            " epoch_us(m.known_asof) AS known,"
            f" coalesce(epoch_us(m.visible_to), {LATEST}) AS gone,"
            " coalesce(a.symbol, m.listing_id::VARCHAR) AS symbol"
            " FROM universe_member_versions m"
            " LEFT JOIN (SELECT listing_id, arg_max(symbol, valid_from) AS symbol"
            f" FROM provider_symbol_asof({LATEST}) WHERE provider_id = ? GROUP BY listing_id) a"
            " USING (listing_id) WHERE m.universe_id = ? AND NOT m.retracted"
            " AND m.visible_to IS DISTINCT FROM TIMESTAMPTZ '-infinity'",
            [
                port.log.require_lineage("provider", DISPLAY_ALIAS),
                port.log.require_lineage("universe", LIST + index),
            ],
        ).fetchnumpy()
    since, until = (rows[name].astype("datetime64[D]") for name in ("since", "until"))
    learned = int(min(rows["known"], default=0))
    members: dict[date, frozenset[str]] = {}
    stood_in, own = 0, list[date]()
    read_from: dict[date, tuple[date, int]] = {}
    for session, at in known.items():
        seen = (rows["known"] <= max(at, learned)) & (max(at, learned) < rows["gone"])
        day = np.datetime64(session, "D")
        on = max([day, *np.sort(since[seen])[:1]])
        members[session] = frozenset(rows["listing"][seen & (since <= on) & (on < until)])
        read_from[session] = on.item(), max(at, learned)
        if at < learned or day < on:
            stood_in += 1
        else:
            own.append(session)
    called = dict(zip(rows["listing"], rows["symbol"], strict=True))
    known_from = min(own) if stood_in and own else None
    return IndexDays(members, called, known_from, stood_in, read_from)


def list_told_on(index: str, known_us: int) -> date | None:
    """The day of the newest list of `index` that the store had taken by a moment, in microseconds;
    None where it did not record the day of the lists it took then."""
    told = [stamp for (stamp,) in _log_rows(_TOLD, (COMPANIES, index, known_us)) if stamp]
    return _told_in(_utc_stamp(told[0])) if told else None


def unlisted(database: Path, index: str) -> Unlisted | None:
    """The companies of the workspace's newest list of `index` that world has no listing of, by
    symbol, which `index_days` cannot name; None where the workspace holds no list of it."""
    port = history.store()
    assert port is not None  # it holds the index
    (profiles, _, _), listings = _workspace(database, port)
    rosters, observed = _rosters(database, profiles)
    if index not in rosters:
        return None
    read = _utc_stamp(observed[index])
    return Unlisted(
        tuple(sorted(rosters[index] - listings.keys())),
        _told_in(read),
        world_reads.cutoff(read),
    )


def _told_in(read: datetime) -> date:
    """The session an index's list was read in. An index names no market here, so its day is that
    of the market a listing naming none is of."""
    return session_of(market(None), read)


def _utc_stamp(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    return (stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=UTC)).astimezone(UTC)


def _legacy_publications(port: Any, lake: Any, indexes: set[str]) -> dict[str, str]:
    """The old summaries guarded every known roster with one shared observation."""
    lineages = dict(
        port.log.read(
            "SELECT definition_id, substr(name, ?) FROM definition_lineage"
            " WHERE family = 'universe' AND name IN (SELECT value FROM json_each(?))",
            (len(LIST) + 1, json.dumps(sorted(LIST + name for name in indexes))),
        )
    )
    if not lineages:
        return {}
    latest = max(
        (_utc_stamp(at) for (at,) in port.log.read(_LEGACY_PUBLICATIONS, (COMPANIES,))),
        default=None,
    )
    if latest is None:
        return {}
    (held,) = _columns(
        lake.sql(
            "SELECT DISTINCT universe_id FROM lake.world.universe_member"
            " WHERE universe_id IN (SELECT unnest(?::VARCHAR[]))",
            params=[list(lineages)],
        )
    )
    stamp = latest.isoformat(timespec="microseconds")
    return {lineages[universe]: stamp for universe in held}


def _standing(port: Any) -> frozenset[str]:
    """The listings world holds."""
    with closing(storage.cursor(port.lake)) as cursor:
        (listing,) = _columns(
            cursor.sql(f"SELECT listing_id::VARCHAR FROM {newest('listing')} WHERE NOT retracted")
        )
    return frozenset(listing)


def _columns(relation: Any) -> list[list[Any]]:
    """A small relation's columns, each a list."""
    return [
        list(column.to_numpy(zero_copy_only=False)) for column in relation.to_arrow_table().columns
    ]


def _workspace(database: Path, port: Any) -> tuple[list[list[Any]], dict[str, str]]:
    """The workspace's profiles, each one's provider and price basis; and the world listing of each
    of its companies world holds, by symbol."""
    with closing(open_workspace_database(database, read_only=True)) as connection:
        if not table_columns(connection, "market_profile"):
            return [[], [], []], {}
        profiles = _columns(
            connection.sql(
                "SELECT market_profile_id, provider, daily_price_basis FROM market_profile"
                " ORDER BY 1"
            )
        )
        held_as = _held_as(connection)
    stands = _standing(port)
    known_as = ((symbol, world_listing(one)) for symbol, one in held_as.items())
    return profiles, {symbol: listing for symbol, listing in known_as if listing in stands}


def _held_as(connection: Any) -> dict[str, str]:
    """The workspace's own id of each company it holds, by symbol."""
    found = _columns(connection.sql("SELECT display_symbol, listing_id FROM listing"))
    return dict(zip(*found, strict=True))


def held_as(database: Path) -> dict[str, str]:
    """The workspace's own id of each company its store holds, by symbol; none without a store."""
    if not database.is_file():
        return {}
    with closing(open_workspace_database(database, read_only=True)) as connection:
        return _held_as(connection) if table_columns(connection, "listing") else {}


def _lists(
    database: Path, profiles: list[str], listings: Mapping[str, str]
) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Each index's companies by world listing and the observation they come from."""
    rosters, observed = _rosters(database, profiles)
    return {
        index: sorted({listings[one] for one in symbols if one in listings})
        for index, symbols in rosters.items()
    }, observed


def _rosters(database: Path, profiles: list[str]) -> tuple[dict[str, set[str]], dict[str, str]]:
    """Each index's companies by symbol, by its newest list here, and when that was read."""
    lists: dict[str, set[str]] = {}
    observed: dict[str, str] = {}
    readiness = WorkspaceReadinessRepository(database.parent)
    for profile in profiles:
        record = readiness.load(profile)
        document: Any = record.active_candidate_manifest_document if record else None
        if document is None:
            continue
        stamps = {
            str(source["index"]): _utc_stamp(source["retrieved_at"]).isoformat(
                timespec="microseconds"
            )
            for source in document["sources"]
        }
        for index, published_at in stamps.items():
            if published_at > observed.get(index, ""):
                observed[index] = published_at
                lists[index] = set()
        for one in document["candidates"]:
            for source in one["source_memberships"]:
                index = str(source["index"])
                if observed[index] == stamps[index]:
                    lists[index].add(str(one["symbol"]))
    return lists, observed


def price_basis(database: Path, provider: str) -> str:
    """The basis a provider's prices come in, for the workspace whose store is `database`.

    Raises:
        DataError: `market_data.price_basis_not_told` where neither the provider's definition nor
            the workspace says one.
    """
    defined, own = bases(_log_rows, world_reads.workspace(database), provider)
    if (basis := own or defined) is None:
        raise DataError(
            f"nothing here says in what basis the prices of {provider} come: open the workspace"
            " again, which tells it from the workspace's own profile",
            code=BASIS_NOT_TOLD,
        )
    return basis


def funds(listings: Collection[str]) -> frozenset[str]:
    """Those of these names, by the workspace's own ids of the listings, that are funds: the one it
    holds as its market, and each its source said is one when it was asked about."""
    with world_reads.session() as cursor:
        if cursor is None or not listings:
            return frozenset()
        (own,) = _columns(
            cursor.sql(
                "SELECT own FROM (SELECT unnest(?::VARCHAR[]) AS own, unnest(?::UUID[]) AS id) a"
                f" JOIN {newest('listing')} h ON h.listing_id = a.id"
                " WHERE NOT h.retracted AND h.universe_class IN (SELECT unnest(?::VARCHAR[]))",
                params=[list(listings), list(map(world_listing, listings)), list(FUNDS)],
            )
        )
    return frozenset(own)


class Called(NamedTuple):
    """What a company is called today, and the name it went by before; None where it had none."""

    name: str
    former: str | None


def called(listings: Sequence[str]) -> dict[str, Called]:
    """Each company's name, by the workspace's own ids of the listings; one the store has no name
    of is absent, and so is every one where this process can open no catalog."""
    with world_reads.session() as cursor:
        if cursor is None or not listings:
            return {}
        rows = cursor.sql(
            "WITH said AS (SELECT a.own, r.version_id, r.issuer_name AS name,"
            " coalesce(r.known_at, r.known_asof) AS since FROM lake.world.listing r"
            " JOIN (SELECT unnest(?::VARCHAR[]) AS own, unnest(?::UUID[]) AS id) a"
            " ON a.id = r.listing_id WHERE NOT r.retracted AND r.issuer_name IS NOT NULL),"
            " today AS (SELECT own, arg_max(name, since) AS name FROM said"
            f" SEMI JOIN {newest('listing')} USING (version_id) GROUP BY own)"
            " SELECT own, any_value(t.name) AS name,"
            " arg_max(s.name, s.since) FILTER (WHERE s.name <> t.name) AS former"
            " FROM today t JOIN said s USING (own) GROUP BY own",
            params=[list(listings), list(map(world_listing, listings))],
        )
        return {
            own: Called(name, former) for own, name, former in zip(*_columns(rows), strict=True)
        }


def _written(port: Any, lake: Any, table: str, provider: str, asked: Any, query: str) -> int:
    """How many rows of `table` world wrote from `query`, which reads what was `asked` of it."""
    lake.register("asked", asked)
    try:
        moved = lake.sql(query).to_arrow_table()
    finally:
        lake.unregister("asked")
    return port.publish(table, provider, moved, MARKET_OBSERVED).rows if moved.num_rows else 0


def _name(port: Any, lake: Any, provider: str, names: Mapping[str, str], known: str) -> int:
    """Each listing world holds under another name than `names` gives, written again with it."""
    asked = _table(listing_id=list(names), issuer_name=list(names.values()))
    return _written(
        port,
        lake,
        "listing",
        provider,
        asked,
        "SELECT h.listing_id::VARCHAR AS listing_id, h.market_id::VARCHAR AS market_id,"
        " h.universe_class, h.currency, a.issuer_name, h.first_session::VARCHAR AS first_session,"
        f" h.last_session::VARCHAR AS last_session, {known} FROM {newest('listing')} h"
        " JOIN asked a ON a.listing_id = h.listing_id::VARCHAR"
        " WHERE NOT h.retracted AND h.issuer_name IS DISTINCT FROM a.issuer_name ORDER BY 1",
    )


def _place(
    port: Any,
    lake: Any,
    provider: str,
    lists: Mapping[str, list[str]],
    observed: Mapping[str, str],
    known: str,
) -> int:
    """Publish each list at its source day, correcting any earlier reading of that day."""
    universes = {
        name: history.define(
            "universe", LIST + name, f"The companies of {name}, as its source names them."
        )
        for name in lists
    }
    # Keep an empty list in the request so its departed companies are still closed.
    days = {name: _told_in(_utc_stamp(stamp)).isoformat() for name, stamp in observed.items()}
    pairs = [
        (universes[name], one, days[name])
        for name, members in lists.items()
        for one in members or (None,)
    ]
    return _written(
        port,
        lake,
        "universe_member",
        provider,
        _table(
            universe_id=[u for u, _, _ in pairs],
            listing_id=[one for _, one, _ in pairs],
            observed_day=[day for _, _, day in pairs],
        ),
        "WITH supplied AS (SELECT universe_id, listing_id, observed_day::DATE AS day FROM asked),"
        " days AS (SELECT DISTINCT universe_id, day FROM supplied),"
        " last AS (SELECT h.universe_id, h.listing_id::VARCHAR AS listing_id,"
        " h.valid_from, h.valid_to, d.day"
        f" FROM {newest('universe_member')} h JOIN days d USING (universe_id) WHERE NOT h.retracted"
        " QUALIFY row_number() OVER (PARTITION BY h.universe_id, h.listing_id"
        " ORDER BY h.valid_from DESC) = 1),"
        " moved AS (SELECT universe_id, listing_id, CASE WHEN l.valid_to = a.day"
        " THEN l.valid_from ELSE a.day END AS valid_from, NULL::DATE AS valid_to,"
        " false AS retracted FROM supplied a LEFT JOIN last l USING (universe_id, listing_id)"
        " WHERE listing_id IS NOT NULL AND (l.valid_from IS NULL OR l.valid_to IS NOT NULL)"
        " UNION ALL"
        " SELECT universe_id, listing_id, valid_from,"
        " CASE WHEN valid_from < l.day THEN l.day END, valid_from >= l.day"
        " FROM last l ANTI JOIN supplied USING (universe_id, listing_id) WHERE valid_to IS NULL)"
        " SELECT universe_id, listing_id, valid_from::VARCHAR AS valid_from,"
        f" valid_to::VARCHAR AS valid_to, retracted, {known} FROM moved ORDER BY 1, 2",
    )


def _table(**columns: Sequence[str | None]) -> Any:
    import pyarrow as pa  # lazy: the optional data extra, as DuckDB

    return pa.table({name: pa.array(held, pa.string()) for name, held in columns.items()})
