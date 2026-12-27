"""Which sessions a filed fund position needs a price for, and whether a price series is its own."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.sources.filings import (
    FundFiling,
)

_RELATIVE_PRICE_TOLERANCE = Decimal("0.001")
_ABSOLUTE_PRICE_TOLERANCE_USD = Decimal("0.01")


class FilingPriceStatus(StrEnum):
    """What a filing's own value per share says of a series, or why a session has no price."""

    VERIFIED = "verified"
    NO_VERIFIED_LISTING = "no verified listing for this date"
    PRICE_DIFFERS = "the served price differs from the filed one"
    NO_ACTION_DATA = "no action data"
    BEFORE_FIRST_PRICE = "before the first price"
    NOT_SERVED = "not served"
    NOT_HELD = "not held by the workspace"
    NOT_ACQUIRED = "not acquired"
    ANOTHER_BASIS = "a split is not settled yet"


@dataclass(frozen=True)
class FiledPositionPrice:
    """The value and the number of shares a filing reports for one security."""

    accession: str
    isin: str
    report_session: date
    shares: Decimal | None
    value_usd: Decimal | None

    @classmethod
    def from_source(
        cls, accession: str, report_session: date, source: Mapping[str, str]
    ) -> FiledPositionPrice:
        """Read the filed fields, a blank or unreadable number as none."""
        return cls(
            accession,
            source.get("isin", "").strip(),
            report_session,
            _positive_decimal(source.get("filed_shares")),
            _positive_decimal(source.get("filed_value_usd")),
        )

    def close(self) -> Decimal | None:
        """The filed USD value of one share, where the filing names the security and both."""
        if not self.isin or self.shares is None or self.value_usd is None:
            return None
        return self.value_usd / self.shares


@dataclass(frozen=True)
class FilingPriceCheck:
    """A filing's value per share beside a series' close of that session, on one basis."""

    session: date
    filed_close_usd: Decimal | None
    served_close_usd: Decimal | None
    status: FilingPriceStatus


@dataclass(frozen=True)
class FilingPriceNeed:
    """One filed position and the sessions for which its filing is the list."""

    source_key: str
    issuer: str
    tickers: tuple[str, ...]
    position: FiledPositionPrice
    sessions: tuple[date, ...]

    @property
    def unit(self) -> str:
        """The security every filing of it shares, or the position alone where none is named."""
        return self.position.isin or f"{self.position.accession}/{self.source_key}"


@dataclass(frozen=True)
class FilingPriceCoverage:
    """One filed position's check, and each of its sessions without a price with the reason."""

    need: FilingPriceNeed
    check: FilingPriceCheck
    missing: Mapping[date, FilingPriceStatus]

    @property
    def covered(self) -> tuple[date, ...]:
        """The member sessions the verified series prices."""
        return tuple(session for session in self.need.sessions if session not in self.missing)


def filing_price_needs(
    filings: Sequence[tuple[date, FundFiling]],
    exchange_sessions: Sequence[date],
    start: date,
    through: date,
) -> tuple[FilingPriceNeed, ...]:
    """What a list needs from `start` to `through`, the latest filing first.

    A filing, given with its public session, is the list from then to the next one's; its identity
    is checked at its report session. One superseded on its own public session keeps its check,
    with no session. The exchange's sessions reach from the first report day to `through`.
    """
    if start > through:
        raise ValueError("The requested filing price period is reversed.")
    effective = [(session, filing) for session, filing in filings if session <= through]
    if not effective:
        return ()
    needs = []
    limit = through + timedelta(days=1)
    for public_session, filing in reversed(effective):
        if limit <= start:
            break
        first_session = max(start, public_session)
        sessions = tuple(day for day in exchange_sessions if first_session <= day < limit)
        report_session = exchange_sessions[bisect_right(exchange_sessions, filing.report_day) - 1]
        for member in filing.members:
            named = (member.source.get("as_filed_ticker"), member.source.get("ticker"))
            needs.append(
                FilingPriceNeed(
                    source_key=member.source_key,
                    issuer=member.source.get("issuer", ""),
                    tickers=tuple(dict.fromkeys(ticker for ticker in named if ticker)),
                    position=FiledPositionPrice.from_source(
                        filing.accession, report_session, member.source
                    ),
                    sessions=sessions,
                )
            )
        limit = public_session
    return tuple(needs)


def compare_filed_prices(
    positions: Iterable[FiledPositionPrice],
    split_adjusted_closes: Mapping[date, float],
    actions: Iterable[CorporateActionEvent] | None,
) -> tuple[FilingPriceCheck, ...]:
    """Check each position against one USD series, its later splits undone.

    `actions` is None where the series' actions are not known through its own price basis; an
    empty sequence says that no split moves it.
    """
    ratios: dict[date, Decimal | None] | None = None if actions is None else {}
    for action in actions or ():
        if ratios is None or action.action_kind != "SPLIT":
            continue
        ratio = _positive_decimal(action.new_shares_per_old_share)
        day = action.effective_date
        ratios[day] = ratio if ratios.get(day, ratio) == ratio else None
    checks = []
    for position in positions:
        filed, day = position.close(), position.report_session
        served = _positive_decimal(split_adjusted_closes.get(day))
        if filed is None or served is None:
            checks.append(FilingPriceCheck(day, filed, None, FilingPriceStatus.NO_VERIFIED_LISTING))
            continue
        comparable = _close_before_later_splits(served, day, ratios)
        if comparable is None:
            status = FilingPriceStatus.NO_ACTION_DATA
        elif abs(comparable - filed) <= max(
            _ABSOLUTE_PRICE_TOLERANCE_USD, filed * _RELATIVE_PRICE_TOLERANCE
        ):
            status = FilingPriceStatus.VERIFIED
        else:
            status = FilingPriceStatus.PRICE_DIFFERS
        checks.append(FilingPriceCheck(day, filed, comparable, status))
    return tuple(checks)


def filing_price_coverage(
    needs: Sequence[FilingPriceNeed],
    split_adjusted_closes: Mapping[date, float],
    actions: Iterable[CorporateActionEvent] | None,
    *,
    absent: FilingPriceStatus = FilingPriceStatus.NOT_SERVED,
) -> tuple[FilingPriceCoverage, ...]:
    """Account for every member session of one security against one series, `needs` latest first.

    A filing that the series fails cuts the stay before it at that filing's report session, so a
    ticker given to another company brings no price. `absent` names a session without a close: a
    download says apart those before its first, which a workspace's own window cannot.
    """
    checks = compare_filed_prices((need.position for need in needs), split_adjusted_closes, actions)
    if not any(check.status == FilingPriceStatus.VERIFIED for check in checks):
        return tuple(
            FilingPriceCoverage(need, check, dict.fromkeys(need.sessions, _unverified(check)))
            for need, check in zip(needs, checks, strict=True)
        )
    priced = {day for day, close in split_adjusted_closes.items() if close > 0}
    first = min(priced)
    early = absent
    if absent == FilingPriceStatus.NOT_SERVED:
        early = FilingPriceStatus.BEFORE_FIRST_PRICE
    covered = []
    later: FilingPriceCheck | None = None
    for need, check in zip(needs, checks, strict=True):
        missing: dict[date, FilingPriceStatus] = {}
        for session in need.sessions:
            if check.status != FilingPriceStatus.VERIFIED:
                missing[session] = check.status
            elif later is not None and session >= later.session:
                missing[session] = later.status
            elif session < first:
                missing[session] = early
            elif session not in priced:
                missing[session] = absent
        covered.append(FilingPriceCoverage(need, check, missing))
        later = check if check.status != FilingPriceStatus.VERIFIED else None
    return tuple(covered)


def _unverified(check: FilingPriceCheck) -> FilingPriceStatus:
    known = check.status == FilingPriceStatus.NO_ACTION_DATA
    return check.status if known else FilingPriceStatus.NO_VERIFIED_LISTING


def _positive_decimal(value: str | float | None) -> Decimal | None:
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() and number > 0 else None


def _close_before_later_splits(
    close: Decimal, session: date, splits: Mapping[date, Decimal | None] | None
) -> Decimal | None:
    if splits is None:
        return None
    for day, ratio in splits.items():
        if day <= session:
            continue
        if ratio is None:
            return None
        close *= ratio
    return close
