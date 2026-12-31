"""Companies no list holds: fetched when one is asked about, kept apart, and served beside them."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from threading import Event, Lock

import pytest

from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.runtime import asked_names
from alphalattice.foundation.market_data_ops.runtime.asked_names import AskedNames
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    ProviderAdjustedClosePoint,
)
from alphalattice.foundation.market_data_ops.sources.manifest import (
    UniverseManifest,
    asked_name_manifest,
)
from alphalattice.foundation.market_data_ops.sources.membership import UniverseBootstrapRecord
from alphalattice.foundation.market_data_ops.sources.providers import (
    HydrationEvidence,
    ProviderFetchError,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import sanitize_payload
from alphalattice.foundation.market_data_ops.storage import world, world_reads
from alphalattice.foundation.market_data_ops.storage.action_audit import ActionAuditObservation
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/runtime/asked_names.py"
PROFILE = Path("config/market-profiles/us-current-index-research.yaml")
NOW = datetime(2026, 8, 3, 23, 0, tzinfo=UTC)
FRIDAY, MONDAY = date(2026, 7, 31), date(2026, 8, 3)
FIRST = date(2026, 5, 1)


class Source:
    """A price source that keeps what it was asked, and waits where a case makes it."""

    name = "yfinance"
    fetches_locally = True
    """It answers here, so it needs no yes to the network."""

    moves = False
    """Whether its prices move, each company's its own way, or all stand at 100."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, date]] = []
        self.dividends: dict[str, date] = {}
        self.busy: set[str] = set()
        self.halted: set[str] = set()
        self.recent: set[str] = set()
        """Whose last days alone it gives: the whole history comes back empty."""
        self.down = False
        self.hold: Event | None = None
        self.reached = Event()

    def fetch_hydration(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> HydrationEvidence:
        self.asked.append((provider_symbol, start))
        self.reached.set()
        if self.hold is not None:
            assert self.hold.wait(60)
        cut = provider_symbol in self.recent and start == FIRST
        if provider_symbol == "NOPE" or provider_symbol in self.halted or cut:
            raise ProviderFetchError("data.empty_payload", "nothing", retryable=False)
        if provider_symbol in self.busy:
            raise ProviderFetchError("data.rate_limited", "busy", retryable=True)
        if self.down:
            raise ProviderFetchError("data.provider_fetch_failed", "no host", retryable=False)
        paid = self.dividends.get(provider_symbol)

        def close(day: date) -> float:
            turn = day.toordinal() * (1 + sum(map(ord, provider_symbol)) % 10)
            return 100.0 + (turn % 11 / 10 if self.moves else 0.0)

        days = [day for day in _sessions(max(start, FIRST), end)]
        return HydrationEvidence(
            daily_rows=tuple(
                {"session_date": day.isoformat(), "open": 100.0, "high": 102.0, "low": 98.0}
                | {"close": close(day), "volume": 1_000, "split_ratio": 0.0, "capital_gain": 0.0}
                | {"cash_dividend": 1.0 if day == paid else 0.0}
                for day in days
            ),
            actions=tuple(
                CorporateActionEvent(listing_id, self.name, day, "CASH_DIVIDEND", None, 1.0)
                for day in days
                if day == paid
            ),
            adjusted_closes=tuple(
                ProviderAdjustedClosePoint(
                    listing_id,
                    self.name,
                    day,
                    99.0 if paid is not None and day < paid else close(day),
                )
                for day in days
            ),
        )


def _sessions(first: date, last: date) -> list[date]:
    held = materialize_calendar_schedule(("XNYS",), start=first, end=last, as_of_timestamp=NOW)
    return held.column("session_date").to_pylist()


@contextmanager
def _opened(folder: Path) -> Iterator[AskedNames]:
    history.open_history("w1", "workspace", folder / "workspace", root=folder / "data")
    try:
        yield AskedNames(folder / "workspace", PROFILE)
    finally:
        history.release_history()


def _list_of(symbols: Sequence[str]) -> UniverseManifest:
    one = [asked_name_manifest(PROFILE, symbol) for symbol in symbols]
    return UniverseManifest(
        "list",
        replace(one[0].profile, manifest_as_of=date(2026, 7, 1)),
        tuple(each.listings[0] for each in one),
        "sha256:" + "1" * 64,
    )


def _hydrated(
    store: MarketDataRepository, manifest: UniverseManifest, through: date = MONDAY
) -> None:
    """The list's own fetch of its names, as its first use or its update writes them."""
    source = Source()
    with store.writing():
        store.bootstrap(manifest)
        for item in manifest.listings:
            found = source.fetch_hydration(
                listing_id=item.listing_id,
                provider_symbol=item.provider_symbol,
                start=FIRST,
                end=through,
            )
            store.apply_validated_batch(
                manifest,
                sanitize_payload(
                    manifest, source.name, {item.symbol: found.daily_rows}, (item.symbol,)
                ),
                ingestion_id="list",
                observed_at=NOW,
            )
            store.complete_action_audit(
                manifest,
                ActionAuditObservation(
                    item.listing_id, source.name, (), found.adjusted_closes, FIRST, through, NOW
                ),
            )


def _member(store: MarketDataRepository, manifest: UniverseManifest) -> None:
    """The list holds its companies from its first day on, as a first use ends by recording it."""
    with store.writing():
        store.record_universe_bootstrap(
            UniverseBootstrapRecord(
                market_profile_id=manifest.profile.market_profile_id,
                t0_session=FRIDAY,
                history_start=FIRST,
                cohort_listing_ids=tuple(item.listing_id for item in manifest.listings),
                cohort_hash="",
                manifest_revision=manifest.revision_sha256,
                candidate_manifest_hash="2" * 64,
                qualification_policy_hash="3" * 64,
                feature_input_policy_hash="4" * 64,
                source_observed_at=NOW,
                admitted_at=NOW,
                panel_snapshot_hash="5" * 64,
                derivation="FIRST_QUALIFIED_PUBLICATION",
            )
        )


class _Turn:
    """The turn of a store's fetches, which says when a second ask has come to wait for it."""

    def __init__(self) -> None:
        self.lock, self.second, self.came = Lock(), Event(), 0

    def __enter__(self) -> None:
        self.came += 1
        if self.came == 2:
            self.second.set()
        self.lock.acquire()

    def __exit__(self, *_error: object) -> None:
        self.lock.release()


def _served(symbol: str) -> int:
    """How many days of a company a statement finds."""
    found = history.read_sql(statement=f"SELECT count(*) FROM price WHERE symbol = '{symbol}'")
    assert found is not None
    return int(found["rows"][0][0])


@pytest.mark.proves("market_data_ops.an_asked_name_is_sent_for_once")
def test_an_asked_name_is_fetched_once_and_served_beside_the_lists(tmp_path: Path) -> None:
    """Four names, one of none: the second ask sends nothing, a new session the missing days alone,
    a payment since the whole history again, at the next ask too while it does not come, unless the
    source may no longer be asked; and a share that did not trade since stands as it is."""
    names, source = ("RKLB", "BRK.B", "VTI", "NOPE"), Source()
    with _opened(tmp_path) as asked:
        told = asked.fetch(
            names, source, through=FRIDAY, observed_at=NOW, names={"RKLB": "Rocket Lab Corp"}
        )
        assert [each.fetched for each in told.values()] == [True, True, True, False]
        assert told["NOPE"].failure_code == asked_names.NO_PRICES
        assert (told["RKLB"].first, told["RKLB"].last) == (FIRST, FRIDAY)
        assert (told["RKLB"].sessions, told["RKLB"].missing) == (len(_sessions(FIRST, FRIDAY)), 0)
        assert sorted(symbol for symbol, _ in source.asked) == ["BRK-B", "NOPE", "RKLB", "VTI"]
        assert _served("RKLB") == _served("BRK.B") == told["RKLB"].sessions
        company = history.read_sql(statement="SELECT name FROM company WHERE symbol = 'RKLB'")
        assert company is not None and company["rows"] == [["Rocket Lab Corp"]]

        again = asked.fetch(names, source, through=FRIDAY, observed_at=NOW)
        assert len(source.asked) == 4 and not any(each.fetched for each in again.values())
        assert again["NOPE"].failure_code == asked_names.NO_PRICES

        source.asked.clear()
        source.dividends["VTI"] = MONDAY
        may = iter((True, False))  # turned off between the new day's request and the history's
        stopped = asked.fetch(
            ("VTI",), source, through=MONDAY, observed_at=NOW, permitted=lambda: next(may)
        )["VTI"]
        assert (stopped.last, stopped.failure_code) == (FRIDAY, asked_names.NOT_ALLOWED)
        assert [symbol for symbol, _ in source.asked] == ["VTI"]
        source.asked.clear()
        source.halted.add("BRK-B")
        source.recent.add("VTI")  # what it paid moves every price, and they do not come
        waits = asked.fetch(("VTI",), source, through=MONDAY, observed_at=NOW)["VTI"]
        assert (waits.last, waits.again) == (FRIDAY, True)
        assert waits.failure_code == "data.provider_fetch_failed"
        source.recent.clear()
        source.asked.clear()
        later = asked.fetch(("RKLB", "VTI", "BRK.B"), source, through=MONDAY, observed_at=NOW)
        assert [each.last for each in later.values()] == [MONDAY, MONDAY, FRIDAY]
        assert [each.fetched for each in later.values()] == [True, True, False]
        assert later["BRK.B"].failure_code is None
        sent = {symbol: [at for name, at in source.asked if name == symbol] for symbol in later}
        assert sent["RKLB"] == [date(2026, 8, 1)], "the day after the last one held"
        assert len(sent["VTI"]) == 2 and sent["VTI"][1] == FIRST
        assert not (tmp_path / "workspace" / "market-data.duckdb").exists()


@pytest.mark.proves("market_data_ops.an_asked_name_is_sent_for_once")
@pytest.mark.parametrize("busy", [(), ("RKLB",)], ids=["prices", "a-busy-source"])
def test_a_second_ask_for_a_name_waits_for_the_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, busy: tuple[str, ...]
) -> None:
    """Two asks at one moment send one request, and both are told what came of it."""
    source = Source()
    source.hold = Event()
    source.busy.update(busy)
    # What was asked is remembered by the folder, and both cases may be given one of one name.
    folder = tmp_path / f"busy-{len(busy)}"
    with _opened(folder) as asked, ThreadPoolExecutor(2) as people:
        turn = _Turn()
        monkeypatch.setitem(asked_names._turns, asked.path, turn)
        first = people.submit(asked.fetch, ("RKLB",), source, through=FRIDAY, observed_at=NOW)
        assert source.reached.wait(60)
        second = people.submit(asked.fetch, ("RKLB",), source, through=FRIDAY, observed_at=NOW)
        assert turn.second.wait(60)
        source.hold.set()
        told = first.result()["RKLB"]
        assert told == replace(second.result()["RKLB"], fetched=not busy)
        assert (told.again, len(source.asked)) == (bool(busy), 1)


@pytest.mark.proves("market_data_ops.an_asked_name_is_sent_for_once")
def test_a_stopped_fetch_keeps_what_it_finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The name whose audit is cut off leaves nothing; the one before it stands, and the next ask
    sends for the other alone. A source that turns one away is not asked for the rest."""
    monkeypatch.setattr(asked_names, "AT_ONCE", 1)
    source = Source()
    with _opened(tmp_path) as asked:
        audit = MarketDataRepository.complete_action_audit

        def cut(store: MarketDataRepository, manifest: UniverseManifest, *seen, **how):
            if manifest.listings[0].symbol == "VTI":
                raise KeyboardInterrupt
            return audit(store, manifest, *seen, **how)

        with monkeypatch.context() as stopped:
            stopped.setattr(MarketDataRepository, "complete_action_audit", cut)
            with pytest.raises(KeyboardInterrupt):
                asked.fetch(("RKLB", "VTI"), source, through=FRIDAY, observed_at=NOW)
        assert [*asked.held(("RKLB", "VTI"))] == ["RKLB"]
        assert (_served("RKLB") > 0, _served("VTI")) == (True, 0)

        source.asked.clear()
        source.busy.add("VTI")
        told = asked.fetch(("RKLB", "VTI", "QQQ"), source, through=FRIDAY, observed_at=NOW)
        assert [symbol for symbol, _ in source.asked] == ["VTI"]
        assert told["QQQ"].failure_code == "data.rate_limited" and told["QQQ"].again
        source.busy.clear()
        source.down = True  # a source that is not reached says nothing of the symbol
        assert asked.fetch(("VTI",), source, through=FRIDAY, observed_at=NOW)["VTI"].again
        source.down = False
        told = asked.fetch(("VTI", "QQQ"), source, through=FRIDAY, observed_at=NOW)
        assert all(each.fetched for each in told.values())


@pytest.mark.proves("market_data_ops.an_asked_name_moves_no_list")
def test_a_fetch_beside_a_daily_update_publishes_nothing_of_it(tmp_path: Path) -> None:
    """While the update has written and not yet ended, and holds its store, a fetch ends: world has
    the asked names, one the update fetches among them, and none of the update's rows, which come
    whole when it ends."""
    with _opened(tmp_path) as asked, ThreadPoolExecutor(1) as person:
        store, manifest = MarketDataRepository(tmp_path / "workspace"), _list_of(("KO", "PEP"))
        with store.database.retain(read_only=False), store.writing():
            _hydrated(store, manifest)
            names = ("RKLB", "PEP")
            fetch = person.submit(asked.fetch, names, Source(), through=MONDAY, observed_at=NOW)
            assert all(fetch.result(60)[name].fetched for name in names)
            assert (_served("RKLB") > 0, _served("KO")) == (True, 0)
        assert _served("KO") == _served("RKLB")


@pytest.mark.proves("market_data_ops.an_asked_name_moves_no_list")
def test_a_list_that_takes_an_asked_name_in_is_the_list_that_never_asked(tmp_path: Path) -> None:
    """A list that asked about its names, before it held them or after, reads as one that never did:
    every digest and price is the same, and a statement serves the list's own from then on."""
    told = []
    for asks in (True, False):
        folder = tmp_path / str(asks)
        with _opened(folder) as asked:
            if asks:
                asked.fetch(("KO",), Source(), through=MONDAY, observed_at=NOW)
                assert not world_reads._log_rows(
                    "SELECT 1 FROM definition_lineage WHERE family = 'universe'", ()
                )
            store, manifest = MarketDataRepository(folder / "workspace"), _list_of(("KO", "PEP"))
            _hydrated(store, manifest, FRIDAY)
            if asks:  # the other order: a company the list has already
                assert _served("KO") == _served("PEP") + 1
                asked.fetch(("PEP",), Source(), through=MONDAY, observed_at=NOW)
            _member(store, manifest)
            if asks:
                assert _served("KO") == _served("PEP") == len(_sessions(FIRST, FRIDAY))
            ids = [item.listing_id for item in manifest.listings]
            receipt = store.reusable_action_audit_receipt(
                manifest,
                listing_id=ids[0],
                provider="yfinance",
                requested_as_of=FRIDAY,
                now=NOW,
            )
            assert receipt is not None
            with store.market_reads(listings=ids) as (connection, tables):
                rows = {
                    name: connection.execute(
                        f"SELECT * FROM {tables[name]} ORDER BY ALL"
                    ).fetchall()
                    for name in ("bars", "adjusted", "actions", "mappings")
                }
            told.append(
                (
                    store.maintenance_revision_fingerprint(manifest),
                    receipt.receipt_hash,
                    rows,
                    store.raw_market(ids, first=FIRST, through=MONDAY).revision,
                )
            )
            if asks:
                assert world.published("w1", world.ASKED_NAMES)
    assert told[0] == told[1]


@pytest.mark.proves("market_data_ops.an_asked_name_moves_no_list")
def test_an_asked_names_prices_stand_until_the_list_has_its_own(tmp_path: Path) -> None:
    """An index that takes a company in loses nobody the prices they asked for: they are served and
    brought up to date until the list's first price of it."""
    with _opened(tmp_path) as asked:
        store, manifest = MarketDataRepository(tmp_path / "workspace"), _list_of(("KO",))
        asked.fetch(("KO",), Source(), through=FRIDAY, observed_at=NOW)
        with store.writing():
            store.bootstrap(manifest)
        _member(store, manifest)
        assert _served("KO") == len(_sessions(FIRST, FRIDAY))
        asked.fetch(("KO",), Source(), through=MONDAY, observed_at=NOW)
        assert _served("KO") == len(_sessions(FIRST, MONDAY))
        _hydrated(store, manifest, FRIDAY)
        assert _served("KO") == len(_sessions(FIRST, FRIDAY)), "the list's own, from its first"
