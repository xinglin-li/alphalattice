"""The rows, the prices, the count and the keeping an agent's blocks are handed (tools.table)."""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final
from uuid import uuid4

import numpy as np
import pyarrow as pa
from numpy.typing import NDArray

from alphalattice.capabilities.data import market_days
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.arrow_identity import arrow_table_content_hash
from alphalattice.capabilities.domain_contracts.own_file import own_file
from alphalattice.control.product_host.verdicts.index_days import project_held_prices
from alphalattice.control.task_control.file_list import OWN_LIST
from alphalattice.control.workspace_runtime.storage.capacity import free_floor_shortfall
from alphalattice.foundation.data_layer import (
    asking,
    history,
    history_file_tries,
    table_rows,
    tables,
    world_tables,
)
from alphalattice.foundation.data_layer.calls import record_price_read
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.sql_read import price_days
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    listed,
    lived_days,
    own_list_since,
    sessions_held,
    strategy_days,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.publication.projection import ProjectedColumns
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    RawMarket,
    market_store,
)
from alphalattice.foundation.market_data_ops.storage.listing_markets import own_market
from alphalattice.foundation.market_data_ops.storage.world_reads import cutoff
from alphalattice.interface.local_application.cli_contract import REQUEST_PROVENANCE
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.identity import identity_blake3
from alphalattice.kernel.storage import drop, hold
from alphalattice.protocols.plugin_contract import readers

from .data_question import INDEX, factors_here, told
from .day_facts import listing_prices

if TYPE_CHECKING:
    from .portfolio_operations_core import _PortfolioOperationsCore

AT_MOST: Final = 512_000_000
"""How many bytes one table's file may take."""
_NAME: Final = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")


def _opened() -> tuple[HostLog, str, Path]:
    opened = history.opened_log()
    if opened is None:
        raise readers.NotHeld("experience.history_unavailable")
    return *opened, history.data_root()


@contextmanager
def _staged(root: Path) -> Iterator[Path]:
    """A file's place under the store's own staging, held as an admission's is: a Host's start
    clears what nobody holds."""
    (root / "staging").mkdir(parents=True, exist_ok=True)
    folder = root / "staging" / f"table-{uuid4().hex}"
    lock = folder.with_suffix(".lock")
    held = hold(lock)  # before the folder, so no start sees the folder unheld
    if held is None:
        raise readers.NotHeld("experience.history_unavailable")
    try:
        folder.mkdir()
        yield folder / "rows.parquet"
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        drop(held, lock)


def rows_of(
    operations: _PortfolioOperationsCore,
    source: str,
    *,
    roster_days: Sequence[date] = (),
    roster_names: Sequence[str] = (),
    resolve_names: Sequence[str] = (),
    known_us: int | None = None,
    exact: bool = True,
) -> readers.TableRows:
    """The rows a table begins from: a table's by its name, a SELECT's over the market's views, or
    a person's CSV or Parquet by its path. A SELECT reads what was known at `known_us` where that
    is given.

    Raises:
        readers.NotHeld: The table is unknown, the statement or file cannot be read, or the
            table is too large. The refusal says what to change.
    """
    if roster_days:
        return _list_rows(operations, roster_days, roster_names, resolve_names)
    rows = _source_rows(operations, source, known_us, exact=exact)
    if not resolve_names:
        return rows
    market = MarketDataRepository(operations.workspace_session.workspace)
    try:
        matches = _symbol_listings(market, _listing_names(market), set(resolve_names))
    except DataError as error:
        raise readers.NotHeld("table.expected_unreadable") from error
    return replace(rows, listing_matches=_matched(matches, resolve_names))


def _source_rows(
    operations: _PortfolioOperationsCore, source: str, known_us: int | None, *, exact: bool
) -> readers.TableRows:
    """Read a held table, statement or file without resolving its symbol keys."""
    log, workspace, root = _opened()
    if _NAME.fullmatch(source):
        made = tables.held(log, root, workspace, source)
        if made is None:
            raise readers.NotHeld(
                "table.unknown", asked=source, tables=tables.names(log, workspace)
            )
        if made.body is None:
            return readers.TableRows(None, _sessions(()), made.steps, made.through, made.name)
        read = tables.read_rows(made.body, made.card)
        _record_table_lineage(made.steps)
        return readers.TableRows(
            read,
            _of(read),
            made.steps,
            made.through,
            made.name,
            market_advanced=made.market_advanced,
            market_from_seq=made.market_from_seq,
        )
    with _staged(root) as to:
        try:
            if tables.STATEMENT.match(source):
                waits = partial(told, operations, source)
                said = history.read_table(
                    statement=source,
                    to=to,
                    at_most=AT_MOST,
                    waits=waits,
                    factors=factors_here(operations, by_us=known_us),
                    cutoff_us=known_us,
                    exact=exact,
                )
            else:
                said = asking.read_file(_file(source), to=to, at_most=AT_MOST)
        except DataError as error:
            raise readers.NotHeld(
                error.failure.code, statement_error=error.failure.message
            ) from error
        if said is None:
            raise readers.NotHeld("experience.history_unavailable")
        if tables.STATEMENT.match(source):
            record_price_read(price_days(source))
        read = tables.read_rows(to, said["columns"], exact=exact)
    if said["through"] is None:
        read = _by_our_names(read)
    steps = {"from": source, "do": []}
    if any(one.whole_precision is not None for one in read.values()):
        steps["exact"] = True
    return readers.TableRows(
        read,
        _of(read),
        steps,
        said["through"],
        notes=tuple(said["notes"]),
        by_the_price_traded=said.get("by_the_price_traded"),
    )


def _record_table_lineage(steps: Mapping[str, Any]) -> None:
    """Use the source and joined sources already recorded with a kept table."""
    source = steps.get("from")
    if isinstance(source, str) and tables.STATEMENT.match(source):
        record_price_read(price_days(source))
    for step in steps.get("do", ()):
        if (
            step.get("after")
            or (step.get("left") and {"size", "beta"}.intersection(step["left"].get("of", ())))
            or any(re.search(r"\bmarket\b", formula) for formula in step.get("new", {}).values())
        ):
            record_price_read((date.min, date.max))
        if joined := step.get("join", {}).get("made_by"):
            _record_table_lineage(joined)


def _list_rows(
    operations: _PortfolioOperationsCore,
    days: Sequence[date],
    asked: Sequence[str],
    resolve_names: Sequence[str],
) -> readers.TableRows:
    """The recorded roster at each formation day, never the current list projected backward."""
    workspace = operations.workspace_session.workspace
    market = MarketDataRepository(workspace)
    try:
        names = _listing_names(market)
        matches = _symbol_listings(market, names, set(asked) | set(resolve_names))
        if asked:
            for symbol in asked:
                if len(matches[symbol]) != 1:
                    raise readers.NotHeld("table.coverage_keys_differ", asked=symbol)
            each = tuple(next(iter(matches[symbol])) for symbol in asked)
            by_day = dict.fromkeys(days, each)
        else:
            if days[0] < own_list_since(workspace):
                raise readers.NotHeld("table.expected_unreadable")
            by_day = listed(
                workspace,
                days,
                now_us=cutoff(utc_now()),
                lived=lived_days(history.read_forward_record()),
            )
    except (DataError, KeyError) as error:
        raise readers.NotHeld("table.expected_unreadable") from error
    sessions = np.asarray(days, dtype="datetime64[D]")
    counts = [len(by_day[day]) for day in days]
    listings = [listing for day in days for listing in by_day[day]]
    if not listings:
        raise readers.NotHeld("table.expected_unreadable")
    if set(listings) - names.keys():
        raise readers.NotHeld("table.expected_unreadable")
    symbols = list(asked) * len(days) if asked else [names[listing] for listing in listings]
    columns = {
        "day": readers.TableColumn(np.repeat(sessions, counts), 0, in_shares=0),
        "symbol": readers.TableColumn(np.asarray(symbols), 0, in_shares=0),
        "listing_id": readers.TableColumn(np.asarray(listings), 0, in_shares=0),
    }
    return readers.TableRows(
        columns,
        _of(columns),
        {"from": "list", "do": []},
        None,
        listing_matches=_matched(matches, resolve_names),
    )


def _matched(matches: Mapping[str, set[str]], symbols: Sequence[str]) -> dict[str, tuple[str, ...]]:
    return {symbol: tuple(sorted(matches[symbol])) for symbol in symbols}


def _symbol_listings(
    market: MarketDataRepository, known: Mapping[str, str], symbols: set[str]
) -> dict[str, set[str]]:
    """Match workspace listings by their name and stored provider aliases."""
    sought = {symbol: symbol.strip().upper().replace("-", ".") for symbol in symbols}
    matches: dict[str, set[str]] = {key: set() for key in sought.values()}
    for listing, symbol in known.items():
        if symbol in matches:
            matches[symbol].add(listing)
    if not known or not matches:
        return {symbol: matches[key] for symbol, key in sought.items()}
    with market.market_reads(listings=sorted(known)) as (connection, tables):
        aliases = connection.sql(
            f"SELECT DISTINCT listing_id, replace(upper(provider_symbol), '-', '.') AS symbol"
            f" FROM {tables['mappings']} WHERE listing_id IN (SELECT unnest(?))"
            " AND replace(upper(provider_symbol), '-', '.') IN (SELECT unnest(?))",
            params=[list(known), sorted(matches)],
        ).to_arrow_table()
    for listing, symbol in zip(
        aliases.column("listing_id").to_numpy(zero_copy_only=False),
        aliases.column("symbol").to_numpy(zero_copy_only=False),
        strict=True,
    ):
        matches[symbol].add(listing)
    return {symbol: matches[key] for symbol, key in sought.items()}


def _listing_names(market: MarketDataRepository) -> dict[str, str]:
    """The workspace's durable listings and their recorded display names."""
    manifest = workspace_manifest(market)
    sources = market.research_listing_sources(manifest)
    revisions = set(sources.values()) - {manifest.revision_sha256}
    own = {row.listing_id: row.symbol for row in manifest.listings}
    for revision in sorted(revisions):
        for row in market.load_universe_manifest_revision(revision).listings:
            if sources.get(row.listing_id) == revision:
                own[row.listing_id] = row.symbol
    return own


def _market_exits(market: MarketDataRepository, listings: Sequence[str]) -> dict[str, date]:
    """Only a stored delisting date under the listing's selected market-price provider."""
    if not listings:
        return {}
    with market.market_reads(listings=listings) as (connection, tables):
        rows = connection.sql(
            f"SELECT listing_id, effective_to FROM {tables['mappings']}"
            " WHERE listing_id IN (SELECT unnest(?))"
            " QUALIFY effective_to IS NOT NULL AND lifecycle_state = 'DELISTED'"
            " AND row_number() OVER (PARTITION BY listing_id"
            " ORDER BY effective_from DESC NULLS LAST, provider, provider_symbol) = 1",
            params=[list(listings)],
        ).to_arrow_table()
    keys = rows.column("listing_id").to_numpy(zero_copy_only=False)
    exits = rows.column("effective_to").to_numpy().tolist()
    return dict(zip(keys, exits, strict=True))


def _file(source: str) -> Path:
    path = Path(source).expanduser()
    if path.suffix.lower() not in table_rows.READS:
        raise readers.NotHeld("table.source_unreadable", asked=source[:200])
    if not path.is_absolute() or not path.is_file():
        raise readers.NotHeld("table.file_missing", asked=source[:200])
    return path


_UNNAMED: Final = "column0"
"""What the reader calls a file's first column where its head is empty: a table's own days, as many
a program writes them."""


def _by_our_names(read: dict[str, readers.TableColumn]) -> dict[str, readers.TableColumn]:
    """A person's own columns under the names ours have, where the file has none of that name."""
    also = world_tables.SURFACE["columns_also"]
    named = {}
    for name, one in read.items():
        ours = also.get(name.lower(), name.lower())
        named[ours if ours in {"day", "symbol"} and ours not in read else name] = one
    if "day" not in named and _UNNAMED in named:
        named["day"] = named.pop(_UNNAMED)
    if "day" not in named:  # under whatever name, a file's only column of dates is its days
        dates = [name for name, one in named.items() if one.values.dtype.kind == "M"]
        if len(dates) == 1:
            named["day"] = named.pop(dates[0])
    return named


_BEGAN: Final = timedelta(days=40)
"""How long before its day a row's return may have begun: a month, and the session before it."""


def _of(read: Mapping[str, readers.TableColumn]) -> NDArray[np.datetime64]:
    """The sessions from a month and more before the rows' first day, where what its row returned
    began, to today or to their last where that is later."""
    if "day" not in read or not len(read["day"].values):
        return _sessions(())
    try:
        days = read["day"].values.astype("datetime64[D]")
    except ValueError as error:
        raise readers.NotHeld(
            "table.day_unreadable", asked=str(read["day"].values[0])[:40]
        ) from error
    days = days[~np.isnat(days)]
    if not len(days):
        return _sessions(())
    first, known = days.min().item(), market_days.first_known(own_market(OWN_LIST))
    if first < known:
        raise readers.NotHeld("table.before_calendar", asked=str(first), first=str(known))
    return _sessions((max(first - _BEGAN, known), max(days.max().item(), utc_now().date())))


def _sessions(span: tuple[date, date] | tuple[()]) -> NDArray[np.datetime64]:
    if not span:
        return np.empty(0, dtype="datetime64[D]")
    return market_days.sessions(own_market(OWN_LIST), *span)


def bars_of(
    operations: _PortfolioOperationsCore,
    names: Sequence[str],
    first: date,
    last: date,
    *,
    before: int = 0,
    ahead: int = 0,
    include_prices: bool = False,
    listing_ids: Sequence[str] = (),
    known_us: int | None = None,
    inspect_prices: bool = False,
    inspect_listings: Sequence[str | None] = (),
    share_coverage: bool = False,
    coverage_only: Sequence[str] = (),
) -> readers.TableBars:
    """The prices' own days of these shares over a span, with so many sessions before it and so
    many after, as they stand or as they were known at `known_us`."""
    sessions = _bar_sessions(first, last, before=before, ahead=ahead)
    if inspect_prices:
        result = _inspection_bars(
            operations,
            names,
            inspect_listings or listing_ids,
            sessions,
            before,
            share_coverage=share_coverage,
            coverage_only=coverage_only,
        )
    else:
        result = _price_bars(
            *(operations, names, sessions, before, include_prices, listing_ids), known_us=known_us
        )
        if ahead and not listing_ids:
            result = replace(result, ends=_ends(result))
    if len(sessions):
        record_price_read(
            (date.fromisoformat(str(sessions[0])), date.fromisoformat(str(sessions[-1])))
        )
    return result


def _ends(bars: readers.TableBars) -> NDArray[np.int64] | None:
    """The row of each name's last price where its prices stop, as a book reads it: none for as
    many sessions as a holding is kept without one, up to the last the market has here. No day
    but those already read is looked at, so a name that trades again after them counts too."""
    from alphalattice.investment.portfolio_strategy_lab.application import (  # lazy: on use
        decision_updates,
    )

    market = np.flatnonzero(np.isfinite(bars.market))
    if not len(market):
        return None
    through = int(market[-1])
    seen = np.isfinite(bars.returns) | np.isfinite(bars.traded)
    last = np.where(seen.any(axis=0), len(seen) - 1 - np.argmax(seen[::-1], axis=0), -1)
    stops = (last >= 0) & (through - last >= decision_updates.SESSIONS_WITHOUT_A_BAR)
    if not stops.any():
        return None
    return np.append(np.where(stops, last, -1), through)


def _bar_sessions(first: date, last: date, *, before: int, ahead: int) -> NDArray[np.datetime64]:
    around = timedelta(days=10)  # the longest the exchange was closed, and a week of days off
    span = first - around - 2 * before * timedelta(days=1), last + around + 2 * ahead * timedelta(1)
    every = _sessions(span)
    at = int(np.searchsorted(every, np.datetime64(first)))
    end = int(np.searchsorted(every, np.datetime64(last), side="right"))
    return every[at - before : end + ahead]


def _price_bars(
    operations: _PortfolioOperationsCore,
    names: Sequence[str],
    sessions: NDArray[np.datetime64],
    before: int,
    include_prices: bool,
    listing_ids: Sequence[str],
    *,
    worth: NDArray[np.float64] | None = None,
    exits: Mapping[str, date] | None = None,
    known_us: int | None = None,
) -> readers.TableBars:
    wanted = [INDEX] if listing_ids else sorted({*names, INDEX})
    listed = ", ".join("'" + one.replace("'", "''") + "'" for one in wanted)
    close = ", close" if include_prices else ""
    statement = (
        f"SELECT day, symbol, total_return, close * volume AS traded{close} FROM price"
        f" WHERE day BETWEEN DATE '{sessions[0]}' AND DATE '{sessions[-1]}'"
        f" AND symbol IN ({listed})"
    )
    _, _, root = _opened()
    with _staged(root) as to:
        if (
            history.read_table(statement=statement, to=to, at_most=AT_MOST, cutoff_us=known_us)
            is None
        ):
            raise readers.NotHeld("experience.history_unavailable")
        held = table_rows.read(to)
    days = np.searchsorted(sessions, tables.values_of(held.column("day")))
    who = np.searchsorted(np.array(wanted), tables.values_of(held.column("symbol")).astype(str))
    panels = []
    for name in ("total_return", "traded"):
        panel = np.full((len(sessions), len(wanted)), np.nan)
        panel[days, who] = tables.values_of(held.column(name))
        panels.append(panel)
    market_returns = panels[0][:, wanted.index(INDEX)]
    if listing_ids:
        if worth is None:
            workspace = operations.workspace_session.workspace
            worth = _listed_worth(workspace, listing_ids, sessions)
            exits = _market_exits(MarketDataRepository(workspace), listing_ids)
        return readers.TableBars(
            panels[0][:, :0],
            panels[1][:, :0],
            market_returns,
            before,
            np.isfinite(worth),
            sessions,
            _last_price(sessions, days, tables.values_of(held.column("close"))),
            exits,
            worth,
        )
    mine = [wanted.index(one) for one in names]
    priced = None
    through = None
    if include_prices:
        priced = np.zeros((len(sessions), len(names)), dtype=bool)
        columns = np.full(len(wanted), -1, dtype=int)
        columns[mine] = np.arange(len(mine))
        chosen = columns[who] >= 0
        closes = tables.values_of(held.column("close"))
        priced[days[chosen], columns[who[chosen]]] = np.isfinite(closes[chosen])
        index = who == wanted.index(INDEX)
        through = _last_price(sessions, days[index], closes[index])
    return readers.TableBars(
        panels[0][:, mine],
        panels[1][:, mine],
        market_returns,
        before,
        priced,
        sessions if include_prices else None,
        through,
    )


def _inspection_bars(
    operations: _PortfolioOperationsCore,
    names: Sequence[str],
    listing_ids: Sequence[str | None],
    sessions: NDArray[np.datetime64],
    before: int,
    *,
    share_coverage: bool,
    coverage_only: Sequence[str],
) -> readers.TableBars:
    """Read raw closes, volume and corporate actions together from the retained tape."""
    market = market_store(MarketDataRepository(operations.workspace_session.workspace))
    if market is None or not len(sessions):
        raise readers.NotHeld("table.coverage_prices_not_held")
    given = tuple(listing_ids) if listing_ids else (None,) * len(names)
    unresolved = {name for name, key in zip(names, given, strict=True) if key is None}
    matches = _symbol_listings(market, _listing_names(market), unresolved) if unresolved else {}
    listings = tuple(
        key if key is not None else next(iter(matches[name])) if len(matches[name]) == 1 else None
        for name, key in zip(names, given, strict=True)
    )
    scope = tuple(dict.fromkeys(one for one in listings if one is not None))
    if not scope:
        raise readers.NotHeld("table.coverage_prices_not_held")
    first, last = sessions[0].item(), sessions[-1].item()
    price_scope = scope
    if coverage_only:
        # An alias requested by check can resolve to a coverage-only key.
        extra = set(coverage_only) - {
            listing for key, listing in zip(given, listings, strict=True) if key is None
        }
        ranges = market.listing_raw_ranges(sorted(extra), through=last) if extra else {}
        price_scope = tuple(key for key in scope if key not in extra or key in ranges)
    try:
        held = market.raw_market(price_scope, first=first, through=last)
    except ValueError as error:
        if str(error) != "listing has no provider mapping":
            raise
        raise readers.NotHeld("table.coverage_prices_not_held") from error
    except KeyError as error:
        if not error.args or error.args[0] not in price_scope:
            raise
        raise readers.NotHeld("table.coverage_prices_not_held") from error
    close = np.full((len(sessions), len(listings)), np.nan)
    volume, actions = close.copy(), np.zeros(close.shape, dtype=bool)
    for column, listing in enumerate(listings):
        if listing is None or (bars := held.bars.get(listing)) is None or not bars.num_rows:
            continue
        days = tables.values_of(bars.column("session_date"))
        _, rows, picked = np.intersect1d(sessions, days, return_indices=True)
        close[rows, column] = tables.values_of(bars.column("close"))[picked]
        volume[rows, column] = tables.values_of(bars.column("volume"))[picked]
        # Like the market's price reader, apply an action to the first held bar on or after it.
        dates = np.asarray(
            [one.effective_date for one in held.actions[listing]], dtype="datetime64[D]"
        )
        dates = dates[(dates >= sessions[0]) & (dates <= sessions[-1])]
        picked_actions = np.searchsorted(sessions[rows], dates)
        actions[rows[picked_actions[picked_actions < len(rows)]], column] = True
    priced = np.isfinite(close) & (close > 0)
    seen = np.flatnonzero(priced.any(axis=1))
    empty = close[:, :0]
    exits = _market_exits(market, scope)
    return readers.TableBars(
        empty,
        empty,
        np.empty(0),
        before,
        priced,
        sessions,
        str(sessions[seen[-1]]) if len(seen) else None,
        exits,
        inspection=readers.TablePriceInspection(listings, close, volume, actions),
        coverage=partial(_held_coverage, operations, market, held, exits)
        if share_coverage
        else None,
    )


def _held_coverage(
    operations: _PortfolioOperationsCore,
    market: MarketDataRepository,
    held: RawMarket,
    exits: Mapping[str, date],
    listings: Sequence[str],
    first: date,
    last: date,
    ahead: int,
) -> readers.TableBars:
    """Use the describe window and projection on its slice of the shared snapshot."""
    sessions = _bar_sessions(first, last, before=0, ahead=ahead)
    bars = {}
    for listing in listings:
        source = held.bars.get(listing)
        if source is None or not source.num_rows:
            continue
        days = tables.values_of(source.column("session_date"))
        left = int(np.searchsorted(days, sessions[0]))
        right = int(np.searchsorted(days, sessions[-1], side="right"))
        bars[listing] = source.slice(left, right - left)
    prices = project_held_prices(market, lambda: replace(held, bars=bars))
    worth = _aligned_worth(listings, sessions, prices)
    return _price_bars(operations, listings, sessions, 0, True, listings, worth=worth, exits=exits)


def cases_of(
    operations: _PortfolioOperationsCore,
    subjects: Mapping[str, str],
    sessions: Sequence[date],
    *,
    keyed: bool,
) -> tuple[readers.TableDataCase, ...]:
    """The scope's open Data Issues and the companies those sessions set aside."""
    return operations.data_issues.for_table(subjects, sessions, keyed=keyed)


def _last_price(
    sessions: NDArray[np.datetime64], rows: NDArray[np.intp], closes: NDArray[np.float64]
) -> str | None:
    held = rows[np.isfinite(closes)]
    return str(sessions[held.max()]) if len(held) else None


def _listed_worth(
    workspace: Path, listing_ids: Sequence[str], sessions: NDArray[np.datetime64]
) -> NDArray[np.float64]:
    """Align dividend-adjusted closing levels by identity, preserving absent closes."""
    prices = listing_prices(
        workspace, listing_ids, sessions[0].item(), sessions[-1].item(), asked_for=()
    )
    return _aligned_worth(listing_ids, sessions, prices)


def _aligned_worth(
    listing_ids: Sequence[str],
    sessions: NDArray[np.datetime64],
    prices: Mapping[str, ProjectedColumns],
) -> NDArray[np.float64]:
    worth = np.full((len(sessions), len(listing_ids)), np.nan)
    for column, listing in enumerate(listing_ids):
        if (held := prices.get(listing)) is not None:
            _, positions, picked = np.intersect1d(sessions, held.sessions, return_indices=True)
            worth[positions, column] = held.total_return[picked]
    return worth


def factors_of(
    operations: _PortfolioOperationsCore, days: Sequence[date]
) -> Iterator[readers.FactorDay]:
    """Where each name of the workspace's list stood on each of its factors at these closes, the
    oldest first, from the first day the workspace's prices begin."""
    from alphalattice.control.product_host.research_authoring import (  # lazy: for this alone
        feature_activations,
    )

    workspace = operations.workspace_session.workspace
    begins, through = sessions_held(workspace)
    selected = sorted(day for day in days if begins <= day <= through)
    read = strategy_days(
        workspace,
        feature_activations.workspace_feature_catalog(workspace),
        selected,
        now_us=cutoff(utc_now()),
        lived=lived_days(history.read_forward_record()),
    )
    try:
        for found in read:
            yield readers.FactorDay(found.table.day, found.table.names, found.table.ranks)
    except DataError as error:
        raise readers.NotHeld(error.failure.code, statement_error=error.failure.message) from error
    finally:
        if selected:
            record_price_read((selected[0], selected[-1]))


def look_ahead(operations: _PortfolioOperationsCore, spans: int) -> int:
    """Count one look at returns ahead, before what it shows is known; how many this goal has
    taken, or this session outside one."""
    log, workspace, _ = _opened()
    return tables.look(log, workspace, _looked_by(operations), spans)


def pair_look(operations: _PortfolioOperationsCore, pair: tuple[str, str]) -> int:
    """Count this pair once among the pairs this goal or session has asked about."""
    log, workspace, _ = _opened()
    first, second = map(_counted_as, pair)
    return tables.pair_look(log, workspace, _looked_by(operations), (first, second))


def _counted_as(name: str) -> str:
    """What a name is counted by: a person's file by a digest, so no path of theirs is kept."""
    if own_file(name) is None:
        return name
    return f"file:{identity_blake3(os.path.normcase(name).encode()).hexdigest()[:16]}"


def tries_told(
    _operations: object, columns: Mapping[str, readers.TableColumn], tried: int | None
) -> int:
    """Keep how many versions a person's own returns are said to be the best of, where that is more
    than was said of the same rows before; the most ever told of them, 1 where nobody said."""
    log, workspace, _ = _opened()
    cells = {name: np.asarray(columns[name].values).astype(str) for name in sorted(columns)}
    content = arrow_table_content_hash(pa.table(cells))
    sent = REQUEST_PROVENANCE.get()
    actor = ("agent", sent.vendor) if sent is not None and sent.vendor else ("host", "host")
    with log.unit(durable=tried is not None) as con:
        history_file_tries.tell_tries_in(
            log, con, workspace, content, tried, source="returns", actor=actor
        )
    return history_file_tries.tries_told(log, content)


def _looked_by(operations: _PortfolioOperationsCore) -> str:
    sent = REQUEST_PROVENANCE.get()
    goal = operations.goals.attributed_goal(sent)
    session = f"{sent.vendor}:{sent.session}" if sent is not None and sent.session else "unnamed"
    return session if goal is None else str(goal.goal_id)


def keep_table(
    _operations: object,
    name: str,
    columns: Mapping[str, readers.TableColumn],
    steps: Mapping[str, Any],
    through: str | None,
    *,
    always: bool = False,
    market_from_seq: int | None = None,
    blocks: str | None = None,
    sealed: tuple[str, int] | None = None,
    right: Callable[[str], object] = lambda _: None,
) -> readers.TableKept:
    """Keep a table's rows under a name, with the version of the `blocks` that made them and, where
    they were made for an update, its day and the moment it `sealed` its inputs at. Nothing is kept
    before `right` has been told what they hash to, and nothing where it raises.

    Raises:
        readers.NotHeld: The name is invalid, stands for other steps, or the table is too large.
    """
    log, workspace, root = _opened()
    if not _NAME.fullmatch(name):
        raise readers.NotHeld("table.name_invalid", asked=name[:80])
    try:
        tables.require_name(log, root, workspace, name, steps)
    except DataError as error:
        raise readers.NotHeld(error.failure.code, asked=name) from error
    card = [
        {
            "name": one,
            "known": of.known,
            "spans": of.spans,
            "hides": list(of.hides),
            "in_shares": of.in_shares,
            **({"made_by": of.made_by.wire()} if of.made_by is not None else {}),
        }
        for one, of in columns.items()
    ]
    held = pa.table(
        {
            one: pa.array(
                of.values,
                type=None if of.whole_precision is None else pa.decimal128(of.whole_precision, 0),
                from_pandas=True,
            )
            for one, of in columns.items()
        }
    )
    content = arrow_table_content_hash(held)
    right(content)
    moved = _moved(tables.held(log, root, workspace, name), content)
    if free_floor_shortfall(root):
        return readers.TableKept("NOT_KEPT", moved)
    batches = iter(held.to_batches(max_chunksize=table_rows.AT_ONCE))
    with _staged(root) as source:
        try:
            table_rows.write(lambda: next(batches, None), held.schema, source, AT_MOST)
        except DataError as error:
            raise readers.NotHeld(error.failure.code, asked=name) from error
        made = tables.keep(
            log,
            root,
            workspace,
            name,
            source=source,
            steps=json.loads(json.dumps(steps)),
            card=card,
            content=content,
            rows=held.num_rows,
            through=through,
            market_from_seq=market_from_seq,
            blocks=blocks,
            sealed=sealed,
        )
    if always:
        tables.pin(log, workspace, made.artifact)
    return readers.TableKept(
        "ALWAYS" if tables.pinned(log.read, made.artifact) else "SEVEN_DAYS", moved
    )


def _moved(was: tables.Made | None, content: str) -> bool | None:
    """Whether a table's rows are others than those its name had; None where nothing says what
    those were: one kept without their hash, whose body is gone too."""
    if was is None:
        return False
    if was.content is not None:
        return was.content != content
    if was.body is None:
        return None
    return arrow_table_content_hash(table_rows.read(was.body)) != content
