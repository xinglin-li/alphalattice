"""A review names a decision publication by its sealed content apart from its rendering."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from functools import partial
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.portfolio_backtesting.execution import TOLERANCE
from alphalattice.foundation.causal_outcomes.execution.contracts import (
    CapturedMarketBar,
    CausalExecutionSchedulePoint,
    LocalQAMarketSnapshot,
)
from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
from alphalattice.foundation.market_data_ops.storage.listing_terms import (
    HeldListingTerms,
    WorkbookCoverage,
)
from alphalattice.investment.portfolio_strategy_lab.application import decision_updates
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioEntryBook,
    PortfolioObservedSettlement,
    PortfolioUpdatePublication,
    line_at_close,
    settle_outcome,
)
from tests._support.identity_fixtures import fixture_digest

TEST_SOURCE = "src/alphalattice/investment/portfolio_strategy_lab/application/decision_updates.py"
FORMED, ENTERED, HELD = date(2026, 9, 4), date(2026, 9, 8), date(2026, 9, 15)


def _at(day: date, hour: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=UTC)


def _publication(**changes: object) -> PortfolioUpdatePublication:
    point = CausalExecutionSchedulePoint(
        sequence=1,
        formation_session=FORMED,
        formation_close_at=_at(FORMED, 20),
        entry_session=ENTERED,
        entry_open_at=_at(ENTERED, 13),
        holding_end_session=HELD,
        holding_end_open_at=_at(HELD, 13),
        actual_session_span=5,
    )
    book = PortfolioEntryBook.create(
        schedule=point, next_position=1, weights=(0.5, 0.5), cash=0.0, sleeves=((0.5, 0.5),)
    )
    fields: dict[str, object] = {
        "plan_hash": fixture_digest("plan"),
        "checkpoint_hash": fixture_digest("checkpoint"),
        "parent_hash": None,
        "observed_through": FORMED,
        "published_at": _at(ENTERED, 23),
        "book": book,
        "pending_proposal": None,
        "active_entry": None,
        "events": (),
        "source_snapshot_hash": fixture_digest("source"),
        "html_hash": fixture_digest("rendered"),
    }
    return PortfolioUpdatePublication.create(**(fields | changes))


def _settlement(entry: PortfolioEntryBook, **changes: object) -> PortfolioObservedSettlement:
    fields: dict[str, object] = {
        "phase": "ENTRY_SETTLED",
        "proposal_hash": fixture_digest("proposal"),
        "source_snapshot_hash": fixture_digest("snapshot"),
        "formation_session": entry.schedule.formation_session,
        "entry": entry,
        "target_weights": entry.weights,
        "turnover": 0.0,
        "missed_executions": 0,
        "cost_fraction_5bps": 0.0,
        "cost_fraction_10bps": 0.0,
    }
    return PortfolioObservedSettlement.create(**(fields | changes))


def _stored_before(value: PortfolioUpdatePublication) -> PortfolioUpdatePublication:
    """The publication as a store holds it from before its rendering-free digest was minted."""
    payload = value.model_dump(mode="json", exclude={"content_hash", "publication_hash"})
    return PortfolioUpdatePublication.model_validate(
        {**payload, "content_hash": canonical_hash(payload)}
    )


@pytest.mark.proves("portfolio_strategy_lab.workbook_notice_uses_the_entry_basis")
def test_workbook_disclosure_keeps_the_fill_axis_through_its_outcome(monkeypatch) -> None:
    """A removed name keeps the single-share notice issued for its earlier fill."""
    publication = _publication()
    prior = SimpleNamespace(
        history_hash=publication.checkpoint_hash,
        ordered_listing_ids=("a", "b"),
        listing_labels=("A", "Leaving"),
    )
    today = SimpleNamespace(
        history_hash=publication.checkpoint_hash,
        ordered_listing_ids=("a", "b", "c"),
        listing_labels=("A", "Retained B", "New C"),
    )
    digest = fixture_digest("workbook")
    kept = HeldListingTerms(100, False, FORMED, FORMED, digest, FORMED)
    missing = kept._replace(board_lot=None, stamp_duty=None)
    corrected = HeldListingTerms(200, False, HELD, HELD, digest, HELD)
    schedule = publication.book.schedule

    def formation(day, entry, sequence):
        exit = entry + timedelta(days=1)
        return CausalExecutionSchedulePoint(
            sequence=sequence,
            formation_session=day,
            formation_close_at=_at(day, 20),
            entry_session=entry,
            entry_open_at=_at(entry, 13),
            holding_end_session=exit,
            holding_end_open_at=_at(exit, 13),
            actual_session_span=2,
        )

    def observed(through, terms):
        return LocalQAMarketSnapshot.create(
            source_hash=fixture_digest("source"),
            through=through,
            ordered_listing_ids=today.ordered_listing_ids,
            schedule=(
                schedule,
                formation(ENTERED, HELD, 2),
                formation(HELD, HELD + timedelta(days=1), 3),
            ),
            bars=tuple(
                CapturedMarketBar(name, "fixture", day, 10, 10, 10, 10, 100)
                for day in (ENTERED, HELD)
                if day <= through
                for name in today.ordered_listing_ids
            ),
            actions=(),
            venue="XHKG",
            listing_terms=terms,
        )

    # The numerical fill is already decided on the old axis. Exercise the real line's
    # publication before and after it reindexes and settles that fill.
    fill = _settlement(publication.book, pretrade_weights=(0.5, 0.5))
    monkeypatch.setattr(decision_updates, "settle_entry", lambda **_inputs: fill)
    pending = SimpleNamespace(schedule=schedule)
    previous = SimpleNamespace(
        checkpoint_hash=publication.checkpoint_hash,
        observed_through=FORMED,
        book=publication.book,
        pending_proposal=pending,
        active_entry=None,
    )
    caught_up = observed(ENTERED, {"a": (kept,), "b": (missing,), "c": (missing,)})
    entry = line_at_close(
        checkpoint=today, previous_checkpoint=prior, previous=previous, observed=caught_up
    )
    coverage = WorkbookCoverage(FORMED, ("Leaving",))
    assert entry.workbook_coverage == coverage
    issued = _publication(
        book=entry.book, active_entry=entry.active, workbook_coverage=entry.workbook_coverage
    )
    outcome = observed(HELD, {name: (corrected,) for name in today.ordered_listing_ids})
    later = line_at_close(checkpoint=today, previous=issued, observed=outcome)
    assert later.events[-1].phase == "OUTCOME_SETTLED"
    assert later.workbook_coverage == coverage


@pytest.mark.proves("portfolio_strategy_lab.readers_share_the_executors_weight_bound")
@pytest.mark.parametrize(
    ("residue", "admitted"),
    [
        (0.0, True),
        (-TOLERANCE, True),
        (-2.0 * TOLERANCE, False),
    ],
    ids=["zero", "at-bound", "outside-bound"],
)
def test_activation_and_settlement_keep_the_executors_weight_bound(
    residue: float, admitted: bool
) -> None:
    """Activation and Daily settlement preserve the feasible signed carry."""
    sleeve = (1.0 - residue, residue)
    original = _publication().book
    settle = partial(_settlement, original)
    book_inputs = original.model_dump(exclude={"schedule"}) | {
        "schedule": original.schedule,
        "sleeves": (sleeve,),
    }

    if not admitted:
        with pytest.raises(ValueError, match=r"portfolio_update\.sleeve_state_invalid"):
            PortfolioEntryBook.create(**book_inputs)
        with pytest.raises(ValueError, match=r"portfolio_update\.pretrade_weights_invalid"):
            settle(pretrade_weights=sleeve)
        return

    try:
        book = PortfolioEntryBook.create(**book_inputs)
        settlement = settle(pretrade_weights=sleeve)
    except ValueError as error:
        pytest.fail(f"The executor's feasible carry was refused: {error}")
    assert PortfolioEntryBook.model_validate_json(book.model_dump_json()).sleeves == (sleeve,)
    assert (
        PortfolioObservedSettlement.model_validate_json(
            settlement.model_dump_json()
        ).pretrade_weights
        == sleeve
    )


@pytest.mark.proves(
    "portfolio_strategy_lab.a_review_names_its_publication_apart_from_its_rendering"
)
@pytest.mark.parametrize(
    ("remake", "same_review"),
    [
        pytest.param(
            lambda value: PortfolioUpdatePublication.create(
                **(value.model_dump() | {"html_hash": fixture_digest("rendered again")})
            ),
            True,
            id="re-rendered",
        ),
        pytest.param(
            lambda value: _publication(published_at=value.published_at + timedelta(seconds=1)),
            False,
            id="sealed-field-changed",
        ),
        pytest.param(_stored_before, False, id="stored-before"),
    ],
)
def test_a_review_names_the_publication_by_its_content_apart_from_its_rendering(
    remake, same_review
):
    """A re-render keeps the review's name, a sealed change mints a new one, and a publication
    stored before still reads under its content hash."""
    value = _publication()
    other = remake(value)
    assert other.content_hash != value.content_hash
    assert (other.review_name == value.review_name) is same_review
    assert other.names(value.review_name) is same_review
    assert other.names(other.content_hash) and other.names(other.review_name)
    assert (other.publication_hash is None) is (other.review_name == other.content_hash)
    if other.publication_hash is not None:
        forged = other.model_dump(mode="json", exclude={"content_hash"})
        forged["publication_hash"] = fixture_digest("forged")
        with pytest.raises(ValueError, match="identity_invalid"):
            PortfolioUpdatePublication.model_validate(
                {**forged, "content_hash": canonical_hash(forged)}
            )


@pytest.mark.proves(
    "portfolio_strategy_lab.a_listing_with_no_bar_returns_to_and_from_its_last_close"
)
def test_a_listing_with_no_bar_returns_to_its_last_close_and_from_it_once_a_bar_comes() -> None:
    """The day it stops counts to its close and a day with no price is zero, whatever is paid then:
    each dividend dated while it has no price counts once, in the window it trades again or, after
    five sessions with none, leaves the book."""
    days = [date(2026, 12, day) for day in (21, 22, 23, 24, 28, 29, 30, 31)]
    days.append(date(2027, 1, 4))
    points = tuple(
        CausalExecutionSchedulePoint(
            sequence=at + 1,
            formation_session=formed,
            formation_close_at=_at(formed, 21),
            entry_session=entry,
            entry_open_at=_at(entry, 14),
            holding_end_session=end,
            holding_end_open_at=_at(end, 14),
            actual_session_span=2,
        )
        for at, (formed, entry, end) in enumerate(zip(days, days[1:], days[2:], strict=False))
    )
    # One has no bar from the 23rd to the 24th; one has none before the 28th; one's bar of the
    # 23rd is no trade's.
    bars = ("halted", 22, 100.0, 104.0, 9), ("unread", 22, 10.0, 11.0, 9)
    bars += ("unread", 23, 11.0, 11.0, 0), ("halted", 28, 130.0, 131.0, 9), ("new", 28, 5.0, 5.0, 9)
    bars += (("ended", 22, 40.0, 50.0, 9),)
    paid = tuple(
        CorporateActionEvent(name, "fixture", day, "CASH_DIVIDEND", cash_amount=cash)
        for name, day, cash in (
            ("ended", days[3], 1.0),
            ("halted", days[2], 0.4),
            ("halted", days[3], 1.3),
            ("halted", days[4], 2.6),
        )
    )
    market = LocalQAMarketSnapshot.create(
        source_hash=fixture_digest("source"),
        through=days[6],
        ordered_listing_ids=("ended", "halted", "new", "unread"),
        schedule=points,
        bars=tuple(
            CapturedMarketBar(name, "fixture", date(2026, 12, day), first, 200.0, 1.0, last, traded)
            for name, day, first, last, traded in sorted(bars, key=lambda bar: (bar[1], bar[0]))
        ),
        actions=paid,
    )

    def settled(point: CausalExecutionSchedulePoint, name: str) -> float | None:
        weights = tuple(float(name == listing) for listing in market.ordered_listing_ids)
        book = PortfolioEntryBook.create(
            schedule=point, next_position=1, weights=weights, cash=0.0, sleeves=(weights,)
        )
        return settle_outcome(_settlement(book), market).gross_return

    returns = [settled(point, "halted") for point in points[:3]]
    assert returns == pytest.approx([104 / 100 - 1, 0.0, (130 + 4.3) / 104 - 1], abs=1e-12)
    returns = [settled(point, "ended") for point in points[:5]]
    assert returns == pytest.approx([50 / 40 - 1, 0.0, 0.0, 0.0, 1 / 50], abs=1e-12)
    for name, point in (("new", points[1]), ("unread", points[0])):
        with pytest.raises(ValueError, match="held_return_missing"):
            settled(point, name)
