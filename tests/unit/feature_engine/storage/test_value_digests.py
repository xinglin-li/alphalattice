"""What moves a value row's digest, and what leaves it as it was."""

from __future__ import annotations

from datetime import date, timedelta
from functools import partial

import numpy as np
import pytest

import alphalattice.foundation.feature_engine.storage.value_digests as value_digests
from alphalattice.foundation.feature_engine.storage.value_digests import (
    REFERENCE_BAR,
    LookBacks,
    partial_digest,
    row_digests,
    source_rows,
    windows,
)

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/storage/value_digests.py"
DAYS = [date(2024, 1, 1) + timedelta(days=at) for at in range(10)]
LOOK_BACK = 3
PRICES = ("open_raw", "high_raw", "low_raw", "close_raw", "volume_raw")


def frame(through=9, first=0, **changed):
    """A projected frame of the days, each its own prices; `changed` gives a column's day anew."""
    held = DAYS[first : through + 1]
    columns = {name: [100.0 + DAYS.index(day) for day in held] for name in PRICES}
    columns |= {"cash_dividend": [0.0] * len(held), "new_shares_per_old_share": [1.0] * len(held)}
    columns |= {"provider_adjusted_close": [50.0 + through] * len(held), "session_date": held}
    for name, (day, value) in changed.items():
        columns[name] = [*columns.get(name, [1.0] * len(held))]
        columns[name][day - first] = value
    return columns


def rows(one, **how):
    """The source of a frame as a catalog that reads no provider's series reads it."""
    return source_rows(one, **({"basis": "split_adjusted", "provider_series": False} | how))


def digests(stock=None, reference=None, *, part="part", **how):
    """Each day's digest from the frames given, a look-back of three days before it."""
    stock, reference = stock or frame(), reference or frame()
    market = LookBacks(rows(reference, bar=REFERENCE_BAR, **how))
    own = rows(stock, **how)
    named = [
        (day - timedelta(days=min(LOOK_BACK, (day - DAYS[0]).days)), day)
        for day in stock["session_date"]
    ]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(value_digests, "windows", lambda *_, **__: named)
        return row_digests(part, own, market, stock["session_date"], warmup=LOOK_BACK)


@pytest.mark.proves("feature_engine.a_value_row_is_named_by_its_source_rows")
def test_a_history_built_at_once_and_day_by_day_has_the_same_digests():
    """A later bar, dividend or split, and the scale it gives the adjusted prices, move no earlier
    session's digest."""
    later = {"cash_dividend": (8, 1.0), "new_shares_per_old_share": (9, 2.0)}
    at_once = digests(frame(**later), frame(**later))
    for at in range(8):
        assert digests(frame(at), frame(at))[-1] == at_once[at]
    assert len(set(at_once)) == len(at_once)


@pytest.mark.proves("feature_engine.a_value_row_is_named_by_its_source_rows")
def test_a_look_back_reads_its_first_session_without_its_actions():
    """A build that begins on a session does not see an action dated just before it, so one that
    began earlier names the row the same."""
    seen, asked = frame(cash_dividend=(5, 1.0)), [(DAYS[5], DAYS[8])]
    assert LookBacks(rows(seen)).folds(asked) == LookBacks(rows(frame(first=5))).folds(asked)


@pytest.mark.proves("feature_engine.a_value_row_is_named_by_its_source_rows")
@pytest.mark.parametrize(
    ("changes", "moved"),
    [
        pytest.param(partial(dict, stock=frame(close_raw=(4, 1.0))), [4, 5, 6, 7], id="a-bar"),
        pytest.param(
            partial(dict, stock=frame(cash_dividend=(7, 1.0))), [7, 8, 9], id="a-dividend"
        ),
        pytest.param(
            partial(dict, stock=frame(close_raw=(4, np.nan))), [4, 5, 6, 7], id="no-bar-that-day"
        ),
        pytest.param(
            partial(dict, reference=frame(close_raw=(8, 1.0))), [8, 9], id="the-reference"
        ),
        pytest.param(partial(dict, part="other"), list(range(10)), id="another-part"),
        pytest.param(partial(dict, basis="unadjusted"), list(range(10)), id="another-basis"),
        pytest.param(
            partial(dict, reference=frame(volume_raw=(8, 1.0))), [], id="the-reference's-volume"
        ),
    ],
)
def test_a_changed_source_row_moves_the_sessions_that_read_it(changes, moved):
    """Only the sessions whose look-back holds the row have another digest."""
    held, told = digests(), digests(**changes())
    assert [at for at in range(10) if held[at] != told[at]] == moved


@pytest.mark.proves("feature_engine.a_value_row_is_named_by_its_source_rows")
def test_a_provider_series_names_the_rows_worked_out_from_it():
    """Its closes count where the catalog reads that series, and nowhere else."""
    moved = frame(provider_adjusted_close=(9, 2.0))
    assert digests(moved) == digests()
    held, told = (digests(one, provider_series=True) for one in (frame(), moved))
    assert [at for at in range(10) if held[at] != told[at]] == [9]


@pytest.mark.proves("feature_engine.a_value_row_is_named_by_its_source_rows")
def test_a_row_of_which_some_factors_were_worked_out_again_is_no_whole_row():
    """It is named by its new source, the row that stood and the factors, in any order."""
    names = {partial_digest("new", "old", factors) for factors in (("b", "a"), ("a", "b"))}
    assert len(names) == 1
    assert not names & {"new", "old", partial_digest("new", "old", ("a",))}


@pytest.mark.proves("feature_engine.a_value_row_is_named_by_its_source_rows")
@pytest.mark.parametrize("first", [0, 400], ids=["the-listing's-first-session", "a-later-start"])
def test_a_look_back_holds_its_warm_up_and_the_month_a_year_before_the_last(first):
    """The earlier of the two, never before the listing's first session, and the same whichever
    earlier session the build's own frame begins on."""
    calendar = [date(2020, 1, 1) + timedelta(days=at) for at in range(1200) if at % 7 < 5]
    targets = calendar[first::97]

    def start(at, warmup):
        year, month = divmod(calendar[at].year * 12 + calendar[at].month - 1 - 13, 12)
        reached = next(day for day in calendar if day >= date(year, month + 1, 1))
        return min(calendar[max(at - warmup, 0)], reached)

    for warmup in (275, 20):  # the warm-up is the longer, then the months are
        expected = [(start(calendar.index(day), warmup), day) for day in targets]
        held = calendar[calendar.index(expected[0][0]) :]
        assert windows(held, targets, warmup=warmup) == expected


@pytest.mark.proves("feature_engine.a_value_row_is_named_by_its_source_rows")
def test_a_session_the_listing_does_not_hold_is_refused():
    """It has no place in a look-back."""
    with pytest.raises(ValueError, match="outside_calendar"):
        windows(rows(frame(2)).sessions, [DAYS[5]], warmup=1)


@pytest.mark.proves("feature_engine.a_value_row_is_named_by_its_source_rows")
def test_a_session_the_reference_lacks_names_the_row_apart():
    """A row worked out without it is not the one worked out once it came, whether the reference
    lacks the last session or every one."""
    asked = [(DAYS[2], DAYS[5])]
    whole, lacking, none = (
        LookBacks(rows(one)).folds(asked)[0] for one in (frame(5), frame(4), frame(9, first=7))
    )
    assert len({whole, lacking, none}) == 3
