"""Companies no list holds: fetched when one is asked about, kept apart, and served beside them."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path
from threading import Event, Lock, local
from time import monotonic
from types import SimpleNamespace
from typing import Literal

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
    INCOMPLETE,
    NOT_REACHED,
    HydrationEvidence,
    ProviderFetchError,
    no_such_symbol,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import sanitize_payload
from alphalattice.foundation.market_data_ops.storage import duckdb, world, world_reads
from alphalattice.foundation.market_data_ops.storage.action_audit import ActionAuditObservation
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.kernel.egress import request_leaves
from alphalattice.tools.table.curve import CASH

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/runtime/asked_names.py"
PROFILE = Path("config/market-profiles/us-current-index-research.yaml")
NOW = datetime(2026, 8, 3, 23, 0, tzinfo=UTC)
FRIDAY, MONDAY = date(2026, 7, 31), date(2026, 8, 3)
FIRST = date(2026, 5, 1)


_BY_US = {"close", "volume"}
"""What of an answer a check of ours refuses."""


class Source:
    """A price source that keeps what it was asked, and waits where a case makes it."""

    name = "yfinance"
    fetches_locally = True
    """It answers here, so it needs no yes to the network."""

    moves = False
    """Whether its prices move, each company's its own way, or all stand at 100."""

    since = FIRST
    """The first day it has a price on."""
    scale = 1.0
    """What each of its prices is multiplied by, as another adjustment would."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, date]] = []
        self.dividends: dict[str, tuple[date, ...]] = {}
        self.busy: set[str] = set()
        self.refusals: dict[str, str] = {}
        self.invalid_prices: set[str] = set()
        self.halted: set[str] = set()
        self.recent: set[str] = set()
        """Whose last days alone it gives: the whole history comes back empty."""
        self.down = False
        self.cut: dict[str, list[str]] = {}
        """What is wrong with each next answer for a company, before a whole one."""
        self.hold: Event | None = None
        self.reached = Event()

    def fetch_hydration(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> HydrationEvidence:
        self.asked.append((provider_symbol, start))
        request_leaves()
        self.reached.set()
        if self.hold is not None:
            assert self.hold.wait(60)
        if provider_symbol == "NOPE" or provider_symbol in self.halted:
            raise no_such_symbol(provider_symbol)
        cut = self.cut.get(provider_symbol) or [""]
        wrong = cut.pop(0)
        if provider_symbol in self.recent and start == FIRST:
            wrong = "data.empty_payload"
        if wrong in {"slow", "lost"}:
            raise ProviderFetchError(
                "data.provider_timeout",
                wrong,
                retryable=True,
                answer=NOT_REACHED if wrong == "lost" else None,
            )
        if wrong and wrong not in _BY_US:
            raise ProviderFetchError(wrong, "cut", retryable=True, answer=INCOMPLETE)
        if code := self.refusals.get(provider_symbol):
            raise ProviderFetchError(
                code, "held refusal", retryable=code != "data.provider_fetch_failed"
            )
        if provider_symbol in self.busy:
            raise ProviderFetchError("data.rate_limited", "busy", retryable=True)
        if self.down:
            raise ProviderFetchError("data.provider_fetch_failed", "no host", retryable=False)
        paid = self.dividends.get(provider_symbol, ())

        def close(day: date) -> float:
            turn = day.toordinal() * (1 + sum(map(ord, provider_symbol)) % 10)
            return (
                -1.0
                if provider_symbol in self.invalid_prices or wrong == "close"
                else self.scale * (100.0 + (turn % 11 / 10 if self.moves else 0.0))
            )

        days = [day for day in _sessions(max(start, self.since), end)]
        flat = {
            name: value * self.scale
            for name, value in {"open": 100.0, "high": 102.0, "low": 98.0}.items()
        }
        return HydrationEvidence(
            daily_rows=tuple(
                {"session_date": day.isoformat()}
                | flat
                | {"close": close(day), "volume": -1 if wrong == "volume" else 1_000}
                | {"split_ratio": 0.0, "capital_gain": 0.0}
                | {"cash_dividend": 1.0 if day in paid else 0.0}
                for day in days
            ),
            actions=tuple(
                CorporateActionEvent(listing_id, self.name, day, "CASH_DIVIDEND", None, 1.0)
                for day in days
                if day in paid
            ),
            adjusted_closes=tuple(
                ProviderAdjustedClosePoint(
                    listing_id,
                    self.name,
                    day,
                    close(day) * 0.99 ** sum(day < each for each in paid),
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

    def acquire(self, timeout: float) -> bool:
        self.came += 1
        if self.came == 2:
            self.second.set()
        return self.lock.acquire(timeout=timeout)

    def release(self) -> None:
        self.lock.release()


class _Clock:
    """The clock a question's time is read on, which stands until a case moves it."""

    def __init__(self) -> None:
        self.now, self.of = 0.0, local()

    def __call__(self) -> float:
        now, read = self.now, getattr(self.of, "read", None)
        if read is not None:
            read.set()  # this thread's ask has ended, at `now`
        return now


CUT = asked_names.ANSWER_INCOMPLETE, "data.empty_payload"
_LOST = asked_names.SOURCE_UNREACHED, "data.provider_timeout"
_SLOW = asked_names.NOT_IN_TIME, "data.provider_timeout"


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """The second asking comes at once."""
    monkeypatch.setattr(asked_names, "ASK_AGAIN_AFTER", 0.001)


_UNADJUSTED = "data.adjusted_close_unavailable"
_CLOSE, _VOLUME = "data.sanitizer.invalid_ohlc", "data.sanitizer.invalid_volume"


@pytest.mark.proves("market_data_ops.one_bad_answer_says_nothing_of_a_company")
@pytest.mark.parametrize(
    ("answers", "pause", "why", "again", "asks"),
    [
        pytest.param([_UNADJUSTED], 0.001, None, False, 2, id="no-adjusted-closes-then-whole"),
        pytest.param(
            [_UNADJUSTED] * 2,
            0.001,
            (asked_names.ANSWER_INCOMPLETE, _UNADJUSTED),
            True,
            2,
            id="twice-without",
        ),
        pytest.param(["data.empty_payload"], 0.001, None, False, 2, id="empty-then-whole"),
        pytest.param(["data.empty_payload"] * 2, 0.001, CUT, True, 2, id="empty-twice"),
        pytest.param(["close"], 0.001, None, False, 2, id="refused-by-a-check-then-whole"),
        pytest.param(
            ["data.empty_payload", "close"],
            0.001,
            (asked_names.CHECK_REFUSED, _CLOSE),
            True,
            2,
            id="empty-then-refused",
        ),
        pytest.param(
            ["close", "volume"],
            0.001,
            (asked_names.CHECK_REFUSED, _VOLUME),
            True,
            2,
            id="refused-by-two-checks",
        ),
        pytest.param(
            ["close"] * 2,
            0.001,
            (asked_names.PRICES_UNUSABLE, _CLOSE),
            False,
            2,
            id="refused-twice-by-one-check",
        ),
        pytest.param(["data.empty_payload"], 60.0, CUT, True, 1, id="no-time-for-another"),
        pytest.param(["slow"], 0.001, _SLOW, True, 1, id="slow"),
        pytest.param(["lost"], 0.001, _LOST, True, 1, id="not-reached"),
    ],
)
def test_only_what_is_so_of_a_company_is_kept_of_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    answers: list[str],
    pause: float,
    why: tuple[str, str] | None,
    again: bool,
    asks: int,
) -> None:
    """An answer that cannot be used is asked for once more, and a company is asked for again at
    the next question unless one check refused it twice."""
    monkeypatch.setattr(asked_names, "ASK_AGAIN_AFTER", pause)
    source = Source()
    source.cut["NVDA"] = [*answers]
    with _opened(tmp_path) as asked:
        told = asked.fetch(("NVDA",), source, through=FRIDAY, observed_at=NOW)["NVDA"]
        assert len(source.asked) == asks
        assert (told.failure_code, told.cause) == (why or (None, None))
        assert (told.again, told.last) == (again, FRIDAY if why is None else None)
        source.cut.clear()
        later = asked.fetch(("NVDA",), source, through=FRIDAY, observed_at=NOW)["NVDA"]
        assert len(source.asked) == asks + again
        assert later.last == (FRIDAY if again or why is None else None)


@pytest.mark.proves("market_data_ops.one_bad_answer_says_nothing_of_a_company")
def test_a_source_that_is_not_reached_is_asked_for_no_other_company(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each would wait out the same dead line, so all are told of it at the first."""
    monkeypatch.setattr(asked_names, "AT_ONCE", 1)
    source, names = Source(), ("NVDA", "SPY", "MDLZ")
    source.cut["NVDA"] = ["lost"]
    with _opened(tmp_path) as asked:
        told = asked.fetch(names, source, through=FRIDAY, observed_at=NOW)
        assert [each.failure_code for each in told.values()] == [_LOST[0]] * 3
        assert [symbol for symbol, _ in source.asked] == ["NVDA"]
        later = asked.fetch(names, source, through=FRIDAY, observed_at=NOW)
        assert all(each.fetched for each in later.values())


@pytest.mark.proves("market_data_ops.a_question_ends_in_its_time")
def test_a_question_of_twenty_companies_ends_in_its_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What has come is kept, in the asked order. The others are told of as not in time, whoever
    held the turn, and the next question asks for them alone."""
    clock = _Clock()
    monkeypatch.setattr(asked_names, "monotonic", clock)
    monkeypatch.setattr(asked_names, "ANSWER_WITHIN", 2.0)
    names, source, open_ = [f"AAA{one:02}" for one in range(20)], Source(), Event()
    download = source.fetch_hydration

    def answers_eight(**how) -> HydrationEvidence:
        if how["provider_symbol"] in names[8:]:
            assert open_.wait(60)
        return download(**how)

    late = (asked_names.NOT_IN_TIME, True)
    with _opened(tmp_path) as asked, ThreadPoolExecutor(1) as people:
        with monkeypatch.context() as slow:
            slow.setattr(source, "fetch_hydration", answers_eight)
            began = monotonic()
            with asked_names.one_question():
                told = asked.fetch(names, source, through=FRIDAY, observed_at=NOW)
                clock.now = 2.0  # none is left
                asked.fetch(names[8:], source, through=FRIDAY, observed_at=NOW)
            assert monotonic() - began < 30.0
            assert [one for one, each in told.items() if each.fetched] == names[:8]
            assert {(told[one].failure_code, told[one].again) for one in names[8:]} == {late}
            turn = asked_names._turns[asked.path]
            with turn:
                waits = people.submit(
                    asked.fetch, names[8:9], source, through=FRIDAY, observed_at=NOW
                ).result()[names[8]]
            assert (waits.failure_code, waits.again) == late
            open_.set()
        source.asked.clear()
        monkeypatch.setattr(asked_names, "ANSWER_WITHIN", 60.0)
        again = asked.fetch(names, source, through=FRIDAY, observed_at=NOW)
        assert all(each.last == FRIDAY for each in again.values())
        assert {one for one, _ in source.asked} >= {*names[12:]}
        assert not {one for one, _ in source.asked} & {*names[:8]}


@pytest.mark.proves("market_data_ops.a_question_ends_in_its_time")
def test_only_what_ended_in_time_is_written_after_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A write outlasts the question. A read that ended before its last moment is written next, in
    the same turn, and one that ended in the write but after that moment is not."""
    clock = _Clock()
    monkeypatch.setattr(asked_names, "monotonic", clock)
    source, writing, over = Source(), Event(), Event()
    in_time, late = Event(), Event()
    download, check, written = source.fetch_hydration, asked_names.sanitize_payload, []

    def answers(**how) -> HydrationEvidence:
        waits, came = {"KO": (None, None), "PEP": (writing, in_time), "MDLZ": (over, late)}[
            how["provider_symbol"]
        ]
        if waits is not None:
            assert waits.wait(60)
        found = download(**how)
        clock.of.read = came
        return found

    def outlasts(manifest, provider, rows, symbols):
        assert asked_names._turns[asked.path].locked()
        if symbols == ("KO",):
            writing.set()
            assert in_time.wait(60)
            clock.now = ends
            over.set()
            assert late.wait(60)
        written.extend(symbols)
        return check(manifest, provider, rows, symbols)

    monkeypatch.setattr(source, "fetch_hydration", answers)
    monkeypatch.setattr(asked_names, "sanitize_payload", outlasts)
    with _opened(tmp_path) as asked, asked_names.one_question() as ends:
        told = asked.fetch(("KO", "PEP", "MDLZ"), source, through=FRIDAY, observed_at=NOW)
    assert written == ["KO", "PEP"]
    assert [each.fetched for each in told.values()] == [True, True, False]
    assert (told["MDLZ"].failure_code, told["MDLZ"].again) == (asked_names.NOT_IN_TIME, True)


@pytest.mark.proves("market_data_ops.a_question_ends_in_its_time")
def test_a_question_that_ends_says_nothing_of_what_it_never_asked_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One that waited for it and has time left asks for that company itself, and is told of the
    one its source did not answer for."""
    monkeypatch.setattr(asked_names, "AT_ONCE", 1)
    monkeypatch.setattr(asked_names, "monotonic", _Clock())
    monkeypatch.setattr(asked_names, "ANSWER_WITHIN", 2.0)
    source, names = Source(), ("KO", "PEP")
    source.hold = Event()
    with _opened(tmp_path) as asked, ThreadPoolExecutor(2) as people:
        turn = _Turn()
        monkeypatch.setitem(asked_names._turns, asked.path, turn)
        first = people.submit(asked.fetch, names, source, through=FRIDAY, observed_at=NOW)
        assert source.reached.wait(60)
        monkeypatch.setattr(asked_names, "ANSWER_WITHIN", 60.0)
        second = people.submit(asked.fetch, names, source, through=FRIDAY, observed_at=NOW)
        assert turn.second.wait(60)
        late = asked_names.NOT_IN_TIME
        assert [each.failure_code for each in first.result().values()] == [late, late]
        source.hold.set()
        told = second.result()
    assert [each.failure_code for each in told.values()] == [late, None]
    assert told["PEP"].fetched and [symbol for symbol, _ in source.asked] == ["KO", "PEP"]


@pytest.mark.proves("market_data_ops.a_question_ends_in_its_time")
def test_a_request_held_back_to_its_question_s_end_is_not_the_source_s_silence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its host is held by a slower source, so it never leaves. One that waited for the same
    company asks for it once the host is free."""
    from alphalattice.kernel.egress import EgressTimeout, Pace, yahoo, yahoo_session

    held, sent, source = Pace(), [], Source()
    host, download = "query1.finance.yahoo.com", source.fetch_hydration
    held.take(host, lambda: None, seconds=9_000.0)
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    monkeypatch.setattr(yahoo, "PACE", held)

    def answered(_method: str, url: str, **_: object) -> SimpleNamespace:
        sent.append(url)
        return SimpleNamespace(url=url, status_code=200, headers={})

    session = yahoo_session(lambda: SimpleNamespace(request=answered))
    with _opened(tmp_path) as asked, ThreadPoolExecutor(2) as people:
        turn = _Turn()

        def through_the_gate(**how) -> HydrationEvidence:
            assert turn.second.wait(60)
            try:
                session.request("GET", f"https://{host}/v8/finance/chart/KO")
            except EgressTimeout as late:
                monkeypatch.setattr(yahoo, "PACE", Pace())
                raise ProviderFetchError("data.provider_timeout", "late", retryable=True) from late
            return download(**how)

        monkeypatch.setattr(source, "fetch_hydration", through_the_gate)
        monkeypatch.setitem(asked_names._turns, asked.path, turn)
        first, second = (
            people.submit(asked.fetch, ("KO",), source, through=FRIDAY, observed_at=NOW)
            for _ in range(2)
        )
        told = [each.result()["KO"] for each in (first, second)]
    assert sorted(each.failure_code or "" for each in told) == ["", asked_names.NOT_IN_TIME]
    assert len(sent) == 1


@pytest.mark.proves("market_data_ops.a_question_ends_in_its_time")
def test_the_second_source_keeps_the_whole_replies_of_a_question_that_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reply that is still coming ends with the question, and its first lines are no prices."""
    from functools import partial

    from alphalattice.foundation.market_data_ops.sources import market_history
    from alphalattice.kernel.egress import HttpEgress, Pace

    clock, asked_for = _Clock(), []
    bar = b'{"timestamp": "2026-08-03T00:00:00Z", "close": 104}\n'

    class Line:
        """A connection whose first reply is whole, and whose second goes on in drops."""

        reads = 0

        def get_extra_info(self, _: str) -> None:
            return None

        def start_tls(self, **_: object) -> Line:
            return self

        def write(self, data: bytes, timeout: float) -> None:
            if data.startswith(b"GET "):
                asked_for.append(data)
                self.reads = 0

        def read(self, _: int, timeout: float) -> bytes:
            self.reads += 1
            if self.reads == 1:
                size = len(bar) if len(asked_for) == 1 else 9000
                return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % size + bar
            clock.now += 4.0
            return b" " if self.reads < 100 else b""

        def close(self) -> None:
            return None

    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    monkeypatch.setattr("httpcore.SyncBackend.connect_tcp", lambda *_, **__: Line())
    monkeypatch.setattr("alphalattice.kernel.egress.http.time", SimpleNamespace(monotonic=clock))
    monkeypatch.setattr(asked_names, "monotonic", clock)
    egress = partial(HttpEgress, pace=Pace(clock), per_second=1000.0, sleep=lambda _: None)
    monkeypatch.setattr(market_history, "HttpEgress", egress)
    with _opened(tmp_path) as asked:
        found = asked.secondary(("KO", "PEP"), through=MONDAY, admitted=lambda: True)
        workspace = history.kept_file_workspace(tmp_path / "workspace")
        assert workspace is not None
        kept = [
            history.read_kept_file(workspace, f"asked-names/market-history/{one}.json")
            for one in ("KO", "PEP")
        ]
    assert [one.symbol for one in found] == ["KO"] and len(asked_for) == 2
    assert asked_names.ANSWER_WITHIN <= clock.now < asked_names.ANSWER_WITHIN + 4.0
    assert kept == [found[0].kept(), None]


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
        source.dividends["VTI"] = (MONDAY,)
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
        assert (waits.failure_code, waits.cause) == CUT
        source.recent.clear()
        source.asked.clear()
        later = asked.fetch(("RKLB", "VTI", "BRK.B"), source, through=MONDAY, observed_at=NOW)
        assert [each.last for each in later.values()] == [MONDAY, MONDAY, FRIDAY]
        assert [each.fetched for each in later.values()] == [True, True, False]
        assert later["BRK.B"].failure_code is None
        sent = {symbol: [at for name, at in source.asked if name == symbol] for symbol in later}
        assert sent["RKLB"] == [date(2026, 8, 1)], "the day after the last one held"
        assert len(sent["VTI"]) == 2 and sent["VTI"][1] == FIRST
        # what cash paid is told of a record of any age, so its fund is read from its first day
        source.asked.clear()
        asked.fetch((CASH,), source, through=MONDAY, observed_at=NOW)
        assert source.asked == [(CASH, asked_names.FROM_ITS_FIRST_DAY[CASH])]
        assert not (tmp_path / "workspace" / "market-data.duckdb").exists()


@pytest.mark.proves("market_data_ops.an_asked_name_is_sent_for_once")
def test_a_name_kept_while_a_payout_could_be_dropped_is_read_whole_once(tmp_path: Path) -> None:
    """At its next new day, whatever that day brings; what it had lacked is told once."""
    source, paid = Source(), date(2026, 6, 15)
    with _opened(tmp_path) as asked:
        asked.fetch(("VTI",), source, through=date(2026, 7, 30), observed_at=NOW)
        every, may = (date.min, date.max), (date(2026, 5, 1), date(2026, 5, 29))
        assert asked.payouts_added("VTI", every) == ()
        history.remove_workspace_file("w1", "asked-names/payouts/VTI.json")  # as it was kept then
        source.dividends["VTI"] = (paid,)
        source.asked.clear()
        for through in (FRIDAY, MONDAY):
            told = asked.fetch(("VTI",), source, through=through, observed_at=NOW)["VTI"]
            assert (told.last, told.failure_code) == (through, None)
        assert source.asked == [("VTI", FRIDAY), ("VTI", FIRST), ("VTI", date(2026, 8, 1))]
        assert [asked.payouts_added("VTI", of) for of in (may, every, every)] == [(), (paid,), ()]


@pytest.mark.proves("market_data_ops.an_asked_name_is_sent_for_once")
def test_payouts_that_two_reads_brought_each_wait_for_an_answer_over_them(tmp_path: Path) -> None:
    """The next payout has the whole history read again, before the first one found was told."""
    source, before, paid = Source(), date(2026, 5, 14), date(2026, 6, 15)
    every = (date.min, date.max)
    with _opened(tmp_path) as asked:
        asked.fetch(("VTI",), source, through=date(2026, 7, 30), observed_at=NOW)
        history.remove_workspace_file("w1", "asked-names/payouts/VTI.json")  # as it was kept then
        for through, listed in ((FRIDAY, (paid,)), (MONDAY, (before, paid, MONDAY))):
            source.dividends["VTI"] = listed
            told = asked.fetch(("VTI",), source, through=through, observed_at=NOW)["VTI"]
            assert (told.last, told.failure_code) == (through, None)
        assert asked.payouts_added("VTI", (paid, paid)) == (paid,)
        assert [asked.payouts_added("VTI", every) for _ in range(2)] == [(before,), ()]


@pytest.mark.proves("market_data_ops.an_asked_name_is_sent_for_once")
@pytest.mark.parametrize("busy", [(), ("RKLB",)], ids=["prices", "a-busy-source"])
def test_a_second_ask_for_a_name_waits_for_the_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, busy: tuple[str, ...]
) -> None:
    """Two asks at one moment send one request, and both are told what came of it. One that reads
    while the first makes the store, at its second table or its last, finds none yet."""
    source, found = Source(), []
    source.hold = Event()
    source.busy.update(busy)
    # What was asked is remembered by the folder, and both cases may be given one of one name.
    folder = tmp_path / f"busy-{len(busy)}"
    with _opened(folder) as asked, ThreadPoolExecutor(3) as people:

        def read_before(make: Callable[..., None]) -> Callable[..., None]:
            def making(connection: object) -> None:
                if len(found) < 4:
                    found.append(people.submit(asked.held, ["RKLB"]).exception(60))
                    found.append(people.submit(asked.store).result(60))
                make(connection)

            return making

        for step in ("ensure_market_schema", "_ensure_market_journal"):
            monkeypatch.setattr(duckdb, step, read_before(getattr(duckdb, step)))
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
        assert found == ([] if busy else [None] * 4)


@pytest.mark.proves("market_data_ops.an_asked_name_is_sent_for_once")
@pytest.mark.parametrize("taken", [("RKLB", "VTI"), ("VTI", "RKLB")], ids=["after", "before"])
def test_a_stopped_fetch_keeps_what_it_finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, taken: tuple[str, str]
) -> None:
    """The name whose audit is cut off leaves nothing; the one written before it stands, and the
    next ask sends for the others alone, whichever download was taken first. A source that turns
    one away is not asked for the rest."""
    monkeypatch.setattr(asked_names, "AT_ONCE", 1)
    source, begun = Source(), Event()
    download = source.fetch_hydration

    def second_waits(**how) -> HydrationEvidence:
        if how["provider_symbol"] == taken[1]:  # it ends once the first is being written
            assert begun.wait(60)
        return download(**how)

    kept = [*taken[: taken.index("VTI")]]
    with _opened(tmp_path) as asked:
        audit = MarketDataRepository.complete_action_audit

        def cut(store: MarketDataRepository, manifest: UniverseManifest, *seen, **how):
            begun.set()
            if manifest.listings[0].symbol == "VTI":
                raise KeyboardInterrupt
            return audit(store, manifest, *seen, **how)

        with monkeypatch.context() as stopped:
            stopped.setattr(MarketDataRepository, "complete_action_audit", cut)
            stopped.setattr(source, "fetch_hydration", second_waits)
            with pytest.raises(KeyboardInterrupt):
                asked.fetch(taken, source, through=FRIDAY, observed_at=NOW)
        assert [*asked.held(("RKLB", "VTI"))] == kept
        assert (_served("RKLB") > 0, _served("VTI")) == (bool(kept), 0)

        source.asked.clear()
        source.busy.add("VTI")
        told = asked.fetch(("RKLB", "VTI", "QQQ"), source, through=FRIDAY, observed_at=NOW)
        assert [symbol for symbol, _ in source.asked] == ["RKLB", "VTI"][len(kept) :]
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


@dataclass(frozen=True, slots=True)
class _SecondaryCase:
    yahoo: str = "data.provider_timeout"
    names: tuple[str, ...] = ("RKLB",)
    path: tuple[str, ...] = ("RKLB",)
    since: str | None = "2026-07-31"
    reply: str = "bars"
    network: bool | None = True
    reads_only: bool = False
    outcome: str = "prices"
    recovery: bool = False
    language: Literal["en", "zh"] = "en"


@pytest.mark.proves("market_data_ops.asked_share_fallback_keeps_one_source")
@pytest.mark.parametrize(
    "case",
    [
        pytest.param(_SecondaryCase("data.rate_limited"), id="primary-rate-limited"),
        pytest.param(_SecondaryCase(), id="primary-timeout"),
        pytest.param(_SecondaryCase("data.provider_session_unstable"), id="primary-unstable"),
        pytest.param(
            _SecondaryCase("data.provider_fetch_failed", recovery=True), id="yahoo-recovers"
        ),
        pytest.param(
            _SecondaryCase("asked_names.no_such_company", path=(), outcome="refused"),
            id="no-company",
        ),
        pytest.param(_SecondaryCase("no-such-symbol", path=(), outcome="refused"), id="no-prices"),
        pytest.param(_SecondaryCase("data.empty_payload"), id="primary-incomplete"),
        pytest.param(_SecondaryCase("lost"), id="primary-not-reached"),
        pytest.param(
            _SecondaryCase(yahoo="invalid-prices", path=(), outcome="refused"), id="audit-refusal"
        ),
        pytest.param(_SecondaryCase(reply="503", outcome="refused"), id="secondary-refusal"),
        pytest.param(
            _SecondaryCase(names=("RKLB", "VTI"), reply="429", outcome="refused"),
            id="secondary-rate-limit-ends-batch",
        ),
        pytest.param(_SecondaryCase(since=None, outcome="coverage"), id="default-window-too-long"),
        pytest.param(
            _SecondaryCase(since="2026-07-30", reply="split", outcome="coverage"),
            id="window-crosses-possible-split",
        ),
        pytest.param(_SecondaryCase(reply="split"), id="window-after-possible-split"),
        pytest.param(_SecondaryCase(reply="empty", outcome="refused"), id="empty-ndjson"),
        pytest.param(_SecondaryCase(reply="cut", outcome="refused"), id="cut-ndjson"),
        pytest.param(
            _SecondaryCase(reply="gap", outcome="coverage", since="2026-07-29"),
            id="missing-session",
        ),
        pytest.param(
            _SecondaryCase(since="2026-07-30", reply="late", outcome="coverage"),
            id="day-is-not-available-yet",
        ),
        pytest.param(
            _SecondaryCase(names=("BRK.B",), path=("BRK.B",), language="zh"), id="class-with-dot"
        ),
        pytest.param(
            _SecondaryCase(names=("RKLB", "KO"), path=(), outcome="mixed"), id="mixed-availability"
        ),
        pytest.param(_SecondaryCase(path=(), reads_only=True, outcome="refused"), id="read-only"),
        pytest.param(_SecondaryCase(path=(), network=False, outcome="refused"), id="network-off"),
        pytest.param(_SecondaryCase(network=None), id="under-the-question-alone"),
    ],
)
def test_secondary_prices_answer_only_a_whole_asked_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: _SecondaryCase
) -> None:
    """Send the public look request through the primary owner and the real egress gate."""
    import json
    from functools import partial

    import httpx

    from alphalattice.control.product_host.composition import data_question, tool_calls
    from alphalattice.control.product_host.composition.operation_route_families import (
        WorkspaceOperationCall,
    )
    from alphalattice.control.workspace_runtime.network_access import set_network_access
    from alphalattice.foundation.market_data_ops.sources import market_history
    from alphalattice.interface.local_application.cli_contract import (
        REQUEST_LANGUAGE,
        REQUEST_PROVENANCE,
        RequestProvenance,
    )
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )
    from alphalattice.kernel.egress import HttpEgress, Pace
    from tests.integration.product_host.composition.test_data_question import _host

    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    monkeypatch.setattr(data_question, "bring_reports", lambda *args, **kwargs: {})
    asked_at = []
    days = _sessions(date(2026, 7, 29), MONDAY)
    closes = (100, 150, 150, 153) if case.reply == "split" else (100, 101, 102, 104)

    def reply(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "getmarkethistory.com"
        assert request.headers["user-agent"] == "AlphaLattice"
        assert request.url.path.startswith("/api/v1/bars/stocks/us/")
        assert request.url.path.endswith("/1d") and not request.url.query
        asked_at.append(request.url.path.split("/")[-2])
        if case.reply in {"429", "503"}:
            return httpx.Response(int(case.reply))
        bars = [
            json.dumps({"timestamp": f"{day}T00:00:00Z", "close": close})
            for day, close in zip(days, closes, strict=True)
            if (case.reply != "gap" or day != FRIDAY) and (case.reply != "late" or day != MONDAY)
        ]
        if case.reply == "cut":
            bars.append('{"timestamp":')
        return httpx.Response(200, text="" if case.reply == "empty" else "\n".join(bars))

    monkeypatch.setattr(
        market_history,
        "HttpEgress",
        partial(HttpEgress, transport=httpx.MockTransport(reply), pace=Pace()),
    )
    with _opened(tmp_path) as apart:
        workspace = tmp_path / "workspace"
        if case.network is not None:
            set_network_access(workspace, enabled=case.network, now=NOW)
        source = Source()
        if case.recovery:
            apart.fetch(("RKLB",), source, through=FRIDAY, observed_at=NOW)
            source.asked.clear()
        if case.yahoo == "invalid-prices":
            source.invalid_prices.update(case.names)
        elif case.yahoo in {"data.empty_payload", "lost"}:
            source.cut = {symbol.replace(".", "-"): [case.yahoo] * 2 for symbol in case.names}
        elif case.yahoo == "no-such-symbol":
            source.halted.update(case.names)
        else:
            source.refusals = {
                symbol.replace(".", "-"): case.yahoo for symbol in case.names if symbol != "KO"
            }
        host = _host(workspace, source)
        host.activations = host.workspace_manifest = None
        host.goals.first_use, host.goals.preparation_completed = lambda: None, lambda: True
        host.execute = lambda request, caller: data_question.route(
            WorkspaceOperationCall(host, request, caller)
        )
        request = PortfolioResearchOperationRequest(
            operation="ANALYZE_LOOK", names=case.names, since=case.since
        )
        language = REQUEST_LANGUAGE.set(case.language)
        provenance = REQUEST_PROVENANCE.set(RequestProvenance(reads_only=case.reads_only))
        try:
            answer = tool_calls.route(WorkspaceOperationCall(host, request, "HUMAN"))
        finally:
            REQUEST_PROVENANCE.reset(provenance)
            REQUEST_LANGUAGE.reset(language)
        assert tuple(asked_at) == case.path
        if case.outcome == "prices":
            assert answer["status"] == "ANALYZE_LOOK"
            (share,) = answer["subjects"]
            assert (share["name"], share["source"], share["first_day"], share["last_day"]) == (
                case.names[0],
                "market-history",
                "2026-07-31",
                "2026-08-03",
            )
            assert share["price_basis"] == "regular_session_last_trade"
            assert share["dividends_included"] is False and share["available"] == "next_morning"
            assert share["figures"]["return_by_price"]["value"] == round(
                closes[-1] / closes[-2] - 1, 6
            )
            assert share["figures"].keys() == {
                "return_by_price",
                "last_price",
                "deepest_fall_since",
            }
            assert "Market History" in answer["sentence"]
            use = answer["network_use"]
            assert use["under"] == ("PERSON" if case.network else "ASKED")
            assert "Market History" in use["words"] and case.names[0] in use["words"]
            if case.language == "zh":
                assert "最后一笔成交" in answer["sentence"] and "不含股息" in answer["sentence"]
            key = f"asked-names/market-history/{case.names[0]}.json"
            workspace_id = history.kept_file_workspace(workspace)
            assert workspace_id is not None
            held = history.read_kept_file(workspace_id, key)
            assert held is not None and json.loads(held)[-1] == ["2026-08-03", closes[-1]]
            assert apart.held(case.names).keys() == ({"RKLB"} if case.recovery else set())
            if case.recovery:
                assert apart.held(case.names)["RKLB"].last == FRIDAY
                source.refusals.clear()
                recovered = tool_calls.route(WorkspaceOperationCall(host, request, "HUMAN"))
                assert recovered["status"] == "ANALYZE_LOOK"
                assert "source" not in recovered["subjects"][0]
                assert apart.held(case.names)["RKLB"].last == MONDAY
                assert [start for symbol, start in source.asked if symbol == "RKLB"] == [
                    date(2026, 8, 1),
                    date(2026, 8, 1),
                ]
                assert tuple(asked_at) == case.path
        elif case.outcome == "mixed":
            assert [share["name"] for share in answer["subjects"]] == ["KO"]
            assert all("source" not in share for share in answer["subjects"])
        else:
            assert answer["status"] == "REFUSED"
            if case.outcome == "coverage":
                assert answer["secondary_prices"]["source"] == "market-history"
                assert "Market History" in answer["secondary_prices_note"]
            else:
                assert "secondary_prices" not in answer
                if case.reply in {"429", "503", "empty", "cut"}:
                    assert answer["failure_code"] == asked_names.NOT_IN_TIME
                if case.reads_only:
                    assert answer["failure_code"] == "asked_names.session_reads_only"
                    assert not source.asked
                if case.yahoo == "invalid-prices":
                    assert answer["failure_code"] == "asked_names.prices_unusable"
