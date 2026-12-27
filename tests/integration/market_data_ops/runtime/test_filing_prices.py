"""A named list's prices beside a workspace's own: what is asked, what is said, what stays."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from alphalattice.capabilities.data.calendar import load_calendar_schedule
from alphalattice.foundation.data_layer import history, history_runtime, log
from alphalattice.foundation.feature_engine.producers.factors.formula import FORMULA_HISTORY_FLOOR
from alphalattice.foundation.market_data_ops.publication.projection import (
    project_research_columns,
)
from alphalattice.foundation.market_data_ops.runtime.filing_prices import FilingPrices
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.sources.manifest import (
    ManifestListing,
    UniverseManifest,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    HydrationEvidence,
    ProviderFetchError,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import sanitize_payload
from alphalattice.foundation.market_data_ops.storage import market_snapshots, world, world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.filing_lists import FilingLists
from alphalattice.kernel.clock import utc_now
from alphalattice.kernel.execution import ExecutionStopped
from tests.workspace_maintenance.acquisition_manifest import NOW, acquisition_manifest

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/runtime/filing_prices.py"
MONDAY = date(2026, 7, 27)
SATURDAY = MONDAY - timedelta(days=2)  # a period may open on a day without a session
WEEK = tuple(MONDAY + timedelta(days=n) for n in range(5))
HELD_DAYS = WEEK[:4]
LIST = "S&P 100"
SPLIT = {"LATE"}  # two for one on the Friday
PAYS = set[str]()  # a dividend on the same Friday
FILED = {
    # ticker: the filing's value of ten shares, and the closes the provider serves for the ticker
    "AAPL": (1010, None),  # the workspace holds it
    "GONE": (500, dict.fromkeys(WEEK[:3], 50.0)),  # bought on the Thursday
    "LATE": (700, dict.fromkeys(WEEK, 35.0)),  # later split two for one
    "REUSED": (300, dict.fromkeys(WEEK, 9.0)),  # the ticker is another company's now
    "ABSENT": (400, None),  # the provider has no such ticker
}


def _rows(closes: dict[date, float]) -> list[dict[str, Any]]:
    return [
        {"session_date": day, "open": close, "high": close, "low": close, "close": close}
        | {"volume": 1_000_000}
        for day, close in sorted(closes.items())
    ]


class _Provider:
    """The offline market source, with every ticker it was asked for."""

    name = "fixture"

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.since: dict[str, date] = {}

    def fetch_hydration(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> HydrationEvidence:
        self.asked.append(provider_symbol)
        self.since[provider_symbol] = start
        closes = FILED[provider_symbol][1]
        if closes is None:
            raise ProviderFetchError("data.empty_payload", "No rows.", retryable=False)
        split = CorporateActionEvent(listing_id, self.name, WEEK[4], "SPLIT", 2.0)
        actions = (split,) if provider_symbol in SPLIT and end >= WEEK[4] else ()
        served = _rows({day: close for day, close in closes.items() if start <= day <= end})
        for row in served:
            row["split_ratio"] = 2.0 if actions and row["session_date"] == WEEK[4] else 0.0
        if actions and provider_symbol in PAYS:
            served[-1]["cash_dividend"] = 0.5
            paid = CorporateActionEvent(
                listing_id, self.name, WEEK[4], "CASH_DIVIDEND", cash_amount=0.5
            )
            actions = (split, paid)
        return HydrationEvidence(tuple(served), actions, ())


def _keep(
    store: MarketDataRepository,
    manifest: UniverseManifest,
    closes: dict[str, dict[date, float]],
    pays: date | None = None,
    at: datetime = NOW,
) -> None:
    """The workspace's own admission of these listings' bars, with a dividend on the day each
    `pays`."""
    payload = {
        symbol: tuple(
            row | ({"cash_dividend": 0.5} if row["session_date"] == pays else {})
            for row in _rows(days)
        )
        for symbol, days in closes.items()
    }
    store.apply_validated_batch(
        manifest,
        sanitize_payload(manifest, "fixture", payload, tuple(closes)),
        ingestion_id="-".join([*sorted(closes), at.isoformat()]),
        observed_at=at,
    )


@contextmanager
def _workspace(
    root: Path, later: dict[str, int] | None = None, since: date = MONDAY
) -> Iterator[tuple[MarketDataRepository, UniverseManifest]]:
    """A workspace that holds two securities through Thursday, open on a Host of its own, with a
    list of five filed `since`, and of `later`, by the value of ten shares, on the
    Wednesday."""
    manifest = acquisition_manifest()
    store = MarketDataRepository(root / "workspace")
    store.bootstrap(manifest)
    held = {symbol: dict.fromkeys(HELD_DAYS, 101.0) for symbol in ("AAPL", "MSFT")}
    _keep(store, manifest, held, pays=WEEK[2])
    export = root / "filings.csv"
    header = "list,accession,form,filing_url,observed_date,public_date,"
    filed = {"001": (since, {ticker: value for ticker, (value, _closes) in FILED.items()})}
    if later is not None:
        filed["002"] = WEEK[2], later
    lines = [
        f"{LIST},{accession},NPORT-P,https://example.invalid/{accession},{day},{day},"
        f"{ticker},ISIN-{ticker},{ticker} Inc,10,{value}"
        for accession, (day, values) in filed.items()
        for ticker, value in values.items()
    ]
    export.write_text(
        "\n".join((header + "ticker,isin,issuer,filed_shares,filed_value_usd", *lines)), "utf-8"
    )
    history.open_history("w1", "workspace", root / "workspace", root=root / "data")
    try:
        world.admit(store.path, "w1")
        with store.database.connect(read_only=False) as connection:
            market_snapshots.install(connection)
        world.publish_pending(store.path, "w1")
        FilingLists(store.path).import_csv(
            LIST, export, {accession: len(values) for accession, (_day, values) in filed.items()}
        )
        yield store, manifest
    finally:
        history.release_history()


def _sealed(store: MarketDataRepository, manifest: UniverseManifest) -> dict[str, list[float]]:
    """The closes a day sealed on the Thursday stood on, dividends and splits in them, read again
    at the moment that day was."""
    closes = {}
    for item in manifest.listings[:2]:
        then = FilingPrices(store.path, manifest, known_us=world_reads.cutoff(NOW))
        market = then.raw_market([item.listing_id], first=MONDAY, through=WEEK[3])
        read = project_research_columns(
            market.bars[item.listing_id],
            [one for one in market.actions[item.listing_id] if one.effective_date <= WEEK[3]],
            daily_price_basis=manifest.profile.daily_price_basis,
        )
        assert read is not None
        closes[item.symbol] = read.total_return.tolist()
    return closes


def _default(store: MarketDataRepository, manifest: UniverseManifest) -> dict[str, Any]:
    """Everything the workspace reads of its own members' market."""
    listings = [item.listing_id for item in manifest.listings]
    bars = store.raw_bar_tables(dict.fromkeys(listings))
    return {
        "bars": {listing: table.to_pylist() for listing, table in bars.items()},
        "actions": store.actions_by_listing(listings),
        "range": store.manifest_raw_range(manifest),
        "through": store.manifest_raw_through(manifest),
        "sealed": _sealed(store, manifest),
    }


def _acquired(
    store: MarketDataRepository, manifest: UniverseManifest, provider: _Provider
) -> dict[str, Any]:
    return FilingPrices(store.path, manifest, provider).acquire(
        LIST, SATURDAY, date(2026, 8, 5), provider_through=WEEK[4], observed_at=NOW
    )


@pytest.mark.proves("market_data_ops.a_named_list_says_which_days_have_a_price")
def test_a_list_asks_only_for_what_the_workspace_lacks_and_names_each_missing_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The list is priced from Tuesday to the workspace's own newest session; a stop resumes."""
    with _workspace(tmp_path) as (store, manifest):
        before, provider = _default(store, manifest), _Provider()
        stops = iter((None, None, None, "The Task was stopped."))
        with monkeypatch.context() as stopped:
            stopped.setattr(
                "alphalattice.foundation.market_data_ops.runtime.filing_prices.stop_reason",
                lambda: next(stops),
            )
            with pytest.raises(ExecutionStopped):
                _acquired(store, manifest, provider)
        assert provider.asked == ["AAPL", "GONE", "LATE"]  # the held one for its year before
        report = _acquired(store, manifest, provider)
        assert provider.asked == ["AAPL", "GONE", "LATE", "REUSED", "ABSENT"]
        assert _acquired(store, manifest, provider) == report
        assert len(provider.asked) == 5
        since = provider.since["LATE"]
        ranked = load_calendar_schedule(("XNYS",), start=since, end=MONDAY).closed(
            start=since, end=MONDAY, as_of_timestamp=NOW
        )
        assert ranked.num_rows == 277 > FORMULA_HISTORY_FLOOR  # what it ranks by on its Tuesday
        assert report["through"] == str(HELD_DAYS[-1])
        assert report["by_year"] == {"2026": {"covered": 8, "total": 15}}
        tuesday, thursday = str(WEEK[1]), str(WEEK[3])
        whole = [[tuesday, thursday, "no verified listing for this date"]]
        assert {row["isin"]: row["missing"] for row in report["missing"]} == {
            "ISIN-GONE": [[thursday, thursday, "not served"]],
            "ISIN-REUSED": whole,
            "ISIN-ABSENT": whole,
        }
        reused = next(row for row in report["missing"] if row["isin"] == "ISIN-REUSED")
        assert reused["check"]["status"] == "the served price differs from the filed one"
        assert report["listings"].keys() == {"ISIN-AAPL", "ISIN-GONE", "ISIN-LATE"}
        assert report["listings"]["ISIN-AAPL"]["listing_id"] == "listing-aapl"
        for unit, listing in report["listings"].items():  # read and downloaded alike
            proof = listing["proof"]
            assert (proof["status"], proof["session"]) == ("verified", str(MONDAY)), unit
            filed, served = (float(proof[f"{one}_close_usd"]) for one in ("filed", "served"))
            assert filed == pytest.approx(served, rel=0.001), unit
            opened = store.raw_market([listing["listing_id"]], first=MONDAY, through=WEEK[4])
            days = opened.bars[listing["listing_id"]].column("session_date").to_pylist()
            assert set(WEEK[1:3]) <= set(days) <= set(HELD_DAYS), unit
        assert _default(store, manifest) == before


@pytest.mark.proves("market_data_ops.a_named_list_says_which_days_have_a_price")
@pytest.mark.parametrize("reference", [False, True], ids=["company", "reference"])
def test_a_company_with_no_series_to_keep_is_told_apart_and_stops_no_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reference: bool
) -> None:
    """A split and a dividend on one day leave open which share was paid: that company has no
    price, by name. One the workspace holds since its first day on the market, and that came to
    the list later, has nothing older to keep and names no older listing."""
    if reference:
        _an_unserved_reference_is_asked_again(tmp_path, monkeypatch)
        return
    monkeypatch.setattr(f"{__name__}.PAYS", {"LATE"})
    with _workspace(tmp_path, later={"MSFT": 1010}) as (store, manifest):
        monkeypatch.setitem(FILED, "MSFT", (1010, dict.fromkeys(WEEK, 101.0)))
        report = _acquired(store, manifest, _Provider())
    missing = {row["isin"]: row["missing"] for row in report["missing"]}
    assert {why for _, _, why in missing["ISIN-LATE"]} == {"no action data"}
    assert report["listings"].keys() == {"ISIN-AAPL", "ISIN-GONE", "ISIN-MSFT"}
    held = report["listings"]["ISIN-MSFT"]
    assert (held["held_from"], held["older_listing_id"]) == (str(MONDAY), None)


def _an_unserved_reference_is_asked_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _workspace(tmp_path) as (store, manifest):
        provider = _Provider()
        prices = FilingPrices(store.path, manifest, provider)
        before = MONDAY - timedelta(days=3)
        monkeypatch.setitem(FILED, "SPY", (1000, None))

        assert (
            prices.acquire_reference(
                "SPY", LIST, SATURDAY - timedelta(days=7), MONDAY, observed_at=NOW
            )
            is None
        )
        assert prices.dated(LIST, SATURDAY, WEEK[2], reference="SPY").reference is None

        monkeypatch.setitem(FILED, "SPY", (1000, {before: 100.0}))
        reference = prices.acquire_reference("SPY", LIST, before, MONDAY, observed_at=NOW)
        assert reference is not None
        assert prices.dated(LIST, SATURDAY, WEEK[2], reference="SPY").reference == reference
        assert (
            prices.raw_market([reference], first=before, through=before).bars[reference].num_rows
            == 1
        )
        assert prices.acquire_reference("SPY", LIST, before, MONDAY, observed_at=NOW) == reference
        assert provider.asked == ["SPY", "SPY"]


@pytest.mark.proves("market_data_ops.a_named_lists_prices_leave_the_workspace_as_it_was")
def test_a_listed_security_that_enters_the_workspace_later_reads_as_it_would_alone(
    tmp_path: Path,
) -> None:
    """The workspace takes in a security the list had priced: every read of it, and of its other
    members, equals a workspace's that never had the list, and the list then reads that one."""
    read = {}
    for name in ("alone", "beside"):
        with _workspace(tmp_path / name) as (store, manifest):
            provider = _Provider()
            if name == "beside":
                _acquired(store, manifest, provider)
            late = ManifestListing("listing-late", "LATE", "XNAS", "LATE")
            wider = replace(
                manifest,
                manifest_id="us-current-index-research:acquisition:wider",
                listings=(*manifest.listings, late),
                revision_sha256="d" * 64,
                membership_fingerprint="e" * 64,
            )
            store.bootstrap(wider)
            _keep(store, wider, {"LATE": dict.fromkeys(WEEK, 70.0)})
            _keep(store, wider, {symbol: {WEEK[4]: 104.0} for symbol in ("AAPL", "MSFT")})
            read[name] = _default(store, wider)
            if name == "beside":
                asked = len(provider.asked)
                report = _acquired(store, wider, provider)
                assert report["listings"]["ISIN-LATE"]["listing_id"] == "listing-late"
                # A day further: only the bought one has a session not yet asked for.
                assert provider.asked[asked:] == ["GONE", "REUSED", "ABSENT"]
    assert read["beside"] == read["alone"]
    assert read["beside"]["range"] == (WEEK[0], WEEK[4])


@pytest.mark.proves("market_data_ops.a_named_list_says_which_days_have_a_price")
def test_a_proved_price_outlives_its_provider_whatever_days_are_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The provider drops a bought company, and a later filing contradicts another's price: the
    days already proved stay readable, and the later days say why they have none. A judge that
    began before all this, and before a held price was corrected, still reads what it began on."""
    days_on = [0]  # what the workspace learns is dated by the machine's clock
    behind = utc_now() - NOW + timedelta(hours=1)
    for part in (log, history_runtime):
        monkeypatch.setattr(
            part,
            "wall_time_ns",
            lambda: (
                int((utc_now() - behind + timedelta(days=days_on[-1])).timestamp() * 1e6) * 1000
            ),
        )
    with _workspace(tmp_path, later={"GONE": 500, "LATE": 900}) as (store, manifest):
        provider = _Provider()
        prices = FilingPrices(store.path, manifest, provider)
        first = prices.acquire(LIST, SATURDAY, WEEK[2], provider_through=WEEK[4], observed_at=NOW)
        assert first["listings"].keys() == {"ISIN-AAPL", "ISIN-GONE", "ISIN-LATE"}

        def judged_at(moment: datetime) -> tuple[Any, ...]:
            """The list, and both sides of its prices, as a judge that began then reads them."""
            then = FilingPrices(store.path, manifest, known_us=world_reads.cutoff(moment))
            listed = then.dated(LIST, SATURDAY, WEEK[3], reference="SPY")
            sides = [row["listing_id"] for row in first["listings"].values()]
            both = then.raw_market(sides, first=MONDAY, through=WEEK[4])
            bars = {name: table.to_pylist() for name, table in both.bars.items()}
            return listed, bars, both.revision

        judged = judged_at(NOW)
        days_on.append(1)
        later = NOW + timedelta(days=1)
        _keep(store, manifest, {"AAPL": {WEEK[1]: 102.0}}, at=later)
        world.publish_pending(store.path, "w1")
        monkeypatch.setitem(FILED, "GONE", (500, None))
        asked = len(provider.asked)
        last = prices.acquire(LIST, WEEK[3], WEEK[3], provider_through=WEEK[4], observed_at=later)
        assert provider.asked[asked:] == ["GONE", "LATE"]
        thursday = str(WEEK[3])
        assert not last["listings"]
        assert {row["isin"]: row["missing"] for row in last["missing"]} == {
            "ISIN-GONE": [[thursday, thursday, "no verified listing for this date"]],
            "ISIN-LATE": [[thursday, thursday, "the served price differs from the filed one"]],
        }
        again = prices.acquire(LIST, SATURDAY, WEEK[2], provider_through=WEEK[4], observed_at=NOW)
        assert provider.asked[asked:] == ["GONE", "LATE"]
        gone = again["listings"]["ISIN-GONE"]
        assert gone == first["listings"]["ISIN-GONE"]
        bars = store.raw_market([gone["listing_id"]], first=MONDAY, through=WEEK[4]).bars
        days = bars[gone["listing_id"]].column("session_date").to_pylist()
        assert days == list(WEEK[:3])  # and the day before it was on the list, to rank it by
        assert "ISIN-GONE" not in {row["isin"] for row in again["missing"]}
        listed, bars, revision = judged_at(NOW + timedelta(days=2))
        assert judged_at(NOW) == judged
        assert listed != judged[0] and revision != judged[2]  # which a judge that begins now reads
        assert bars["listing-aapl"][1]["close"] == 102.0 != judged[1]["listing-aapl"][1]["close"]


@pytest.mark.proves("market_data_ops.a_held_companys_older_prices_stand_beside_the_workspaces")
def test_a_held_companys_older_days_stand_beside_the_workspaces_and_are_read_again_after_a_split(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The list was filed a week before the workspace's first session: the days before it come
    under the list's own listing, and the workspace stays as it was. Once a split has moved the
    workspace's prices, those days have none until they are read again on its basis."""
    before = [MONDAY - timedelta(days=n) for n in range(7, 2, -1)]
    served = dict.fromkeys((*before, *WEEK), 101.0)
    monkeypatch.setitem(FILED, "AAPL", (1010, served))
    with _workspace(tmp_path, later={"AAPL": 1010}, since=before[0]) as (store, manifest):
        untouched, provider = _default(store, manifest), _Provider()
        assert untouched["sealed"]["AAPL"][0] < 101.0  # the dividend is in it
        prices = FilingPrices(store.path, manifest, provider)

        def read(end: date) -> dict[str, Any]:
            moment = NOW + timedelta(days=(end - WEEK[3]).days * 2)
            return prices.acquire(LIST, before[0], end, provider_through=end, observed_at=moment)

        def apple(report: dict[str, Any]) -> list[list[str]]:
            rows = (row["missing"] for row in report["missing"] if row["isin"] == "ISIN-AAPL")
            return next(rows, [])

        report = read(WEEK[3])
        one = report["listings"]["ISIN-AAPL"]
        assert (one["listing_id"], one["held_from"]) == ("listing-aapl", str(MONDAY))
        assert apple(report) == []
        bars = store.raw_market([one["older_listing_id"]], first=before[0], through=WEEK[4]).bars
        days = bars[one["older_listing_id"]].column("session_date").to_pylist()
        assert days == before  # none of the workspace's own
        assert _default(store, manifest) == untouched
        assert read(WEEK[3]) == report and provider.asked.count("AAPL") == 1
        assert report["owed"] == 0

        def waits() -> tuple[int, int]:
            listed = prices.dated(LIST, before[0], WEEK[3], reference="SPY")
            return listed.unasked, listed.owed

        assert waits() == (1, 1)  # the market reference alone, which is never read here

        # A split on the Friday halves the workspace's own prices of it.
        halved = _rows(dict.fromkeys(WEEK, 50.5))
        halved[-1]["split_ratio"] = 2.0
        store.apply_validated_batch(
            manifest,
            sanitize_payload(manifest, "fixture", {"AAPL": tuple(halved)}, ("AAPL",)),
            ingestion_id="split",
            observed_at=NOW + timedelta(days=1),
        )
        world.publish_pending(store.path, "w1")
        assert waits() == (1, 2)  # a judge is owed that company again, though it was asked for
        unsettled = [str(before[1]), str(before[-1]), "a split is not settled yet"]
        still = read(WEEK[3])
        assert apple(still)[0] == unsettled and still["owed"] == 1  # its source tells the old ones
        monkeypatch.setitem(FILED, "AAPL", (1010, dict.fromkeys(served, 50.5)))
        monkeypatch.setattr(
            "tests.integration.market_data_ops.runtime.test_filing_prices.SPLIT", {"AAPL"}
        )
        assert apple(read(WEEK[4])) == []
        bars = store.raw_market([one["older_listing_id"]], first=before[0], through=WEEK[4]).bars
        assert set(bars[one["older_listing_id"]].column("close").to_pylist()) == {50.5}
        assert _sealed(store, manifest) == untouched["sealed"]
