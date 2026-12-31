"""A chunk's quality verdicts and its refused audit publish, decided over in-memory inputs."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

import pyarrow as pa
import pytest

from alphalattice.capabilities.data.calendar import calendar_schedule_schema
from alphalattice.capabilities.data.errors import DataError, DataQualityError
from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
    publish_in_halves,
    quality_verdicts,
)
from alphalattice.foundation.market_data_ops.storage import listing_terms
from alphalattice.markets import market
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/runtime/universe_onboarding.py"
OBSERVED_AT = datetime(2026, 8, 2, tzinfo=UTC)
HISTORY_START = date(2016, 7, 29)
AS_OF = date(2026, 7, 31)


def _sessions() -> list[date]:
    days = (AS_OF - HISTORY_START).days + 1
    return [
        day
        for day in (HISTORY_START + timedelta(days=offset) for offset in range(days))
        if day.weekday() < 5
    ]


SESSIONS = _sessions()


def _schedule() -> pa.Table:
    closes = [datetime(d.year, d.month, d.day, 21, tzinfo=UTC) for d in SESSIONS]
    return pa.Table.from_pydict(
        {
            "calendar_id": ["XNYS"] * len(SESSIONS),
            "session_date": SESSIONS,
            "session_open_timestamp": [close - timedelta(hours=6, minutes=30) for close in closes],
            "session_close_timestamp": closes,
        },
        schema=calendar_schedule_schema(),
    )


def _rows(listing: str, days: list[date], *, close: float = 100.0) -> dict[str, list[object]]:
    return {
        "listing_id": [listing] * len(days),
        "session_date": days,
        "open": [100.0] * len(days),
        "high": [101.0] * len(days),
        "low": [99.0] * len(days),
        "close": [close] * len(days),
        "volume": [1_000] * len(days),
    }


def _table(parts: list[dict[str, list[object]]]) -> pa.Table:
    schema = pa.schema(
        [
            ("listing_id", pa.string()),
            ("session_date", pa.date32()),
            ("open", pa.float64()),
            ("high", pa.float64()),
            ("low", pa.float64()),
            ("close", pa.float64()),
            ("volume", pa.int64()),
        ]
    )
    columns = {name: [value for part in parts for value in part[name]] for name in schema.names}
    return pa.Table.from_pydict(columns, schema=schema)


FORMS = {
    "WHOLE": SESSIONS,
    "EMPTY": [],
    "SHORT": SESSIONS[-1260:],
    "WKND": [*SESSIONS, date(2026, 7, 25)],
    "DUP": [*SESSIONS[:500], SESSIONS[500], *SESSIONS[500:]],
    "GAP": [*SESSIONS[:1000], *SESSIONS[1060:]],
    "BEFORE": [date(2016, 7, 1), *SESSIONS],
}


def _verdicts(names: list[str], **kwargs: object) -> list[object]:
    return quality_verdicts(
        [(name, name, "XNYS") for name in names],
        _table([_rows(name, FORMS[name]) for name in names]),
        {"XNYS": _schedule()},
        history_start=HISTORY_START,
        observed_at=OBSERVED_AT,
        provider="yfinance",
        **kwargs,
    )


@pytest.mark.proves("market_data_ops.a_chunk_gives_each_unit_its_own_quality_verdict")
def test_a_chunk_gives_each_form_the_verdict_it_gets_alone() -> None:
    """Each row form's verdict in one chunk is the verdict it gets alone; only rows that pass
    the history and session prechecks reach the daily table's value checks."""
    names = list(FORMS)
    together = _verdicts(names)
    assert together == [_verdicts([name])[0] for name in names]
    verdicts = dict(zip(names, together, strict=True))
    assert verdicts["WHOLE"].eligible and verdicts["WHOLE"].diagnosed
    assert verdicts["BEFORE"] == verdicts["WHOLE"]
    for name in ("EMPTY", "SHORT"):
        assert verdicts[name].reasons == ("insufficient_research_history",)
    assert verdicts["WKND"].reasons == ("provider_returned_non_session_dates",)
    assert verdicts["DUP"].reasons == ("duplicate_rows:1", "non_monotonic_rows:1")
    assert verdicts["GAP"].reasons == (
        "missing_ratio_exceeds_0.02:60/2609",
        "maximum_consecutive_gap_exceeds_20:60",
    )

    drifted = _table([_rows("WHOLE", SESSIONS), _rows("DRIFT", SESSIONS, close=float("nan"))])
    with pytest.raises(DataQualityError) as refused:
        quality_verdicts(
            [("WHOLE", "WHOLE", "XNYS"), ("DRIFT", "DRIFT", "XNYS")],
            drifted,
            {"XNYS": _schedule()},
            history_start=HISTORY_START,
            observed_at=OBSERVED_AT,
            provider="yfinance",
        )
    assert refused.value.failure.code == "data.provider_schema_drift"
    short_drift = _table([_rows("SHORT", SESSIONS[-1260:], close=float("nan"))])
    assert quality_verdicts(
        [("SHORT", "SHORT", "XNYS")],
        short_drift,
        {"XNYS": _schedule()},
        history_start=HISTORY_START,
        observed_at=OBSERVED_AT,
        provider="yfinance",
    )[0].reasons == ("insufficient_research_history",)


@pytest.mark.proves("market_data_ops.a_young_company_is_judged_from_its_first_session")
def test_a_young_company_is_judged_from_its_first_session() -> None:
    """With enough sessions of its own it passes, one short of them it does not, and what is
    missing among its own days is still missing."""
    young, gapped = SESSIONS[-1260:], [*SESSIONS[-1260:-600], *SESSIONS[-540:]]

    def judged(days: list[date], enough: int) -> tuple[bool, tuple[str, ...]]:
        [verdict] = quality_verdicts(
            [("YOUNG", "YOUNG", "XNYS")],
            _table([_rows("YOUNG", days)]),
            {"XNYS": _schedule()},
            history_start=HISTORY_START,
            observed_at=OBSERVED_AT,
            provider="yfinance",
            enough=enough,
        )
        return verdict.eligible, verdict.reasons

    assert judged(young, enough=1260) == (True, ())
    assert judged(young, enough=1261) == (False, ("insufficient_research_history",))
    assert judged(gapped, enough=1200) == (
        False,
        ("missing_ratio_exceeds_0.02:60/1260", "maximum_consecutive_gap_exceeds_20:60"),
    )


@pytest.mark.proves("market_data_ops.a_refused_audit_group_is_retried_by_halves")
@pytest.mark.parametrize(
    ("refused", "located"),
    [
        pytest.param((), False, id="none"),
        pytest.param((7,), False, id="one"),
        pytest.param((3, 19), False, id="two"),
        pytest.param((0, 24), False, id="ends"),
        pytest.param((7,), True, id="known-unit"),
    ],
)
def test_a_refused_group_publishes_its_halves_apart(
    refused: tuple[int, ...], located: bool
) -> None:
    """Each unit publishes once and a located refusal needs no further group attempts."""
    attempted: list[list[int]] = []
    published: list[list[int]] = []
    alone: list[int] = []

    def publish(group: Sequence[int]) -> None:
        attempted.append(list(group))
        if any(unit in refused for unit in group):
            raise ValueError("refused")
        published.append(list(group))

    def refused_index(group: Sequence[int], _error: ValueError) -> int | None:
        return group.index(refused[0]) if located else None

    def single(unit: int) -> bool:
        alone.append(unit)
        return unit not in refused

    units = list(range(25))
    kept = [unit for unit in units if unit not in refused]
    assert publish_in_halves(units, publish, single, refused_index=refused_index) == kept
    assert set(refused) <= set(alone)
    once = [unit for group in published for unit in group] + [u for u in alone if u not in refused]
    assert sorted(once) == kept
    if not refused:
        assert (published, alone) == ([units], [])
    if located:
        assert attempted == [units, units[:6], units[9:12], units[12:]]
        assert alone == [6, 7, 8]
    assert len(alone) <= 3 * len(refused)
    assert publish_in_halves([], publish, single) == []


@pytest.mark.proves("market_data_ops.listing_workbook_fallback_is_dated")
def test_listing_terms_reuse_is_scoped_to_the_session_and_allowed_age(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One held workbook covers its own session, and an unavailable one has a dated fallback."""
    recorded = date(2024, 9, 5)
    observed = datetime(2024, 9, 9, 10, tzinfo=UTC)
    row = listing_terms.HeldListingTerms(
        100, True, recorded, recorded, fixture_digest("read workbook"), recorded
    )
    known = {"0700.HK": (row,)}
    reads: list[str] = []

    def unavailable(address: str) -> bytes:
        reads.append(address)
        raise OSError("workbook unavailable")

    def held_terms(_listings, _cutoff):
        return known

    monkeypatch.setattr(listing_terms.history, "store", object)
    monkeypatch.setattr(listing_terms, "listing_terms_history", held_terms)
    venue = market("XHKG")
    listed = {"0700.HK": "owned-listing"}

    assert (
        listing_terms.refresh_listing_terms(
            "fixture", venue, listed, session=recorded, observed_at=observed, read=unavailable
        )
        is None
    )
    assert reads == []
    assert (
        listing_terms.refresh_listing_terms(
            "fixture",
            venue,
            listed,
            session=observed.date(),
            observed_at=observed,
            read=unavailable,
        )
        == recorded
    )
    assert reads == [venue.listing_terms]

    expired = observed + timedelta(days=31)
    with pytest.raises(DataError) as stale:
        listing_terms.refresh_listing_terms(
            "fixture", venue, listed, session=expired.date(), observed_at=expired, read=unavailable
        )
    assert stale.value.failure.code == "strategy_judge.listing_terms_stale"
    known.clear()
    with pytest.raises(DataError) as missing:
        listing_terms.refresh_listing_terms(
            "fixture",
            venue,
            listed,
            session=observed.date(),
            observed_at=observed,
            read=unavailable,
        )
    assert missing.value.failure.code == "strategy_judge.listing_terms_missing"
