"""Provider boundary for the local pre-Factor Research playpen workflow.

The interface returns provider-shaped observations only.  Sanitization,
identity scope, persistence, action reconciliation, and snapshot admission stay
with deterministic AlphaLattice-owned code.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cache
from importlib.metadata import PackageNotFoundError, version
from itertools import pairwise, repeat
from pathlib import Path
from threading import Lock
from types import MappingProxyType, SimpleNamespace
from typing import Any, Final, Protocol, runtime_checkable
from zoneinfo import ZoneInfo

import numpy as np

from alphalattice.capabilities.domain_contracts.spans import spanned
from alphalattice.capabilities.domain_contracts.waits import pause
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    ProviderAdjustedClosePoint,
)
from alphalattice.foundation.market_data_ops.sources.newest_row import (
    NewestRow,
    chart_session,
    drop_after,
    regular_hours,
    settle,
)
from alphalattice.foundation.market_data_ops.sources.payouts import (
    Listed,
    Repeat,
    as_listed,
    each_once,
    naming,
)
from alphalattice.foundation.market_data_ops.sources.price_integrity import (
    SplitAdjustedPriceIntegrityError,
    split_adjusted_history_holds,
    validate_split_adjusted_history,
)
from alphalattice.kernel.egress import EgressRefusal, HttpSource, require_network, yahoo_session
from alphalattice.kernel.identity import canonical_hash
from alphalattice.markets import asked_market

YFINANCE_PRICE_POLICY: Mapping[str, object] = {
    "actions": True,
    "auto_adjust": False,
    "repair": True,
    "repair_hours": "regular",
    "payouts": "as-listed-but-one-told-twice",
    "newest_close": "own-regular-price-else-regular-hours-and-estimated-volume-else-missing",
    "split_integrity": "action-aligned-open-ratio-and-unexplained-fivefold-discontinuity",
}
_POLICY_HASHES = {
    repair: canonical_hash({**YFINANCE_PRICE_POLICY, "repair": repair}) for repair in (True, False)
}
"""The price policy's identity, as the library repairs an answer and as the source sends it."""
YFINANCE_PRICE_POLICY_HASH = _POLICY_HASHES[True]


DEFERRED_PROVIDER_CODES = (
    "data.rate_limited",
    "data.provider_session_unstable",
    "data.provider_timeout",
)
"""Transport refusals still retryable at settlement, in first-use reporting order."""


NO_SUCH: Final = "NO_SUCH"
"""The source says itself that it has nothing under the symbol."""
INCOMPLETE: Final = "INCOMPLETE"
"""The source's answer lacks what every whole one has. It says nothing of the symbol: a busy
source answers late and in pieces."""
REFUSED: Final = "REFUSED"
"""An answer came, and a check of ours refused its rows: the code names the check."""
NOT_REACHED: Final = "NOT_REACHED"
"""No answer came, since this computer did not reach the source."""
INCOMPLETE_BACKOFF_SECONDS = 2.0


class ProviderFetchError(RuntimeError):
    """A safe provider observation that can be grouped or remediated by the host."""

    def __init__(
        self, code: str, detail: str, *, retryable: bool, answer: str | None = None
    ) -> None:
        """Record a stable failure code and whether the host may retry.

        Args:
            code: Machine-readable provider failure code.
            detail: Safe explanation of the provider observation.
            retryable: Whether another attempt may resolve the failure.
            answer: `NO_SUCH`, `INCOMPLETE`, `REFUSED` or `NOT_REACHED`; None where nothing more is
                known.

        """
        super().__init__(detail)
        self.code = code
        self.retryable = retryable
        self.answer = answer

    def backed_off(
        self, attempt: int, attempts: int, sleep: Callable[[float], object] = pause
    ) -> ProviderFetchError:
        """This failure of attempt `attempt` of `attempts`, after the wait its retry owes: a rate
        limit waits `RATE_LIMIT_BACKOFF_SECONDS`, doubling up to `RATE_LIMIT_BACKOFF_CAP_SECONDS`,
        so a retry never asks a provider that refused for load again at once, and an incomplete
        answer waits `INCOMPLETE_BACKOFF_SECONDS`. Any other failure, and a last attempt, waits for
        nothing."""
        if self.code == "data.rate_limited" and attempt < attempts:
            sleep(
                min(RATE_LIMIT_BACKOFF_CAP_SECONDS, RATE_LIMIT_BACKOFF_SECONDS * 2 ** (attempt - 1))
            )
        elif self.answer in {INCOMPLETE, REFUSED} and attempt < attempts:
            sleep(INCOMPLETE_BACKOFF_SECONDS)
        return self


class ConflictingSessionRowsError(ProviderFetchError):
    """Safe diagnostics for a rejected daily chart, without the provider's row values."""

    def __init__(self, symbol: str, session: date, fields: Sequence[str]) -> None:
        """Name the rejected session and the fields whose observed values disagree."""
        super().__init__(
            "data.conflicting_session_rows",
            f"Yahoo returned conflicting rows for {symbol} on {session.isoformat()}: "
            + ", ".join(fields),
            retryable=True,
            answer=REFUSED,
        )


RATE_LIMIT_BACKOFF_SECONDS = 2.0
"""The first wait after a rate-limited attempt; each later one doubles it."""
RATE_LIMIT_BACKOFF_CAP_SECONDS = 30.0
"""The longest wait between two attempts; a longer refusal is the caller's deferral's to wait."""


class MarketDataProvider(Protocol):
    """Minimal provider capability needed by the deterministic data operation."""

    name: str

    def fetch_daily(
        self, symbols: Sequence[str], *, start: date, end: date
    ) -> Mapping[str, Sequence[Mapping[str, object]]]:
        """Fetch provider-shaped daily rows for the requested symbols and dates."""
        ...

    def fetch_action_history(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> Sequence[CorporateActionEvent]:
        """Fetch the provider's corporate actions over a bounded date range."""
        ...

    def fetch_adjusted_close_history(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> Sequence[ProviderAdjustedClosePoint]:
        """Fetch adjusted closes for diagnostics outside the raw-bar identity."""
        ...


def fetches_locally(provider: object) -> bool:
    """Whether `provider` declares `fetches_locally`: it reaches no network, so it needs no yes
    to it, and delivers a listing sooner than a batch's fixed write cost, so its writes need not
    overlap its fetches. One that says nothing reaches the network."""
    return bool(getattr(provider, "fetches_locally", False))


@dataclass(frozen=True)
class HydrationEvidence:
    """One bounded history response split into governed evidence surfaces.

    Adjusted closes remain ephemeral diagnostic input.  They are never part of
    the canonical raw-bar payload or its revision identity.
    """

    daily_rows: tuple[Mapping[str, object], ...]
    actions: tuple[CorporateActionEvent, ...]
    adjusted_closes: tuple[ProviderAdjustedClosePoint, ...]
    repaired_sessions: tuple[date, ...] = ()
    provider_policy_hash: str | None = None
    provisional_sessions: tuple[date, ...] = ()
    """The newest session when its row was built from its regular hours and proved close, since
    the source had not settled it: its open, range and volume move once more."""
    quote_unit: str | None = None
    """The unambiguous unit on the daily chart, including a provider's minor-currency spelling."""
    instrument_type: str | None = None
    """The vendor's security kind, when it named one on the daily chart."""
    quote_zone: str | None = None
    """The timezone Yahoo attached to its daily labels."""


@runtime_checkable
class HistoricalHydrationProvider(Protocol):
    """Optional single-response history capability used by full onboarding."""

    name: str

    def fetch_hydration(
        self,
        *,
        listing_id: str,
        provider_symbol: str,
        start: date,
        end: date,
    ) -> HydrationEvidence:
        """Fetch one bounded response with bars, actions, and diagnostics."""
        ...


@dataclass(frozen=True)
class SectorObservation:
    """A current-provider classification, deliberately not a historical taxonomy."""

    provider: str
    provider_symbol: str
    sector_name: str
    sector_key: str | None
    payload_hash: str


class SectorReferenceProvider(Protocol):
    """Optional, rate-governed sector capability separate from price retrieval."""

    name: str

    def fetch_current_sector(self, *, provider_symbol: str) -> SectorObservation:
        """Fetch the provider's current sector label for one symbol."""
        ...


def _plain_number(value: object) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _plain_numbers(values: Any) -> tuple[list[float | None], Any]:
    """`_plain_number` of each value, and the same values as float64 with NaN for None.

    A numeric column converts as one array, which gives each value the same double `float()`
    gives it; any other column keeps the scalar rule."""
    array = np.asarray(values)
    if array.dtype.kind in "biuf":
        numbers = array.astype(np.float64)
        finite = np.isfinite(numbers)
        plain = numbers.tolist()
        if not finite.all():
            numbers[~finite] = np.nan
            plain = [
                value if keep else None for value, keep in zip(plain, finite.tolist(), strict=True)
            ]
        return plain, numbers
    plain = [_plain_number(value) for value in values]
    return plain, np.array([np.nan if value is None else value for value in plain], np.float64)


def _names_none(exc: Exception) -> bool:
    """Whether the library found nothing under a symbol, which it says of a lost answer too."""
    return any(kind.__name__ == "YFTickerMissingError" for kind in type(exc).__mro__)


def _error(exc: Exception) -> ProviderFetchError:
    detail = str(exc).strip()
    if isinstance(exc, EgressRefusal):
        off = exc.failure_code == "egress.network_disabled"
        return ProviderFetchError(
            exc.failure_code, detail, retryable=False, answer=None if off else NOT_REACHED
        )
    normalized = detail.casefold()
    if any(kind.__name__ == "ConnectionError" for kind in type(exc).__mro__):
        # No listing is judged by a lost line: this code defers a first use and a daily update.
        return ProviderFetchError(
            "data.provider_timeout",
            detail or type(exc).__name__,
            retryable=True,
            answer=NOT_REACHED,
        )
    if isinstance(exc, TimeoutError) or "timeout" in normalized or "timed out" in normalized:
        return ProviderFetchError(
            "data.provider_timeout", detail or type(exc).__name__, retryable=True
        )
    if "429" in normalized or "rate limit" in normalized:
        return ProviderFetchError("data.rate_limited", detail or type(exc).__name__, retryable=True)
    if "curl" in normalized and any(
        marker in normalized
        for marker in ("already in use", "bad handle", "multi handle", "session")
    ):
        return ProviderFetchError(
            "data.provider_session_unstable",
            detail or type(exc).__name__,
            retryable=True,
        )
    if "database is locked" in normalized:
        # yfinance 1.5.1 lazily creates process-global Peewee cache tables.
        # A first-use race is transport infrastructure instability, not a
        # permanent per-listing data failure.
        return ProviderFetchError(
            "data.provider_session_unstable",
            detail or type(exc).__name__,
            retryable=True,
        )
    # What the library makes of an answer it cannot read; a host not reached is an OSError.
    unread = not isinstance(exc, OSError) and (
        isinstance(exc, (ValueError, LookupError, TypeError, AttributeError)) or _names_none(exc)
    )
    return ProviderFetchError(
        "data.provider_fetch_failed",
        detail or type(exc).__name__,
        retryable=unread,
        answer=INCOMPLETE if unread else None,
    )


def no_such_symbol(symbol: str) -> ProviderFetchError:
    """The source's own word that it has nothing under this symbol in the window asked for."""
    return ProviderFetchError(
        "data.empty_payload", f"no prices of {symbol}", retryable=False, answer=NO_SUCH
    )


def names_no_symbol(error: ProviderFetchError) -> bool:
    """Whether the source answered that it has no such symbol; False where it did not answer, or
    its answer lacks what a whole one has."""
    return error.answer == NO_SUCH


def says_nothing_stands(document: Any, start: object = None) -> bool:
    """Whether a chart answer says itself that nothing stands under its symbol from `start`, in
    seconds: it names no such symbol, no data of these days, a last trade before them, or, as of
    a fund that goes by another symbol now, no trade and no currency at all. An answer that is
    only empty says nothing."""
    try:
        chart = document["chart"]
        if error := chart.get("error"):
            told = str(error.get("description") or "")
            return error.get("code") == "Not Found" or told.startswith("Data doesn't exist for")
        (found,) = chart["result"]
        traded, meta = found["meta"]["regularMarketTime"], found["meta"]
        never = traded is None and meta["currency"] is None
        return not found.get("timestamp") and (never or traded < start)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def _same_chart_value(left: Any, right: Any) -> bool:
    return left == right or (
        isinstance(left, float)
        and isinstance(right, float)
        and math.isnan(left)
        and math.isnan(right)
    )


def _reject_conflicting_daily_rows(document: Any, symbol: str) -> None:
    """Check quote values before yfinance merges observations with the same session date."""
    try:
        chart = document["chart"]["result"][0]
        stamps = chart["timestamp"]
        if not stamps:
            return
        timezone = ZoneInfo(chart["meta"]["exchangeTimezoneName"])
        indicators = chart["indicators"]
        quote = indicators["quote"][0]
        columns = {name: quote[name] for name in ("close", "high", "low", "open", "volume")}
        if "adjclose" in indicators:
            columns["adjclose"] = indicators["adjclose"][0]["adjclose"]
        by_session: dict[date, int] = {}
        for position, stamp in enumerate(stamps):
            session = chart_session(stamp, timezone)
            first = by_session.setdefault(session, position)
            if first == position:
                continue
            differing = sorted(
                name
                for name, column in columns.items()
                if not _same_chart_value(column[first], column[position])
            )
            if differing:
                raise ConflictingSessionRowsError(symbol, session, differing)
    except (
        IndexError,
        KeyError,
        OSError,
        OverflowError,
        TypeError,
        ValueError,
    ):
        # Let the library handle missing or malformed chart metadata and array shapes as before.
        return


@dataclass(frozen=True)
class _ChartResponse:
    """A chart answer whose document is checked and made ready before the library reads it."""

    response: Any
    prepare: Callable[[Any], object]

    def __getattr__(self, name: str) -> Any:
        return getattr(self.response, name)

    def json(self) -> Any:
        document = self.response.json()
        self.prepare(document)
        return document


_YAHOO = "https://query2.finance.yahoo.com"
_NEWEST_ROW_TIMEOUT = 10
"""Seconds for each request of a row the source has not settled, the library's own bound."""
_ACTION_COLUMNS = ("Stock Splits", "Dividends", "Capital Gains")
_DAILY_COLUMNS = ("Open", "High", "Low", "Close", "Volume", *_ACTION_COLUMNS)


@dataclass(frozen=True, slots=True)
class _HistoryColumns:
    """Borrow the finished history's dates and the columns its projections need."""

    dates: Sequence[date]
    values: Mapping[str, Sequence[object]]
    _numbers: dict[str, tuple[list[float | None], Any]] = field(default_factory=dict)

    @classmethod
    def read(cls, frame: Any, names: Sequence[str]) -> _HistoryColumns:
        """Read each present column into its array once without coercing neighboring columns."""
        return cls(
            frame.index.date,
            {name: frame[name].to_numpy(copy=False) for name in names if name in frame},
        )

    def numbers(self, name: str) -> tuple[list[float | None], Any]:
        """A column's plain numbers and their float64 array, each converted once; an absent
        column is missing values."""
        if name not in self._numbers:
            values = self.values.get(name)
            self._numbers[name] = (
                ([None] * len(self.dates), np.full(len(self.dates), np.nan))
                if values is None
                else _plain_numbers(values)
            )
        return self._numbers[name]

    def rows(self, *names: str) -> Iterator[tuple[Any, ...]]:
        """Align requested columns to the dates, treating an absent column as missing values."""
        values = (
            self.values[name] if name in self.values else repeat(None, len(self.dates))
            for name in names
        )
        return zip(self.dates, *values, strict=True)


@dataclass
class YFinanceMarketDataProvider:
    """Explicit yfinance adapter with per-symbol evidence and host-owned concurrency."""

    cache_root: Path
    name: str = "yfinance"
    _runtime_module: Any = field(default=None, init=False, repr=False)
    _session: Any = field(default=None, init=False, repr=False)
    _initialization_lock: Lock = field(default_factory=Lock, init=False, repr=False)

    @contextmanager
    def _ticker(
        self,
        yf: Any,
        symbol: str,
        provisional: list[date] | None = None,
        quotes: set[tuple[str | None, str | None, str | None]] | None = None,
        *,
        last_quoted: date | None = None,
        absent: set[str] | None = None,
        lost: list[Exception] | None = None,
        listed: Listed | None = None,
    ) -> Iterator[Any]:
        """Coalesce native GETs and check daily chart bodies before normalization.

        A bounded daily answer's newest row is made its session's own (`newest_row.settle`),
        and named in `provisional` when it was built from the session's regular hours. Every
        intraday answer, which only the library's repair asks for, holds regular hours alone.
        A quote's day ends at midnight, so nothing is built for it: `last_quoted` is the last day
        that is read of one. The payouts the source lists itself go into `listed`.
        The symbol goes into `absent` where an answer says itself that nothing stands under it,
        and a request that got no answer into `lost`, since the library drops some of them.
        """
        require_network(HttpSource.YAHOO_FINANCE)
        ticker = yf.Ticker(symbol, session=self._session)
        native_get = ticker._data.get
        refusal: ProviderFetchError | None = None

        def asked(path: str, params: Mapping[str, object]) -> Any:
            """The answer's document, None for one that is no document: it proves nothing."""
            answer = get(f"{_YAHOO}{path}", dict(params), timeout=_NEWEST_ROW_TIMEOUT)
            if answer.status_code >= 500:  # the source is down: ask again, never judge the row
                raise ProviderFetchError(
                    "data.provider_unavailable",
                    f"the source answered {answer.status_code}",
                    retryable=True,
                )
            try:
                return answer.json()
            except ValueError:
                return None

        def hours(start: int, end: int) -> Any:
            return asked(
                f"/v8/finance/chart/{symbol}",
                {"period1": start, "period2": end, "interval": "1h"},
            )

        def quote() -> Any:
            return asked("/v7/finance/quote", {"symbols": symbol})

        def verify(document: Any) -> None:
            nonlocal refusal
            try:
                _reject_conflicting_daily_rows(document, symbol)
            except ProviderFetchError as error:
                refusal = error
                raise

        def heard(document: Any, start: object = None) -> None:
            if absent is not None and says_nothing_stands(document, start):
                absent.add(symbol)

        def bounded(document: Any) -> None:
            if last_quoted is not None:
                drop_after(document, last_quoted)
            verify(document)
            if listed is not None:
                listed.hear(document)
            if quotes is not None:
                with suppress(KeyError, TypeError, IndexError):
                    meta = document["chart"]["result"][0]["meta"]
                    unit = meta.get("currency")
                    instrument = meta.get("instrumentType")
                    zone = meta.get("exchangeTimezoneName")
                    quotes.add(
                        (
                            unit if isinstance(unit, str) else None,
                            instrument if isinstance(instrument, str) else None,
                            zone if isinstance(zone, str) else None,
                        )
                    )
            if last_quoted is not None:
                return  # There is no regular-hours close to recover from intraday prices.
            became, session = settle(document, hours, quote)
            if became is NewestRow.PROVISIONAL and provisional is not None and session is not None:
                provisional.append(session)

        def sent_get(url: str, **options: Any) -> Any:
            try:
                return native_get(url, **options)
            except Exception as error:
                if lost is not None:
                    lost.append(error)
                raise

        def checked_get(url: str, params: Any = None, **options: Any) -> Any:
            if "/v8/finance/chart/" not in url or params is None:
                return sent_get(url, params=params, **options)
            if params.get("interval") != "1d":  # the library's repair asks for extended hours
                regular = {**params, "includePrePost": False}
                return _ChartResponse(sent_get(url, params=regular, **options), regular_hours)
            response = sent_get(url, params=params, **options)
            # The one-day timezone probe reads metadata only.
            if params.get("range") == "1d":
                return _ChartResponse(response, heard)
            since = params.get("period1")

            def checked(document: Any) -> None:
                heard(document, since)
                (verify if since is None else bounded)(document)

            return _ChartResponse(response, checked)

        get = yf.data.lru_cache_freezeargs(cache(checked_get))
        ticker._data = SimpleNamespace(get=get, cache_get=get)
        try:
            yield ticker
        finally:
            # yfinance can suppress its history exception when reading the actions property.
            if refusal is not None:
                raise refusal

    def execution_identity(self) -> Mapping[str, object]:
        """Return the exact provider behavior that can change stored observations."""
        try:
            package_version = version("yfinance")
        except PackageNotFoundError:  # pragma: no cover - diagnosed before provider use
            package_version = "unavailable"
        return {
            "provider": self.name,
            "adapter": f"{type(self).__module__}.{type(self).__qualname__}",
            "package": "yfinance",
            "package_version": package_version,
            "price_policy_hash": YFINANCE_PRICE_POLICY_HASH,
        }

    def _module(self) -> Any:
        if self._runtime_module is not None:
            return self._runtime_module
        with self._initialization_lock:
            if self._runtime_module is not None:
                return self._runtime_module
            try:
                import yfinance as yf
            except ImportError as exc:  # pragma: no cover - environment diagnosis
                raise ProviderFetchError(
                    "data.provider_unavailable",
                    "yfinance is not installed in the selected Python environment",
                    retryable=False,
                ) from exc
            self.cache_root.mkdir(parents=True, exist_ok=True)
            try:
                yf.cache.set_cache_location(str(self.cache_root))
                # Exact-version yfinance source shows that timezone, cookie,
                # and ISIN caches each lazily run SQLite DDL.  Initialize them
                # once under the provider lock before host workers fan out.
                for getter_name in (
                    "get_tz_cache",
                    "get_cookie_cache",
                    "get_isin_cache",
                ):
                    getattr(yf.cache, getter_name)().initialise()
            except Exception as exc:
                raise _error(exc) from exc
            self._session = yahoo_session(yf._http.new_session)
            self._runtime_module = yf
            return yf

    def _daily_history(
        self,
        yf: Any,
        symbol: str,
        start: date,
        end: date,
        provisional: list[date] | None = None,
        *,
        quotes: set[tuple[str | None, str | None, str | None]] | None = None,
        repeats: dict[date, Repeat] | None = None,
        repair: bool = True,
        midnight: bool = False,
    ) -> Any:
        """One symbol's daily chart as the library reads it; of one it repairs, every payout the
        source lists stands but one told twice, which goes into `repeats` by the one it repeats.

        Raises:
            ProviderFetchError: The source says itself that it has none, or its answer has no
                rows, which says nothing of the symbol.
        """
        absent: set[str] = set()
        lost: list[Exception] = []
        listed = Listed()
        with self._ticker(
            yf,
            symbol,
            provisional,
            quotes,
            last_quoted=end if midnight else None,
            absent=absent,
            lost=lost,
            listed=listed,
        ) as ticker:
            try:
                frame = ticker.history(
                    start=start.isoformat(),
                    end=(end + timedelta(days=1)).isoformat(),
                    auto_adjust=False,
                    actions=True,
                    repair=repair,
                    raise_errors=True,
                )
            except Exception as error:
                if not absent:
                    if lost and _names_none(error):
                        raise lost[-1] from error  # its "no such symbol" of a request that failed
                    raise
                failed = _error(error)
                raise ProviderFetchError(
                    failed.code, str(failed), retryable=False, answer=NO_SUCH
                ) from error
        if absent and frame.empty:
            raise no_such_symbol(symbol)
        if repair and listed.paid and not frame.empty:
            frame, told_again = as_listed(frame, listed)
            if repeats is not None:
                repeats |= told_again
        return frame

    @spanned("network", "yfinance_daily")
    def fetch_daily(
        self, symbols: Sequence[str], *, start: date, end: date
    ) -> Mapping[str, Sequence[Mapping[str, object]]]:
        """Fetch split-repaired daily history for each requested symbol.

        Raises:
            ValueError: The requested date range is reversed.
            ProviderFetchError: A provider response is missing or invalid.

        """
        if start > end:
            raise ValueError("daily provider range start is after end")
        yf = self._module()
        payload: dict[str, Sequence[Mapping[str, object]]] = {}
        for symbol in symbols:
            try:
                frame = self._daily_history(yf, symbol, start, end)
            except ProviderFetchError:
                raise
            except Exception as exc:
                raise _error(exc) from exc
            if frame.empty:
                raise ProviderFetchError(
                    "data.empty_payload",
                    f"yfinance returned no daily rows for {symbol}",
                    retryable=True,
                    answer=INCOMPLETE,
                )
            payload[symbol] = self._checked_daily_rows(
                _HistoryColumns.read(frame, _DAILY_COLUMNS), symbol=symbol, start=start, end=end
            )
        return payload

    @spanned("network", "yfinance_hydration")
    def fetch_hydration(
        self,
        *,
        listing_id: str,
        provider_symbol: str,
        start: date,
        end: date,
        repair: bool = True,
    ) -> HydrationEvidence:
        """Fetch raw, actions, and adjusted-close diagnostics from one chart response, as the
        library repairs it or, without `repair`, as the source answers it."""
        if start > end:
            raise ValueError("hydration provider range start is after end")
        yf = self._module()
        provisional: list[date] = []
        quotes: set[tuple[str | None, str | None, str | None]] = set()
        repeats: dict[date, Repeat] = {}
        market = asked_market(provider_symbol)
        midnight = market is not None and market.day_ends == "midnight"
        repair = repair and not midnight
        try:
            frame = self._daily_history(
                yf,
                provider_symbol,
                start,
                end,
                provisional,
                quotes=quotes,
                repeats=repeats,
                repair=repair,
                midnight=midnight,
            )
        except ProviderFetchError:
            raise
        except Exception as exc:
            raise _error(exc) from exc
        if frame.empty:
            raise ProviderFetchError(
                "data.empty_payload",
                f"yfinance returned no hydration rows for {provider_symbol}",
                retryable=True,
                answer=INCOMPLETE,
            )
        if "Adj Close" not in frame:
            raise ProviderFetchError(
                "data.adjusted_close_unavailable",
                f"yfinance returned no adjusted-close history for {provider_symbol}",
                retryable=True,
                answer=INCOMPLETE,
            )
        columns = _HistoryColumns.read(frame, (*_DAILY_COLUMNS, "Adj Close", "Repaired?"))
        # A quote below nought is one its reader leaves out, with its day (`asked_names`).
        daily_rows = self._checked_daily_rows(
            columns, symbol=provider_symbol, start=start, end=end, judged=not midnight
        )
        unit, instrument, zone = next(iter(quotes)) if len(quotes) == 1 else (None, None, None)
        return HydrationEvidence(
            daily_rows=daily_rows,
            actions=self._actions_from_columns(
                columns,
                listing_id=listing_id,
                provider_symbol=provider_symbol,
                start=start,
                end=end,
                repeats=repeats,
            ),
            adjusted_closes=self._adjusted_closes_from_columns(
                columns,
                listing_id=listing_id,
                provider_symbol=provider_symbol,
                start=start,
                end=end,
                judged=not midnight,
            ),
            repaired_sessions=self._repaired_sessions_from_columns(
                columns,
                start=start,
                end=end,
            ),
            provider_policy_hash=_POLICY_HASHES[repair],
            provisional_sessions=tuple(sorted(set(provisional))),
            quote_unit=unit,
            instrument_type=instrument,
            quote_zone=zone,
        )

    @spanned("network", "yfinance_adjusted_closes")
    def fetch_adjusted_close_history(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> Sequence[ProviderAdjustedClosePoint]:
        """Fetch the provider's full adjusted-close view for one audit only.

        The returned series is intentionally not staged into canonical bars:
        Yahoo can recalculate its entire historical adjustment view after a
        later dividend or correction.
        """
        if start > end:
            raise ValueError("adjusted-close provider range start is after end")
        yf = self._module()
        try:
            frame = self._daily_history(yf, provider_symbol, start, end)
        except ProviderFetchError:
            raise
        except Exception as exc:
            raise _error(exc) from exc
        if frame.empty or "Adj Close" not in frame:
            raise ProviderFetchError(
                "data.adjusted_close_unavailable",
                f"yfinance returned no adjusted-close history for {provider_symbol}",
                retryable=True,
                answer=INCOMPLETE,
            )
        return self._adjusted_closes_from_columns(
            _HistoryColumns.read(frame, ("Adj Close",)),
            listing_id=listing_id,
            provider_symbol=provider_symbol,
            start=start,
            end=end,
        )

    def _adjusted_closes_from_columns(
        self,
        columns: _HistoryColumns,
        *,
        listing_id: str,
        provider_symbol: str,
        start: date,
        end: date,
        judged: bool = True,
    ) -> tuple[ProviderAdjustedClosePoint, ...]:
        points: list[ProviderAdjustedClosePoint] = []
        adjusted, _ = columns.numbers("Adj Close")
        for session_date, adjusted_close in zip(columns.dates, adjusted, strict=True):
            if not start <= session_date <= end:
                continue
            if adjusted_close is None or adjusted_close <= 0:
                if not judged:
                    continue
                raise ProviderFetchError(
                    "data.invalid_adjusted_close_payload",
                    "yfinance returned an invalid adjusted close for "
                    f"{provider_symbol} on {session_date.isoformat()}",
                    retryable=True,
                    answer=REFUSED,
                )
            points.append(
                ProviderAdjustedClosePoint(
                    listing_id=listing_id,
                    provider=self.name,
                    session_date=session_date,
                    adjusted_close=adjusted_close,
                )
            )
        return tuple(points)

    @spanned("network", "yfinance_actions")
    def fetch_action_history(
        self, *, listing_id: str, provider_symbol: str, start: date, end: date
    ) -> Sequence[CorporateActionEvent]:
        """Fetch corporate actions for one listing in the bounded date range.

        Raises:
            ValueError: The requested date range is reversed.
            ProviderFetchError: The provider request fails.

        """
        if start > end:
            raise ValueError("action provider range start is after end")
        yf = self._module()
        try:
            with self._ticker(yf, provider_symbol) as ticker:
                frame = ticker.actions
        except ProviderFetchError:
            raise
        except Exception as exc:
            raise _error(exc) from exc
        if frame is None or frame.empty:
            return ()
        frame, repeats = each_once(frame)
        return self._actions_from_columns(
            _HistoryColumns.read(frame, _ACTION_COLUMNS),
            listing_id=listing_id,
            provider_symbol=provider_symbol,
            start=start,
            end=end,
            repeats=repeats,
        )

    def _checked_daily_rows(
        self,
        columns: _HistoryColumns,
        *,
        symbol: str,
        start: date,
        end: date,
        judged: bool = True,
    ) -> tuple[Mapping[str, object], ...]:
        """The window's daily rows, each value converted once. Where they are `judged` they are
        refused while a split-sized open discontinuity remains: the columnar check reads the same
        converted columns, and only a history it does not accept goes through the row check for
        its refusal."""
        dates = columns.dates
        kept = [index for index, session_date in enumerate(dates) if start <= session_date <= end]
        (
            (opens, open_array),
            (high, _),
            (low, _),
            (close, _),
            (volume, _),
            (splits, split_array),
            (dividends, dividend_array),
            (gains, gain_array),
        ) = (columns.numbers(name) for name in _DAILY_COLUMNS)
        rows = tuple(
            {
                "session_date": dates[index].isoformat(),
                "open": opens[index],
                "high": high[index],
                "low": low[index],
                "close": close[index],
                "volume": volume[index],
                "split_ratio": splits[index],
                "cash_dividend": dividends[index],
                "capital_gain": gains[index],
            }
            for index in kept
        )
        window = np.asarray(kept, np.intp)
        window_opens = open_array[window]
        cash = np.zeros(len(window), bool)
        for values in (dividend_array[window], gain_array[window]):
            cash |= ~np.isnan(values) & (values != 0.0)
        if judged and not (
            all(dates[prior] < dates[current] for prior, current in pairwise(kept))
            and np.isfinite(window_opens).all()
            and (window_opens > 0.0).all()
            and split_adjusted_history_holds(window_opens, split_array[window], cash)
        ):
            self._validate_price_history(rows, symbol=symbol)
        return rows

    @staticmethod
    def _validate_price_history(rows: Sequence[Mapping[str, object]], *, symbol: str) -> None:
        try:
            validate_split_adjusted_history(rows, symbol=symbol)
        except SplitAdjustedPriceIntegrityError as exc:
            raise ProviderFetchError(exc.code, str(exc), retryable=False, answer=REFUSED) from exc

    @staticmethod
    def _repaired_sessions_from_columns(
        columns: _HistoryColumns,
        *,
        start: date,
        end: date,
    ) -> tuple[date, ...]:
        if "Repaired?" not in columns.values:
            return ()
        return tuple(
            session_date
            for session_date, value in columns.rows("Repaired?")
            if start <= session_date <= end and bool(value)
        )

    def _actions_from_columns(
        self,
        columns: _HistoryColumns,
        *,
        listing_id: str,
        provider_symbol: str,
        start: date,
        end: date,
        repeats: Mapping[date, Repeat] = MappingProxyType({}),
    ) -> tuple[CorporateActionEvent, ...]:
        events: list[CorporateActionEvent] = []
        splits, dividends, gains = (columns.numbers(name)[0] for name in _ACTION_COLUMNS)
        for effective_date, split, dividend, capital_gain in zip(
            columns.dates, splits, dividends, gains, strict=True
        ):
            if not start <= effective_date <= end:
                continue
            if split not in (None, 0.0, 1.0):
                if split <= 0:
                    raise ProviderFetchError(
                        "data.invalid_action_payload",
                        f"yfinance returned an invalid split for {provider_symbol}",
                        retryable=False,
                        answer=REFUSED,
                    )
                events.append(
                    CorporateActionEvent(
                        listing_id,
                        self.name,
                        effective_date,
                        "SPLIT",
                        new_shares_per_old_share=split,
                    )
                )
            if dividend not in (None, 0.0):
                if dividend < 0:
                    raise ProviderFetchError(
                        "data.invalid_action_payload",
                        f"yfinance returned a negative dividend for {provider_symbol}",
                        retryable=False,
                        answer=REFUSED,
                    )
                events.append(
                    CorporateActionEvent(
                        listing_id,
                        self.name,
                        effective_date,
                        "CASH_DIVIDEND",
                        cash_amount=dividend,
                        provenance=naming(repeats.get(effective_date)),
                    )
                )
            if capital_gain not in (None, 0.0):
                if capital_gain < 0:
                    raise ProviderFetchError(
                        "data.invalid_action_payload",
                        f"yfinance returned a negative capital gain for {provider_symbol}",
                        retryable=False,
                        answer=REFUSED,
                    )
                events.append(
                    CorporateActionEvent(
                        listing_id,
                        self.name,
                        effective_date,
                        "CAPITAL_GAIN",
                        cash_amount=capital_gain,
                    )
                )
        return tuple(events)

    @spanned("network", "yfinance_sector")
    def fetch_current_sector(self, *, provider_symbol: str) -> SectorObservation:
        """Read Yahoo's current sector label without calling it GICS or PIT truth."""
        yf = self._module()
        try:
            payload = yf.Ticker(provider_symbol, session=self._session).get_info()
        except Exception as exc:
            raise _error(exc) from exc
        if not isinstance(payload, Mapping):
            raise ProviderFetchError(
                "sector.invalid_payload",
                f"yfinance returned no info object for {provider_symbol}",
                retryable=False,
            )
        sector = payload.get("sector")
        if not isinstance(sector, str) or not sector.strip():
            raise ProviderFetchError(
                "sector.missing_current_sector",
                f"yfinance returned no current sector for {provider_symbol}",
                retryable=False,
            )
        sector_key = payload.get("sectorKey")
        normalized = {
            "sector": sector.strip(),
            "sectorKey": sector_key.strip() if isinstance(sector_key, str) else None,
        }

        return SectorObservation(
            provider=self.name,
            provider_symbol=provider_symbol,
            sector_name=normalized["sector"],
            sector_key=normalized["sectorKey"],
            payload_hash=canonical_hash(normalized),
        )


def market_provider(
    workspace: Path, source: str, provider: MarketDataProvider | None = None
) -> MarketDataProvider:
    """Compose the declared source profile while retaining an explicitly supplied provider."""
    if provider is not None:
        return provider
    return {"yfinance": YFinanceMarketDataProvider}[source](workspace / "yfinance-cache")
