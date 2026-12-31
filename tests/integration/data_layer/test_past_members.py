"""The companies that have left a list, and the days before the first use, in the market's views
(data_layer.past_members, schema/market_past.sql)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any, NamedTuple

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from alphalattice.foundation.data_layer import asking, create_data_root
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.reading import LogReader
from alphalattice.foundation.data_layer.sql_read import ONE_DAYS
from alphalattice.foundation.data_layer.store import as_columns, stage
from tests._support.history_fixtures import open_store_fixture

pytestmark = pytest.mark.proves("data_layer.prices_hold_the_companies_that_left_a_list")
TEST_SOURCE = "src/alphalattice/foundation/data_layer/past_members.py"
DAYS = [date(2026, 11, day) for day in (16, 17, 18, 19, 20, 23, 24, 25, 27, 30)]
"""Ten sessions; the workspace's own prices begin on the sixth."""
NUMBER: Mapping[str, str] = {
    name: f"US{at:09d}{at}"
    for at, name in enumerate(
        ("STAY", "LEFT", "GONE", "HAND", "BACK", "TWIN", "HEIR", "SOON", "NEXT", "LONG"), 1
    )
} | {"SPY": "reference/SPY"}
"""Each security's number. GONE bore HAND's symbol before it, and TWIN is HEIR's older number.
SPY is the market's reference, which no fund's filing names."""
OLDER: Mapping[str, tuple[int, list[float]]] = {
    "STAY": (0, [10, 11, 12, 13, 14]),
    "LEFT": (0, [20, 21, 22, 23]),
    "GONE": (0, [50, 51, 52, 53]),
    "BACK": (0, [30, 31, 32]),
    "TWIN": (0, [40, 41, 42, 43, 44]),
    "HEIR": (3, [43, 44, 45, 46, 47, 48, 49]),
    "SOON": (0, [60, 61, 62, 63, 64]),
    "NEXT": (0, [70, 71, 72, 73, 74]),
    "LONG": (0, [80, 81, 82, 83, 84, 85, 86, 87, 88, 89]),
    "SPY": (0, [90, 91, 92, 93, 94]),
}
"""The older prices of each, from which session on."""
HELD: Mapping[str, list[float]] = {
    "STAY": [15, 16, 17, 18, 19],
    "HAND": [5, 6, 7, 8, 9],
    "BACK": [33, 34, 35, 36, 37],
    "SOON": [32.5, 33, 33.5, 34, 34.5],
    "NEXT": [],
    "LONG": [85, 86.5, 87.5],
    "SPY": [95, 96, 97, 98, 99],
}
"""The workspace's own, from its first session on. SOON has split since its older ones
were read, NEXT has just come in,
and the older ones of LONG reach past its own."""
FILINGS: tuple[tuple[int, Mapping[str, tuple[str, float]]], ...] = (
    (
        2,
        {
            "STAY": ("STAY", 12),
            "LEFT": ("LEFT", 44),
            "GONE": ("HAND", 52),
            "BACK": ("BACK", 32),
            "TWIN": ("TWIN", 42),
            "SOON": ("SOON", 62),
            "NEXT": ("NEXT", 72),
            "LONG": ("LONG", 82),
        },
    ),
    (
        7,
        {
            "STAY": ("STAY", 17),
            "HAND": ("HAND", 7),
            "BACK": ("BACK", 35),
            "HEIR": ("TWIN", 47),
            "SOON": ("SOON", 67),
            "NEXT": ("NEXT", 77),
        },
    ),
)
"""What the list's fund filed: of the session reported, each security's ticker and its close."""


FIRST_SAID = 18.5
"""What STAY's last close was before its provider corrected it."""
SEEN: Mapping[str, str] = {"source_observed_at": "2026-12-01"}


def bar(listing: str, day: date, close: float) -> dict[str, Any]:
    prices = dict.fromkeys(("open", "high", "low", "close"), float(close))
    return {"listing_id": listing, "session_date": day, "volume": 100.0, **prices, **SEEN}


def define(log: HostLog, family: str, name: str, spec: Mapping[str, Any], version: int = 1) -> None:
    key = {"family": family, "name": name, "version": version, "spec": spec}
    key |= {} if version == 1 else {"relation": "not_comparable"}
    text = canonical(key | {"text": f"The {name} {family}."}).decode()
    log.record("definition.registered", ("definition", f"{family}/{name}"), key, text=text)


def priced(root: Path) -> None:
    """A data root with one workspace's own prices, and a named list's older ones not settled. The
    prices of STAY have come from another provider before."""
    create_data_root(root)
    own = {name: str(uuid.UUID(int=at)) for at, name in enumerate(HELD, 1)}
    past = {name: str(uuid.UUID(int=at)) for at, name in enumerate(OLDER, 50)}
    exchange = str(uuid.UUID(int=99))

    with HostLog.open(root) as log:
        define(log, "provider", "raw", {"daily_price_basis": "split_adjusted"})
        define(log, "provider", "display", {})
        define(log, "universe", "w1/filings/FUND", {})
        listed = log.require_lineage("universe", "w1/filings/FUND")
        raw, display = (log.require_lineage("provider", name) for name in ("raw", "display"))

        def split(listing: str, day: date) -> dict[str, Any]:
            named = {"listing_id": listing, "effective_date": day, "kind": "split", "ratio": 2.0}
            named |= {"action_id": f"split-{day}", "amount": None, "provisional": False}
            return named | {"provenance": "fixture"} | SEEN

        def alias(listing: str, symbol: str) -> dict[str, Any]:
            return {"listing_id": listing, "symbol": symbol, "valid_from": DAYS[0]}

        define(log, "provider", "earlier", {"daily_price_basis": "split_adjusted"})
        earlier = log.require_lineage("provider", "earlier")
        bars = [
            bar(own[name], day, close)
            for name, at in HELD.items()
            for day, close in zip(DAYS[5:], at, strict=False)
            if (name, day) != ("STAY", DAYS[9])
        ]
        bars.append(bar(own["STAY"], DAYS[9], FIRST_SAID))
        for name, (since, closes) in OLDER.items():
            bars += [bar(past[name], DAYS[since + at], close) for at, close in enumerate(closes)]
        written = [
            ("raw_bar", raw, bars),
            ("raw_bar", earlier, [bar(own["STAY"], day, 1.0) for day in DAYS[4:8]]),
            ("corporate_action", earlier, [split(own["STAY"], DAYS[8])]),
            (
                "provider_symbol",
                earlier,
                [alias(own["STAY"], "STAY") | {"valid_from": DAYS[0] - timedelta(days=9)}],
            ),
            ("corporate_action", raw, [split(past["LEFT"], DAYS[3]), split(own["SOON"], DAYS[8])]),
            ("provider_symbol", display, [alias(listing, name) for name, listing in own.items()]),
            (
                "provider_symbol",
                raw,
                [alias(listing, name) for name, listing in own.items()]
                + [alias(one, f"filing/w1/{listed}/{NUMBER[name]}") for name, one in past.items()],
            ),
            ("market", raw, [{"market_id": exchange, "mic": "XNYS", "valid_from": DAYS[0]}]),
            (
                "listing",
                raw,
                [
                    {"listing_id": listing, "market_id": exchange, "issuer_name": f"{name} Inc."}
                    for held in (own, past)
                    for name, listing in held.items()
                ],
            ),
        ]
        with closing(open_store_fixture(root, log)) as port:
            for table, provider, rows in written:
                with stage(root, table, provider, pa.table(as_columns(rows))) as staged:
                    port.commit(staged)


def settled(root: Path) -> int:
    """The list's fund files, its older prices are settled and a close is corrected; the moment
    before."""
    with HostLog.open(root) as log:
        listed = log.require_lineage("universe", "w1/filings/FUND")
        before = log.clock()
        for version, (reported, held) in enumerate(FILINGS, 2):
            positions = [
                {
                    "source_key": str(at),
                    "source": {"isin": NUMBER[name], "ticker": ticker, "as_filed_ticker": ""}
                    | {"issuer": f"{name} Inc.", "filed_shares": "100.0"}
                    | {"filed_value_usd": f"{close * 100:.2f}"},
                }
                for at, (name, (ticker, close)) in enumerate(held.items())
            ]
            spec = {"report_day": str(DAYS[reported]), "accession": f"a-{version}"}
            define(log, "universe", "w1/filings/FUND", spec | {"positions": positions}, version)
        for name in OLDER:
            read = {"read_through": str(DAYS[7]), "unit": NUMBER[name]}
            define(log, "filing_price_receipt", f"w1/{listed}/{NUMBER[name]}", read)
        corrected = bar(str(uuid.UUID(int=1)), DAYS[9], HELD["STAY"][-1])
        corrected |= {"source_observed_at": "2026-12-02"}
        raw = log.require_lineage("provider", "raw")
        with (
            closing(open_store_fixture(root, log)) as port,
            stage(root, "raw_bar", raw, pa.table(as_columns([corrected]))) as staged,
        ):
            port.commit(staged)
    return before


class Asked(NamedTuple):
    """A reader of the market that was open before the older prices were settled, which a list
    asked for while a Host runs brings."""

    reader: Any
    then: Mapping[str, Sequence[float]]
    """The closes a table made as of the moment before has of each symbol."""
    older: Mapping[str, Sequence[tuple[Sequence[str], date | None]]]
    """The older pieces of each symbol, the newest first: the listings a judge finds it under, and
    the day from which a newer piece stands in its place."""


@pytest.fixture(scope="module")
def asked(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Asked]:
    root = tmp_path_factory.mktemp("past-members")
    priced(root)
    with closing(asking.statement_reader(root)) as reader:
        many = "SELECT count(DISTINCT symbol) FROM price"
        assert reader.read("sql", statement=many)["rows"] == [[sum(map(bool, HELD.values()))]]
        moment = settled(root)
        with closing(LogReader(root)) as host:
            assert host.read("older_pieces", cutoff_us=moment) == {}
            older = host.read("older_pieces", cutoff_us=2**62)
        every, to = "SELECT symbol, close FROM price ORDER BY symbol, day", root / "staging" / "t"
        reader.read("table", statement=every, file=to, at_most=10**6, cutoff_us=moment)
        rows = pq.read_table(to).to_pylist()
        then: dict[str, list[float]] = {}
        for one in rows:
            then.setdefault(one["symbol"], []).append(one["close"])
        yield Asked(reader, then, older)


EARLIER = f"HAND.{NUMBER['GONE']}"
COMPANIES: Mapping[str, tuple[list[float | None], int | None, Sequence[str]]] = {
    "STAY": ([*range(10, 20)], None, ["STAY"]),
    "LEFT": ([20, 21, 22, 23], 3, ["LEFT"]),
    "HAND": ([None] * 5 + [5, 6, 7, 8, 9], None, []),
    EARLIER: ([50, 51, 52, 53], None, ["GONE"]),
    "BACK": ([30, 31, 32, None, None, *range(33, 38)], None, ["BACK"]),
    "TWIN": ([*range(40, 50)], None, ["TWIN", "HEIR"]),
    "NEXT": ([70, 71, 72, 73, 74], None, ["NEXT"]),
    "LONG": ([80, 81, 82, 83, 84, 85, 86.5, 87.5], None, ["LONG"]),
    "SPY": ([*range(90, 100)], None, ["SPY"]),
    "SOON": ([None] * 5 + [32.5, 33, 33.5, 34, 34.5], 8, []),
}
"""What is held of each company: its closes by session, the session it split two for one on, and
the securities its older prices are of. The older ones of SOON wait to be read again since it
split."""


@pytest.mark.parametrize("symbol", COMPANIES, ids=str)
def test_a_company_has_every_day_held_here_once_under_one_symbol(asked: Asked, symbol: str) -> None:
    """Its older prices and its own are one series, now and as it was known, by the one symbol."""
    closes, split, older = COMPANIES[symbol]
    priced_on = zip(DAYS, closes, strict=False)
    held = [(str(day), close) for day, close in priced_on if close is not None]
    days = [day for day, _ in held]
    returns = [None, *(now / was - 1 for (_, was), (_, now) in pairwise(held))]
    cost = [close * (2 if split and day < str(DAYS[split]) else 1) for day, close in held]
    of_it = f"FROM price WHERE symbol = '{symbol}'"
    own = [*HELD.get(symbol, ())]
    if symbol == "STAY":
        own[-1] = FIRST_SAID

    said = asked.reader.read(
        "sql",
        statement=f"SELECT day, close, since, close_as_traded, total_return {of_it} ORDER BY day",
    )
    company = asked.reader.read(
        "sql",
        statement="SELECT first_day, last_day, former_symbols FROM company"
        f" WHERE symbol = '{symbol}'",
    )
    *told, spans = zip(*said["rows"], strict=True)
    assert told == [*zip(*held, strict=True), (None, *days[:-1]), tuple(cost)]
    assert [*spans] == pytest.approx(returns)  # each from the day priced before it
    assert company["rows"] == [[days[0], days[-1], "HAND" if symbol == EARLIER else None]]
    assert asked.then.get(symbol, []) == own  # before the older were settled and one corrected
    bore = (
        f"HAND was another company's symbol from {DAYS[0]} to {DAYS[3]}: its rows are {EARLIER}'s."
    )
    assert said["notes"] == [ONE_DAYS, *([bore] if symbol == "HAND" else [])]
    pieces = asked.older.get(symbol, ())
    numbers = sorted(one.split("/", 3)[3] for held, _ in pieces for one in held)
    assert numbers == [NUMBER[name] for name in older]
    first = next((DAYS[5] for close in HELD.get(symbol, ()) if close), None)  # the own piece's
    assert [end for _, end in pieces] == [first, DAYS[3]][: len(older)]
