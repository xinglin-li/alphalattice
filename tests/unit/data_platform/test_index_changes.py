"""When an index's own change is taken without asking, on what the lists' own pages said."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from alphalattice.control.data_platform.index_changes import Judged, Listed, Reading, judge

TEST_SOURCE = "src/alphalattice/control/data_platform/index_changes.py"
FIRST, SECOND = date(2026, 12, 21), date(2026, 12, 22)
LIST = {f"C{at:03d}": f"Company {at}" for at in range(100)}
NUMBERS = {symbol: f"{at:010d}" for at, symbol in enumerate(LIST)}
SEC = Listed(now={**NUMBERS, "NEW": "0000000900", "NEXT": "0000000901"}, before=NUMBERS)


def changed(*joined: str, left: tuple[str, ...] = (), **names: str) -> dict[str, str]:
    kept = {symbol: name for symbol, name in LIST.items() if symbol not in left}
    return kept | {symbol: names.get(symbol, symbol.title()) for symbol in joined}


def many(count: int) -> tuple[str, ...]:
    return tuple(list(LIST)[:count])


def new(count: int) -> tuple[str, ...]:
    return tuple(f"N{at:03d}" for at in range(count))


def judged(
    read: dict[str, str], *said: str, listed: Listed | None = SEC, covered: bool = True
) -> Judged:
    """The rule on `read`, after what each evening's reading was, the newest last."""
    days = [Reading(FIRST + timedelta(days=at), one) for at, one in enumerate(said)]
    return judge(LIST, read, days, lambda: listed, covered=covered)


def unasked() -> Listed | None:
    raise AssertionError("nothing asks for the SEC's list")


@pytest.mark.proves("data_platform.an_index_change_read_twice_is_taken")
@pytest.mark.parametrize(
    ("read", "said", "verdict"),
    [
        pytest.param(changed("NEW", left=("C001",)), "a", "WAIT", id="read-once"),
        pytest.param(changed("NEW", left=("C001",)), "aa", "TAKE", id="read-twice-the-same"),
        pytest.param(changed("NEW", left=("C001",)), "ab", "WAIT", id="the-second-differs"),
        pytest.param(changed("NEW", left=("C001",)), "abb", "TAKE", id="the-third-as-the-second"),
        pytest.param(changed("NEW", left=("C001",)), "abab", "WAIT", id="four-and-no-two-alike"),
        pytest.param(changed("NEW", left=("C001",)), "ababa", "ASK", id="five-and-no-two-alike"),
        pytest.param(changed(left=("C001",)), "aa", "TAKE", id="one-left-and-none-joined"),
        pytest.param(changed(left=many(10)), "aa", "TAKE", id="nine-tenths-are-kept"),
        pytest.param(changed(left=many(11)), "a", "ASK", id="the-page-shrank"),
    ],
)
def test_a_change_is_taken_once_two_evenings_read_it_the_same(
    read: dict[str, str], said: str, verdict: str
) -> None:
    """One evening's reading trades nothing: the S&P 500's page of 2025-09-05 listed three
    companies that were only announced, and listed the old ones again on the next trading day."""
    assert judged(read, *said).verdict == verdict


@pytest.mark.proves("data_platform.an_index_change_read_twice_is_taken")
@pytest.mark.parametrize(
    ("size", "moved", "verdict"),
    [
        pytest.param(100, 15, "TAKE", id="fifteen-of-a-hundred"),
        pytest.param(100, 16, "ASK", id="sixteen-of-a-hundred"),
        pytest.param(500, 15, "TAKE", id="fifteen-of-five-hundred"),
        pytest.param(500, 16, "ASK", id="never-more-than-fifteen"),
        pytest.param(30, 4, "TAKE", id="four-of-the-dow"),
        pytest.param(30, 5, "ASK", id="five-of-the-dow"),
    ],
)
def test_a_change_of_many_companies_is_asked(size: int, moved: int, verdict: str) -> None:
    """The most one day moved since 1991: eleven of the Nasdaq-100 in 2008, four of the Dow."""
    approved = {f"C{at:03d}": f"Company {at}" for at in range(size)}
    read = dict(list(approved.items())[moved:]) | {name: name.title() for name in new(moved)}
    listed = Listed(now={name: f"9{at}" for at, name in enumerate(read)}, before={})
    days = (Reading(FIRST, "a"), Reading(SECOND, "a"))
    assert judge(approved, read, days, lambda: listed).verdict == verdict


@pytest.mark.proves("data_platform.an_index_change_read_twice_is_taken")
@pytest.mark.parametrize(
    ("listed", "names", "renamed"),
    [
        pytest.param(
            Listed(now={"NEW": "0000000001"}, before=NUMBERS),
            {"NEW": "Revvity"},
            (("C001", "NEW"),),
            id="the-same-number-under-another-name",
        ),
        pytest.param(
            Listed(now={"NEW": "0000000900"}, before=NUMBERS),
            {"NEW": "Company 1"},
            (),
            id="another-number-under-the-same-name",
        ),
        pytest.param(
            Listed(now={"NEW": "0000000900"}, before={}),
            {"NEW": "Company 1, Inc."},
            (("C001", "NEW"),),
            id="the-name-where-no-number-is-kept",
        ),
        pytest.param(None, {"NEW": "Company 1"}, (("C001", "NEW"),), id="the-name-unread"),
    ],
)
def test_a_company_that_changed_its_ticker_is_asked_by_name(
    listed: Listed | None, names: dict[str, str], renamed: tuple[tuple[str, str], ...]
) -> None:
    """PerkinElmer became Revvity, and its ticker with it: the SEC's number stayed."""
    told = judged(changed("NEW", left=("C001",), **names), "a", "a", listed=listed)
    assert told.renamed == renamed
    assert told.verdict == ("ASK" if renamed else "TAKE")


@pytest.mark.proves("data_platform.an_index_change_read_twice_is_taken")
@pytest.mark.parametrize(
    ("joined", "left", "covered", "why"),
    [
        pytest.param((), (), False, "renamed", id="with-no-yes-that-covers-it"),
        pytest.param(new(16), many(17)[2:], True, "many", id="among-many-others"),
        pytest.param((), many(13)[2:], True, "shrank", id="on-a-page-that-shrank"),
    ],
)
def test_a_new_ticker_is_named_whatever_else_asks(
    joined: tuple[str, ...], left: tuple[str, ...], covered: bool, why: str
) -> None:
    """The person is told that a company only changed its ticker in the first question on it."""
    read = changed("NEW", *joined, left=("C001", *left), NEW="Company 1")
    told = judged(read, "a", listed=None, covered=covered)
    assert (told.verdict, told.why, told.renamed) == ("ASK", why, (("C001", "NEW"),))


@pytest.mark.proves("data_platform.an_index_change_read_twice_is_taken")
@pytest.mark.parametrize("covered", [True, False])
def test_where_no_company_joins_or_leaves_one_reading_is_enough(covered: bool) -> None:
    """A company in a second index, or under its provider's new ticker, is nobody's to answer."""
    days = [Reading(FIRST, "a")]
    assert judge(LIST, changed(), days, unasked, covered=covered) == Judged("TAKE")


@pytest.mark.proves("data_platform.an_index_change_read_twice_is_taken")
def test_a_company_that_only_leaves_needs_nothing_from_the_sec() -> None:
    days = [Reading(FIRST, "a"), Reading(SECOND, "a")]
    assert judge(LIST, changed(left=("C001",)), days, unasked) == Judged("TAKE")


@pytest.mark.proves("data_platform.an_index_change_read_twice_is_taken")
@pytest.mark.parametrize(
    ("said", "listed", "verdict"),
    [
        pytest.param("a", SEC, "WAIT", id="not-asked-on-the-first-evening"),
        pytest.param("aa", SEC, "ASK", id="asked-once-it-would-be-taken"),
        pytest.param("aa", None, "WAIT", id="the-sec-could-not-be-read"),
        pytest.param("aaaaa", None, "ASK", id="nor-in-five-days"),
    ],
)
def test_a_ticker_the_sec_does_not_list_is_asked(
    said: str, listed: Listed | None, verdict: str
) -> None:
    told = judged(changed("ZZZ", "NEW"), *said, listed=listed)
    known = verdict == "ASK" and listed is not None
    assert (told.verdict, told.unlisted) == (verdict, ("ZZZ",) if known else ())


@pytest.mark.proves("data_platform.an_index_change_read_twice_is_taken")
def test_a_class_of_shares_is_found_however_its_ticker_is_spelled() -> None:
    """The lists write BRK.B and the SEC writes BRK-B."""
    listed = Listed(now={"BRK-B": "0001067983"}, before={})
    assert judged(changed("BRK.B"), "a", "a", listed=listed).verdict == "TAKE"
