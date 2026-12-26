"""A named list's prices beside a workspace's own: what is asked, what is said, what stays."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from alphalattice.foundation.data_layer import history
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
from alphalattice.foundation.market_data_ops.storage import market_snapshots, world
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.filing_lists import FilingLists
from alphalattice.kernel.execution import ExecutionStopped
from tests.workspace_maintenance.acquisition_manifest import NOW, acquisition_manifest

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/runtime/filing_prices.py"
MONDAY = date(2026, 7, 27)
SATURDAY = MONDAY - timedelta(days=2)  # a period may open on a day without a session
WEEK = tuple(MONDAY + timedelta(days=n) for n in range(5))
HELD_DAYS = WEEK[:4]
LIST = "S&P 100"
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

    def fetch_hydration(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> HydrationEvidence:
        self.asked.append(provider_symbol)
        closes = FILED[provider_symbol][1]
        if closes is None:
            raise ProviderFetchError("data.empty_payload", "No rows.", retryable=False)
        split = CorporateActionEvent(listing_id, self.name, WEEK[4], "SPLIT", 2.0)
        actions = (split,) if provider_symbol == "LATE" else ()
        served = _rows({day: close for day, close in closes.items() if start <= day <= end})
        for row in served:
            row["split_ratio"] = 2.0 if actions and row["session_date"] == WEEK[4] else 0.0
        return HydrationEvidence(tuple(served), actions, ())


def _keep(
    store: MarketDataRepository, manifest: UniverseManifest, closes: dict[str, dict[date, float]]
) -> None:
    """The workspace's own admission of these listings' bars."""
    payload = {symbol: tuple(_rows(days)) for symbol, days in closes.items()}
    store.apply_validated_batch(
        manifest,
        sanitize_payload(manifest, "fixture", payload, tuple(closes)),
        ingestion_id="-".join(sorted(closes)),
        observed_at=NOW,
    )


@contextmanager
def _workspace(
    root: Path, later: dict[str, int] | None = None
) -> Iterator[tuple[MarketDataRepository, UniverseManifest]]:
    """A workspace that holds two securities through Thursday, open on a Host of its own, with a
    list of five filed on the Monday, and of `later`, by the value of ten shares, on the
    Wednesday."""
    manifest = acquisition_manifest()
    store = MarketDataRepository(root / "workspace")
    store.bootstrap(manifest)
    held = {symbol: dict.fromkeys(HELD_DAYS, 101.0) for symbol in ("AAPL", "MSFT")}
    _keep(store, manifest, held)
    export = root / "filings.csv"
    header = "list,accession,form,filing_url,observed_date,public_date,"
    filed = {"001": (MONDAY, {ticker: value for ticker, (value, _closes) in FILED.items()})}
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


def _default(store: MarketDataRepository, manifest: UniverseManifest) -> dict[str, Any]:
    """Everything the workspace reads of its own members' market."""
    listings = [item.listing_id for item in manifest.listings]
    bars = store.raw_bar_tables(dict.fromkeys(listings))
    return {
        "bars": {listing: table.to_pylist() for listing, table in bars.items()},
        "actions": store.actions_by_listing(listings),
        "range": store.manifest_raw_range(manifest),
        "through": store.manifest_raw_through(manifest),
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
        assert provider.asked == ["GONE", "LATE", "REUSED"]
        report = _acquired(store, manifest, provider)
        assert provider.asked == ["GONE", "LATE", "REUSED", "ABSENT"]
        assert _acquired(store, manifest, provider) == report
        assert len(provider.asked) == 4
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
    days already proved stay readable, and the later days say why they have none."""
    with _workspace(tmp_path, later={"GONE": 500, "LATE": 900}) as (store, manifest):
        provider = _Provider()
        prices = FilingPrices(store.path, manifest, provider)
        first = prices.acquire(LIST, SATURDAY, WEEK[2], provider_through=WEEK[4], observed_at=NOW)
        assert first["listings"].keys() == {"ISIN-AAPL", "ISIN-GONE", "ISIN-LATE"}
        monkeypatch.setitem(FILED, "GONE", (500, None))
        asked = len(provider.asked)
        last = prices.acquire(LIST, WEEK[3], WEEK[3], provider_through=WEEK[4], observed_at=NOW)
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
        assert days == list(WEEK[1:3])
        assert "ISIN-GONE" not in {row["isin"] for row in again["missing"]}
