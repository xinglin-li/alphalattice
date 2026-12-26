"""Pytest entry point for the runnable Local-first market-data operations case."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import numpy as np
import pyarrow as pa
import pytest

from alphalattice.foundation.market_data_ops.publication import projection, session_marks
from alphalattice.foundation.market_data_ops.publication.projection import (
    FeatureAdmissionBlocked,
    project_as_traded_series,
    project_research_columns,
)
from alphalattice.foundation.market_data_ops.runtime.diagnostics import (
    evaluate_universe_spy_divergence,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    CorporateActionEvent,
    RawDailyBar,
)
from alphalattice.foundation.market_data_ops.sources.price_integrity import (
    REFUSED_ROW_CODES,
    KnownCorporateActionExpectation,
    build_trading_session_authority,
    evaluate_price_action_integrity_sentinels,
    refused_rows_signature,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import raw_bar_columns
from tests._support.identity_fixtures import fixture_digest


def _bar(session: date, *, close: float = 100.0) -> RawDailyBar:
    return RawDailyBar(
        listing_id="listing-aapl",
        provider="fixture",
        session_date=session,
        open=close,
        high=close * 1.01,
        low=close * 0.99,
        close=close,
        volume=1_000_000,
    )


@pytest.mark.proves("market_data_ops.projection_preserves_action_order_and_cash_refusals")
def test_projection_columns_keep_the_original_action_order_and_cash_refusals() -> None:
    sessions = tuple(date(2026, 1, day) for day in (2, 5, 6, 7))
    bars = raw_bar_columns(tuple(_bar(day) for day in sessions))
    actions = tuple(
        CorporateActionEvent(
            "listing-aapl", "fixture", day, "SPLIT", new_shares_per_old_share=ratio
        )
        for day, ratio in zip(sessions[1:], (0.1, 0.2, 0.3), strict=True)
    )
    traded = project_as_traded_series(bars, actions, daily_price_basis="split_adjusted")
    after = (0.1 * 0.2) * 0.3
    assert traded[0].open_as_traded == 100.0 * after
    assert traded[0].volume_as_traded == 1_000_000 / after
    assert traded[-1].price_adjustment_index == after
    assert traded[-1].share_count_index == after
    research = project_research_columns(bars, actions)
    assert research is not None
    assert research.open_split_adjusted[0] == 100.0 / ((0.3 * 0.2) * 0.1)
    third = 100.0 / 0.3
    second = third / 0.2
    assert research.total_return.tolist() == [second / 0.1, second, third, 100.0]
    assert research.close_split_adjusted[-1] == 100.0
    dividend = CorporateActionEvent(
        "listing-aapl", "fixture", sessions[1], "CASH_DIVIDEND", cash_amount=0.25
    )
    with pytest.raises(FeatureAdmissionBlocked, match="split and cash dividend") as refused:
        project_research_columns(bars, (*actions, dividend))
    assert refused.value.code == "AMBIGUOUS_SAME_DAY_ACTIONS"


@pytest.mark.proves("market_data_ops.market_marks_publish_without_bar_objects")
def test_market_mark_publication_materializes_no_projected_bar_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The submitted marks use the last provider for a session and stay in columns."""
    listing = "listing-aapl"
    first, second = date(2026, 1, 2), date(2026, 1, 5)
    bars = raw_bar_columns(
        (
            RawDailyBar(listing, "yfinance", first, 100.0, 111.0, 98.0, 110.0, 11_000),
            RawDailyBar(listing, "second-provider", first, 80.0, 101.0, 78.0, 100.0, 11_000),
            RawDailyBar(listing, "yfinance", second, 110.0, 113.0, 109.0, 110.0, 12_000),
        )
    )
    market = SimpleNamespace(
        raw_bar_tables=lambda *_args, **_kwargs: {listing: bars},
        actions_by_listing=lambda *_args: {listing: ()},
    )
    submitted: list[pa.Table] = []
    content_hash = fixture_digest("marks")

    def capture(table: pa.Table) -> session_marks.SessionMarkChunk:
        submitted.append(table)
        return session_marks.SessionMarkChunk(
            first_session=first,
            last_session=second,
            session_count=2,
            listing_count=1,
            row_count=table.num_rows,
            content_hash=content_hash,
            metadata_hash=fixture_digest("metadata"),
            uri=session_marks.SessionMarkArtifactStore.chunk_uri(content_hash),
        )

    def projected_row(*_args, **_kwargs) -> None:
        pytest.fail("the mark publisher materialized a projected bar")

    monkeypatch.setattr(projection, "ProjectedBar", projected_row)
    manifests = []
    session_marks.publish_market_session_marks(
        market=market,
        store=SimpleNamespace(publish_chunk=capture, publish_manifest=manifests.append),
        manifest=SimpleNamespace(
            profile=SimpleNamespace(daily_price_basis="unadjusted", market_profile_id="fixture"),
            revision_sha256="a" * 64,
        ),
        listing_ids=(listing,),
        sessions=(first, second),
        source_watermark_hash=fixture_digest("source"),
        corporate_action_identity="actions",
        availability=SimpleNamespace(policy_id="close", policy_hash=fixture_digest("close")),
    )
    (published,) = submitted
    assert published["open_split_adjusted"].to_pylist() == [80.0, 110.0]
    assert published["close_split_adjusted"].to_pylist() == [100.0, 110.0]
    assert published["intraday_simple_return"].to_pylist() == [0.25, 0.0]
    assert set(published["action_set_hash"].to_pylist()) == {projection.action_set_hash(())}
    assert [surface.chunks[0].content_hash for surface in manifests] == [content_hash]


@pytest.mark.proves("market_data_ops.a_refused_row_is_named_by_itself_alone")
def test_a_refused_row_reads_the_same_on_a_later_day_and_not_once_it_changes() -> None:
    """A real special dividend of 2007, $13.50 on a close near $30, is refused every day it is in
    the window, and its signature names the row alone: not the day, the rest of the window nor the
    day's volume. A corrected amount or price, or a second such row, is another question."""
    paid = date(2007, 5, 7)
    days = (date(2007, 5, 4), paid, date(2007, 5, 8), date(2007, 5, 9))

    def signature(amount: float = 13.5, *, through: int = 1, close: float = 30.0, more=(), **row):
        bars = tuple(
            replace(_bar(day), close=close, open=close, high=close, low=close, **row)
            for day in days[: through + 1]
        )
        actions = tuple(
            CorporateActionEvent("listing-aapl", "fixture", day, "CASH_DIVIDEND", cash_amount=cash)
            for day, cash in ((paid, amount), *more)
        )
        report = evaluate_price_action_integrity_sentinels(
            bars=bars,
            actions=actions,
            provider="fixture",
            as_of=days[through],
            trading_sessions=None,
        )
        assert report.refusal_code in REFUSED_ROW_CODES
        return refused_rows_signature(report, bars, actions)

    first = signature()
    assert (
        first
        == signature(through=3)
        == signature(volume=7)
        == signature(through=3, more=((days[2], 0.1),))
    )
    others = [
        signature(13.4),
        signature(close=30.1),
        signature(through=3, more=((days[3], 12.0),)),
    ]
    assert len({first, *others}) == 4


def test_price_action_sentinels_anchor_known_events_and_quarantine_extremes() -> None:
    """Price action sentinels anchor known events and quarantine extremes."""

    split_session = date(2020, 8, 31)
    dividend_session = date(2020, 8, 7)
    sessions = (
        dividend_session,
        date(2020, 8, 10),
        split_session,
        date(2020, 9, 1),
    )
    bars = tuple(_bar(session) for session in sessions)
    actions = (
        CorporateActionEvent(
            "listing-aapl", "fixture", split_session, "SPLIT", new_shares_per_old_share=4.0
        ),
        CorporateActionEvent(
            "listing-aapl", "fixture", dividend_session, "CASH_DIVIDEND", cash_amount=0.205
        ),
    )
    goldens = (
        KnownCorporateActionExpectation("listing-aapl", split_session, "SPLIT", 4.0),
        KnownCorporateActionExpectation("listing-aapl", dividend_session, "CASH_DIVIDEND", 0.205),
    )

    anchored = evaluate_price_action_integrity_sentinels(
        bars=bars,
        actions=actions,
        provider="fixture",
        as_of=date(2020, 9, 2),
        trading_sessions=build_trading_session_authority(
            calendar_ids=("XNAS", "XNYS"), sessions=sessions
        ),
        known_actions=goldens,
    )
    assert anchored.disposition == "ANCHORED"
    assert anchored.findings == ()
    replay = evaluate_price_action_integrity_sentinels(
        bars=bars,
        actions=actions,
        provider="fixture",
        as_of=date(2020, 9, 2),
        trading_sessions=build_trading_session_authority(
            calendar_ids=("XNAS", "XNYS"), sessions=sessions
        ),
        known_actions=goldens,
    )
    assert replay.report_hash == anchored.report_hash

    missing = evaluate_price_action_integrity_sentinels(
        bars=bars,
        actions=actions[1:],
        provider="fixture",
        as_of=date(2020, 9, 2),
        trading_sessions=build_trading_session_authority(
            calendar_ids=("XNAS", "XNYS"), sessions=sessions
        ),
        known_actions=goldens,
    )
    assert missing.disposition == "QUARANTINE_REVIEW_REQUIRED"
    assert {item.code for item in missing.findings} == {"data.sentinel.golden_action_missing"}

    distorted = evaluate_price_action_integrity_sentinels(
        bars=bars,
        actions=(
            CorporateActionEvent(
                "listing-aapl", "fixture", split_session, "SPLIT", new_shares_per_old_share=2.0
            ),
            actions[1],
        ),
        provider="fixture",
        as_of=date(2020, 9, 2),
        trading_sessions=build_trading_session_authority(
            calendar_ids=("XNAS", "XNYS"), sessions=sessions
        ),
        known_actions=goldens,
    )
    assert {item.code for item in distorted.findings} == {"data.sentinel.golden_action_mismatch"}

    extreme = evaluate_price_action_integrity_sentinels(
        bars=bars,
        actions=(
            actions[0],
            CorporateActionEvent(
                "listing-aapl", "fixture", dividend_session, "CASH_DIVIDEND", cash_amount=30.0
            ),
        ),
        provider="fixture",
        as_of=date(2020, 9, 2),
        trading_sessions=build_trading_session_authority(
            calendar_ids=("XNAS", "XNYS"), sessions=sessions
        ),
        known_actions=(goldens[0],),
    )
    assert {item.code for item in extreme.findings} == {"data.sentinel.extreme_dividend_ratio"}

    off_session = evaluate_price_action_integrity_sentinels(
        bars=(*bars, _bar(date(2020, 8, 8))),
        actions=actions,
        provider="fixture",
        as_of=date(2020, 9, 2),
        trading_sessions=build_trading_session_authority(
            calendar_ids=("XNAS", "XNYS"), sessions=sessions
        ),
        known_actions=goldens,
    )
    assert {item.code for item in off_session.findings} == {"data.sentinel.bar_session_not_trading"}

    degenerate = evaluate_price_action_integrity_sentinels(
        bars=(bars[0],),
        actions=(),
        provider="fixture",
        as_of=dividend_session,
        trading_sessions=build_trading_session_authority(
            calendar_ids=("XNAS", "XNYS"), sessions=(dividend_session,)
        ),
    )
    assert degenerate.disposition == "ANCHORED"


def test_universe_spy_divergence_is_advisory_and_exactly_aligned() -> None:
    """Placebo, breach, and misalignment: the three behaviours the sentinel owns."""

    axis = (date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7))
    same = {session: 0.004 for session in axis}
    placebo = evaluate_universe_spy_divergence(
        universe_returns=same,
        spy_returns=dict(same),
        universe_source_identity="u" * 64,
        spy_source_identity="s" * 64,
    )
    assert placebo.classification == "CONSISTENT"
    assert placebo.attribution == "UNATTRIBUTED"
    assert placebo.flagged_sessions == ()

    breached = evaluate_universe_spy_divergence(
        universe_returns={**same, axis[1]: 0.09},
        spy_returns=dict(same),
        universe_source_identity="u" * 64,
        spy_source_identity="s" * 64,
    )
    assert breached.classification == "IMPLAUSIBLE_DIVERGENCE_REVIEW_REQUIRED"
    assert tuple(item.session_date for item in breached.flagged_sessions) == (axis[1],)
    assert breached.attribution == "UNATTRIBUTED"

    with pytest.raises(ValueError, match="universe_spy_axis_misaligned"):
        evaluate_universe_spy_divergence(
            universe_returns=same,
            spy_returns={session: 0.004 for session in axis[:-1]},
            universe_source_identity="u" * 64,
            spy_source_identity="s" * 64,
        )
    with pytest.raises(ValueError, match="universe_spy_return_non_finite"):
        evaluate_universe_spy_divergence(
            universe_returns={**same, axis[0]: float("nan")},
            spy_returns=dict(same),
            universe_source_identity="u" * 64,
            spy_source_identity="s" * 64,
        )


def test_session_authority_judges_only_the_range_it_covers() -> None:
    """Session authority judges only the range it covers."""

    axis = (date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7))
    authority = build_trading_session_authority(calendar_ids=("XNAS", "XNYS"), sessions=axis)
    assert authority.first_session == axis[0] and authority.last_session == axis[-1]

    clean = evaluate_price_action_integrity_sentinels(
        bars=(_bar(axis[0]), _bar(axis[1])),
        actions=(),
        provider="fixture",
        as_of=date(2026, 1, 8),
        trading_sessions=authority,
    )
    assert clean.disposition == "ANCHORED"
    assert clean.session_authority_hash == authority.authority_hash

    # Before the axis begins: the authority never spoke for this date, so it is
    # silent rather than negative.
    earlier = evaluate_price_action_integrity_sentinels(
        bars=(_bar(date(2026, 1, 2)), _bar(axis[0])),
        actions=(),
        provider="fixture",
        as_of=date(2026, 1, 8),
        trading_sessions=authority,
    )
    assert earlier.disposition == "ANCHORED"

    # Inside the covered range but absent from the axis: a real defect, on both
    # the bar and the corporate action.
    gapped = build_trading_session_authority(
        calendar_ids=("XNAS", "XNYS"), sessions=(axis[0], axis[2])
    )
    breach = evaluate_price_action_integrity_sentinels(
        bars=(_bar(axis[0]), _bar(axis[1])),
        actions=(
            CorporateActionEvent(
                "listing-aapl", "fixture", axis[1], "CASH_DIVIDEND", cash_amount=0.2
            ),
        ),
        provider="fixture",
        as_of=date(2026, 1, 8),
        trading_sessions=gapped,
    )
    assert breach.disposition == "QUARANTINE_REVIEW_REQUIRED"
    assert {item.code for item in breach.findings} == {
        "data.sentinel.bar_session_not_trading",
        "data.sentinel.action_session_not_trading",
    }


@pytest.mark.proves("market_data_ops.adjusted_closes_follow_the_stored_rows")
def test_adjusted_closes_follow_the_stored_closes_and_dividends() -> None:
    """An adjusted return is the close over the previous close less its dividend, exactly zero on
    a flat day, and a later session without a dividend leaves every earlier value as it was."""
    days = np.array(["2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07"], "datetime64[D]")
    closes = np.array([100.1, 100.1, 98.6, 98.6])
    paid = CorporateActionEvent(
        "listing-aapl", "fixture", date(2026, 1, 6), "CASH_DIVIDEND", cash_amount=0.7
    )
    held = projection.dividend_adjusted_closes(
        days, closes, (paid,), daily_price_basis="split_adjusted"
    )
    returns = held[1:] / held[:-1]
    assert returns[0] == returns[2] == 1.0
    assert returns[1] == pytest.approx(98.6 / (100.1 - 0.7), rel=1e-15)
    earlier = projection.dividend_adjusted_closes(
        days[:-1], closes[:-1], (paid,), daily_price_basis="split_adjusted"
    )
    assert np.array_equal(earlier, held[:-1])
    split = CorporateActionEvent(
        "listing-aapl", "fixture", date(2026, 1, 6), "SPLIT", new_shares_per_old_share=2.0
    )
    halved = projection.dividend_adjusted_closes(
        days, np.array([100.0, 100.0, 50.0, 50.0]), (split,)
    )
    assert np.array_equal(halved, np.full(4, 50.0))
    with pytest.raises(ValueError, match="not smaller than the close before it"):
        projection.dividend_adjusted_closes(days, closes, (replace(paid, cash_amount=100.1),))
