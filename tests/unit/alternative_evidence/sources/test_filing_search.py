"""The SEC's own full-text search, read strictly, page by page, for a list of companies."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest

from alphalattice.evidence.alternative_evidence.sources import filing_search as sec
from alphalattice.evidence.alternative_evidence.sources.contracts import (
    SecFilingInventoryEntry,
    SecUnreadFiling,
)
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import require_official_url
from tests._support.sec_full_text_search import Filed, SmallSec
from tests.alternative_evidence_desk.sec_fixture_transport import fixture_sec_plan

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/sources/filing_search.py"
FIRST, LAST = date(2026, 10, 1), date(2026, 12, 23)
SAID = "We face a labor shortage in our plants."


def cik(number: int) -> str:
    return f"{number:010d}"


def filed(number, company, text=SAID, *, form="10-Q", day=date(2026, 11, 2), kind="", beside=()):
    return Filed(number, cik(company), f"COMPANY {company}", form, day, text, kind, beside)


def question(**asked):
    return sec.FilingQuestion(
        **{"phrases": ("labor shortage",), "filed_from": FIRST, "filed_to": LAST, **asked}
    )


def begun(asked, companies):
    return sec.FilingSearch(
        search_id=UUID(int=7),
        question=asked,
        companies={cik(one): (f"T{one}",) for one in companies},
        asked_at=datetime(2026, 12, 24, tzinfo=UTC),
    )


def run(source, search):
    kept = []

    def read(url, cap):
        return source.get(url, maximum_bytes=cap)

    try:
        search = sec.advance(search, read, keep=kept.append, stop=lambda: False)
    except (ValueError, RuntimeError) as error:
        return (kept[-1] if kept else search), str(error)
    return search, None


@pytest.mark.proves("alternative_evidence.a_filing_search_answers_what_the_filings_say")
def test_a_list_is_searched_and_every_company_is_accounted_for() -> None:
    """Two phrases that find one filing name it once; an amendment is its own filing; a press
    release counts only when asked; one that filed nothing is told from one that said nothing; a
    joint filing is the listed company's, by its number and its own name."""
    source = SmallSec(
        filed(1, 1, SAID + " It is hard: difficulty hiring."),
        filed(2, 1, form="10-Q/A", day=date(2026, 11, 9)),
        filed(3, 2, "Nothing of the kind."),
        filed(4, 3, form="8-K", kind="EX-99.1"),
        filed(5, 9),
        filed(6, 5, day=date(2026, 10, 5), beside=((cik(77), "PARENT (HOLDINGS) LLC"),)),
    )
    asked = question(phrases=("labor shortage", "difficulty hiring"), forms=("10-Q", "8-K"))
    found, refusal = run(source, begun(asked, (1, 2, 3, 4, 5)))
    assert refusal is None and found.done
    assert [found.documents[a][n][0].form for a in found.filings for n in found.documents[a]] == [
        "10-Q/A",
        "10-Q",
        "10-Q",
    ]
    [(joint, _)] = found.documents[source.filed[5].accession].values()
    assert joint.filers == {cik(77): "PARENT (HOLDINGS) LLC", cik(5): "COMPANY 5"}
    assert found.company(joint.filers) == cik(5)
    [(document, phrases)] = found.documents[source.filed[0].accession].values()
    assert document.filers == {cik(1): "COMPANY 1"}
    assert phrases == ("labor shortage", "difficulty hiring")
    # 16:00:49 in New York on 2 November is 21:00:49 UTC.
    accepted = found.accepted[document.accession]
    assert accepted == datetime(2026, 11, 2, 21, 0, 49, tzinfo=UTC)
    assert found.filed.left == (cik(4),) and found.filed.exhausted
    with_press, _ = run(source, begun(asked.model_copy(update={"press_releases": True}), (3,)))
    assert len(with_press.filings) == 1
    assert "body" not in source.counts(), "a search opens no filing"


@pytest.mark.proves("alternative_evidence.a_first_time_is_judged_by_every_earlier_filing")
def test_a_company_that_said_it_before_is_not_there_for_the_first_time() -> None:
    """Three companies said it in an earlier filing, one only in the last of a crowd of them."""
    crowd = [filed(100 + n, 1, day=date(2019, 1, 1 + n % 28)) for n in range(260)]
    source = SmallSec(
        *(filed(n, n) for n in (1, 2, 3, 4)),
        *crowd,
        filed(900, 2, day=date(2004, 5, 5)),
        filed(901, 3, day=date(2026, 9, 30)),
    )
    found, refusal = run(source, begun(question(first_since=date(2001, 1, 1)), (1, 2, 3, 4)))
    assert refusal is None
    assert found.said_before.keys() == {cik(1), cik(2), cik(3)} and not found.unsettled
    assert found.filings.keys() == {source.filed[3].accession}
    # What says it now; who said it before, asked twice for the crowd; who filed before at all.
    assert source.counts() == {"search": 4, "header": 1}
    assert found.earlier.left == (cik(4),), "a first time says nothing of a first filing"


@pytest.mark.proves("alternative_evidence.a_first_time_is_judged_by_every_earlier_filing")
def test_a_company_is_asked_about_under_its_earlier_numbers_too() -> None:
    """ExxonMobil under a new number since July 2026: what it said before under the old one is its
    own, and each filing is opened where it was filed."""
    now, old = 2115436, 34088
    said = filed(1, now), filed(2, 5), filed(3, old, day=date(2010, 5, 5))
    found, refusal = run(
        SmallSec(*said, filed(4, old, day=date(2026, 10, 5))),
        begun(question(first_since=date(2001, 1, 1)), (now, 5)),
    )
    assert refusal is None
    assert found.said_before.keys() == {cik(now)} and found.filings.keys() == {said[1].accession}
    both, _ = run(SmallSec(*said, filed(4, old, day=date(2026, 10, 5))), begun(question(), (now,)))
    assert len(both.filings) == 2 and both.done
    [old_one] = [
        one
        for held in both.documents.values()
        for one, _ in held.values()
        if cik(old) in one.filers
    ]
    assert (both.filer(old_one.filers), both.company(old_one.filers)) == (cik(old), cik(now))


@pytest.mark.proves("alternative_evidence.a_first_time_is_judged_by_every_earlier_filing")
def test_an_earlier_press_release_counts_only_where_the_question_wants_them() -> None:
    """One rule for both spans: a page of releases that do not count is turned, so the company
    behind them that did say it in a filing's own text is still found."""
    releases = [
        filed(100 + n, 1, form="8-K", kind="EX-99.1", day=date(2019, 1, 1 + n % 28))
        for n in range(130)
    ]
    source = SmallSec(
        filed(1, 1, form="8-K"),
        filed(2, 2, form="8-K"),
        *releases,
        filed(900, 2, form="8-K", day=date(2004, 5, 5)),
    )
    asked = question(forms=("8-K",), first_since=date(2001, 1, 1))
    found, refusal = run(source, begun(asked, (1, 2)))
    assert refusal is None and not found.unsettled
    assert found.said_before.keys() == {cik(2)}
    assert found.filings.keys() == {source.filed[0].accession}
    # What says it now; the releases' page and the one behind it; who filed before at all.
    assert source.counts() == {"search": 4, "header": 1}
    wanted, _ = run(source, begun(asked.model_copy(update={"press_releases": True}), (1, 2)))
    assert wanted.said_before.keys() == {cik(1), cik(2)}


@pytest.mark.proves("alternative_evidence.a_first_time_is_judged_by_every_earlier_filing")
def test_a_company_behind_more_releases_than_can_be_turned_is_not_settled() -> None:
    """The SEC admits ten pages: the search stops there and says whom it did not settle."""
    releases = [
        filed(100 + n, 1, form="8-K", kind="EX-99.1", day=date(2019, 1, 1 + n % 28))
        for n in range(sec.MAXIMUM_PAGES * sec.PAGE + 1)
    ]
    source = SmallSec(filed(1, 1, form="8-K"), *releases)
    asked = question(forms=("8-K",), first_since=date(2001, 1, 1))
    found, refusal = run(source, begun(asked, (1,)))
    assert refusal is None and found.done
    assert found.unsettled == {cik(1)} and not found.filings and not found.said_before
    assert source.counts() == {"search": 1 + sec.MAXIMUM_PAGES}


@pytest.mark.proves("alternative_evidence.a_stopped_filing_search_goes_on")
def test_the_filings_to_date_are_worked_out_once(monkeypatch) -> None:
    """Each header is kept as it comes, and none makes the search join its pages again."""
    pages, joined = sec.FilingSearch.documents.fget, []
    monkeypatch.setattr(
        sec.FilingSearch, "documents", property(lambda one: joined.append(1) or pages(one))
    )
    counts = []
    for number in (2, 60):
        joined.clear()
        source = SmallSec(*(filed(n, 1) for n in range(1, number + 1)))
        found, _ = run(source, begun(question(), (1,)))
        assert len(found.accepted) == number
        counts.append(len(joined))
    assert counts[0] == counts[1]


@pytest.mark.proves("alternative_evidence.a_stopped_filing_search_goes_on")
def test_a_stopped_search_goes_on_from_its_last_page() -> None:
    """A search stopped at its third page reads that page next and no earlier one again."""
    many = [filed(n, 1 + n % 7) for n in range(1, 251)]
    whole = SmallSec(*many)
    expected, _ = run(whole, begun(question(), range(1, 8)))
    source = SmallSec(*many)
    source.fail_at = {3}
    stopped, refusal = run(source, begun(question(), range(1, 8)))
    assert refusal == "alternative_evidence.sec_acquisition_failed" and not stopped.done
    kept = sec.FilingSearch.model_validate_json(stopped.model_dump_json())
    found, refusal = run(source, kept)
    assert refusal is None and found == expected
    assert source.asked[:2] + source.asked[3:] == whole.asked
    assert len(found.filings) == 250 and len(found.accepted) == sec.MAXIMUM_FILINGS


def _changed(body, change):
    hit = body["hits"]["hits"][0]
    if change == "another company":
        hit["_source"] |= {"ciks": [cik(99)], "display_names": [f"OTHER  (CIK {cik(99)})"]}
    elif change == "no names":
        hit["_source"]["display_names"] = []
    elif change == "a name without its number":
        hit["_source"]["display_names"] = ["COMPANY 1"]
    elif change == "a number without its name":
        hit["_source"]["ciks"].append(cik(2))
    elif change == "another form":
        hit["_source"]["form"] = "S-1"
    elif change == "another day":
        hit["_source"]["file_date"] = "2020-01-01"
    elif change == "no count":
        del body["hits"]["total"]
    elif change == "an address for a name":
        hit["_id"] = hit["_source"]["adsh"] + ":../../x.htm"
    elif change == "a list":
        return []
    elif change == "partial":
        body["timed_out"] = True
    return body


@pytest.mark.parametrize(
    "change",
    [
        "another company",
        "no names",
        "a name without its number",
        "a number without its name",
        "another form",
        "another day",
        "no count",
        "an address for a name",
        "a list",
        "partial",
        "a page of words",
    ],
)
@pytest.mark.proves("alternative_evidence.a_changed_search_answer_is_refused_and_not_kept")
def test_an_answer_in_another_form_is_refused_by_name_and_not_kept(change: str) -> None:
    """The address is documented for no program: a page that is not what was asked is never used."""
    source = SmallSec(filed(1, 1))
    body = _changed(
        source.search(sec.address(("10-Q",), (cik(1),), None, first=FIRST, last=LAST)), change
    )
    content = (
        b"<html>Down for maintenance</html>" if "words" in change else json.dumps(body).encode()
    )
    source._answer = lambda _url: (content, "application/json")
    stopped, refusal = run(source, begun(question(), (1,)))
    named = "incomplete" if change == "partial" else "form_changed"
    assert refusal == f"alternative_evidence.sec_search_{named}"
    assert not stopped.pages


@pytest.mark.proves("alternative_evidence.a_review_reads_the_index_of_a_company_that_filed")
def test_who_filed_since_is_every_page_or_a_refusal() -> None:
    """From the day before the last read to past the cutoff, late notices and amendments among
    them, over more than one page, and a company's under its earlier number; an answer cut short
    is refused, never read as quiet."""
    on = {"form": "8-K", "day": date(2026, 12, 22)}
    source = SmallSec(
        *(filed(number, 1, **on) for number in range(1, 100)),
        filed(100, 2, form="NT 10-K", day=date(2026, 12, 21)),
        filed(101, 3, form="10-Q/A", day=date(2026, 12, 24)),
        filed(102, 4, day=date(2026, 12, 20)),
        filed(103, 4, form="4", day=date(2026, 12, 22)),
        filed(104, 34088, day=date(2026, 12, 22)),
    )

    def ask():
        return sec.filed_since(
            lambda url, cap: source.get(url, maximum_bytes=cap),
            {cik(one) for one in (1, 2, 3, 4, 2115436)},
            after=datetime(2026, 12, 23, 1, tzinfo=UTC),  # the evening of the 22nd in New York
            until=datetime(2026, 12, 23, 23, tzinfo=UTC),
        )

    counts = {one: len(found) for one, found in ask().items()}
    assert counts == {cik(1): 99, cik(2): 1, cik(3): 1, cik(2115436): 1}
    assert source.counts() == {"search": 2}
    whole = source.search
    source.search = lambda url: whole(url.replace("&from=100", ""))  # the first page twice
    with pytest.raises(ValueError, match="sec_search_incomplete"):
        ask()

    def at_least(url):
        page = whole(url)
        page["hits"]["total"]["relation"] = "gte"
        return page

    source.search = at_least  # every hit it counts is here, and it says more match
    with pytest.raises(ValueError, match="sec_search_incomplete"):
        ask()


AT = datetime(2026, 12, 24, 22, tzinfo=UTC)


def entry(number, days, *, form="8-K"):
    """A filing accepted some days before the cutoff `AT`."""
    accepted = AT - timedelta(days=days)
    if form == "6-K":
        return SecUnreadFiling(
            accession=f"0000999999-26-{number:06d}",
            cik=cik(1),
            form=form,
            filed_on=accepted.date(),
            accepted_at=accepted,
            primary_document="d.htm",
        )
    return SecFilingInventoryEntry(
        entity_id="ACME",
        cik=cik(1),
        accession=f"0000999999-26-{number:06d}",
        form=form,
        filed_on=accepted.date(),
        accepted_at=accepted,
        primary_document="d.htm",
        amendment_relation="NOT_APPLICABLE",
    )


def planned(entries, at, read=()):
    held = [one for one in entries if one.accepted_at <= at]
    start = at - timedelta(days=30)
    unread = [one for one in held if one.form == "6-K" and one.accepted_at >= start]
    return fixture_sec_plan(
        tuple(one for one in held if one.form != "6-K"),
        entity_id="ACME",
        cik=cik(1),
        evidence_as_of=at,
        event_window_days=30,
        policy_budget=3,
        unit_capacity=24,
        read_earlier=frozenset(f"0000999999-26-{one:06d}" for one in read),
        unread=tuple(unread),
    )


@pytest.mark.parametrize(
    ("entries", "read_before", "read_now", "stands"),
    [
        pytest.param((entry(1, 5), entry(2, 9, form="10-Q")), (), (), True, id="nothing-new"),
        pytest.param((entry(1, 5), entry(2, 31)), (), (), True, id="one-left-the-window"),
        pytest.param((entry(1, 5), entry(2, 9)), (2,), (1, 2), True, id="read-since"),
        pytest.param([entry(n, n + 1) for n in range(1, 6)], (), (), True, id="none-moves-up"),
        pytest.param([entry(n, n + 1) for n in range(1, 6)], (), (1,), False, id="one-moves-up"),
        pytest.param((entry(1, 5), entry(2, 9)), (1, 2), (2,), False, id="to-be-read-again"),
        pytest.param((entry(1, 5), entry(2, 0)), (), (), False, id="filed-since"),
        pytest.param((), (), (), True, id="never-filed"),
        pytest.param(
            (entry(1, 5, form="6-K"), entry(2, 31, form="6-K")), (), (), True, id="not-read-here"
        ),
        pytest.param((entry(1, 0, form="6-K"),), (), (), False, id="not-read-here-filed-since"),
    ],
)
@pytest.mark.proves("alternative_evidence.a_review_reads_the_index_of_a_company_that_filed")
def test_a_plan_stands_only_where_the_index_would_give_it(
    entries, read_before, read_now, stands
) -> None:
    """The plan two days later is the one the company's index gives then, or none; only the order
    of what it passes over may differ."""

    def said(plan):
        held = plan.model_dump(exclude={"plan_hash", "deferred"})
        return held, {(one.accession, one.reason) for one in plan.deferred}

    filed = frozenset(one.accession for one in entries if one.accepted_at >= AT - timedelta(days=3))
    before = planned(entries, AT - timedelta(days=2), read_before)
    now = planned(entries, AT, read_now)
    read = frozenset(f"0000999999-26-{one:06d}" for one in read_now)
    found = sec.standing_plan(before, evidence_as_of=AT, filed=filed, read_earlier=read)
    uncounted = before.model_copy(update={"unread": None})
    assert not sec.standing_plan(uncounted, evidence_as_of=AT, filed=filed, read_earlier=read)
    assert (found is not None) == stands
    assert not stands or said(found) == said(now)


@pytest.mark.parametrize(
    "url",
    [
        "https://efts.sec.gov/LATEST/search-index?q=%22x%22",
        "https://efts.sec.gov/LATEST/other?dateRange=custom",
        "https://efts.sec.gov.example.com/LATEST/search-index",
        "GOOD&ciks=1",
        "GOOD#x",
    ],
)
@pytest.mark.proves("alternative_evidence.only_the_searches_own_address_is_admitted")
def test_the_official_client_admits_the_search_in_its_one_form(url: str) -> None:
    """Control: the address this module writes passes, for a phrase with marks in it too."""
    good = sec.address(
        sec.MATERIAL_FORMS, (cik(1), cik(2)), "workers' pay & benefits",
        first=FIRST, last=LAST, start=100,
    )  # fmt: skip
    require_official_url(good)
    with pytest.raises(ValueError, match="non_official_url_rejected"):
        require_official_url(url.replace("GOOD", good))


@pytest.mark.proves("alternative_evidence.a_quoted_sentence_is_in_the_filing_letter_for_letter")
def test_a_sentence_counts_only_letter_for_letter() -> None:
    """The page's own words, across its tags and lines; a word changed or a hidden one does not."""
    page = (
        b"<html><head><style>labor shortage</style></head><body><ix:header>hidden words</ix:header>"
        b"<div>Costs rose. We face a <b>labor</b>&#160;shortage in\n our plants &amp; stores.</div>"
        b"<div>Sales grew.</div><p>Acme Inc. has filed under U.S. Customs rules on a labor "
        b"shortage in the U.S. No date is set.</p><p>Risks:</p><p>&#8226; prices;</p>"
        b"<p>&#8226;a labor shortage;</p><p>&#8226;a labor shortage;</p></body></html>"
    )
    text = sec.filing_text(page, html=True)
    sentence, second, point = sec.sentences(text, ("labor shortage", "shortage in"), limit=5)
    assert point == "\u2022a labor shortage;"
    assert sentence == "We face a labor shortage in our plants & stores."
    assert second.startswith("Acme Inc. has filed under U.S. Customs rules on a labor shortage in")
    assert sec.holds(text, sentence) and sec.holds(text, "We face a labor\nshortage")
    for wrong in ("We face a labour shortage", "hidden words", "We faced a labor shortage", " "):
        assert not sec.holds(text, wrong)


_ROWS = (
    "<table><tr><td></td><td></td></tr><tr><td></td><td>Year Ended December 31,</td></tr>"
    "<tr><td></td><td>2024</td><td>2025</td></tr>"
    "<tr><td>Nights Booked</td></tr><tr><td>Asia</td><td>61&nbsp;</td><td></td><td>70</td></tr>"
    "<tr><td>Bookings</td><td></td></tr>"
    "<tr><td>Asia</td><td>$</td><td>7,126&nbsp;</td><td></td><td>9&nbsp;</td><td>%</td></tr>"
    "<tr><td>Total</td><td>$</td><td>81,784</td></tr><tr><td>Revenue</td></tr>"
    "<tr><td>Asia</td><td>5</td></tr></table>"
)
_UNIT = "<p>Our metrics (in millions):</p><p>38</p>"
_HEADS = "Our metrics (in millions):\nYear Ended December 31,\n2024 | 2025\n"
_PAGES: dict[str, tuple[str, list[str]]] = {
    "a-row-that-names-others": (
        _UNIT + _ROWS,
        [f"{_HEADS}Bookings\nAsia | $ 7,126 | 9%\nTotal | $ 81,784"],
    ),
    "a-row-of-numbers": (
        (_UNIT + _ROWS).replace("Total", "Total bookings").replace(">Bookings<", ">Value<"),
        [f"{_HEADS}Value\nTotal bookings | $ 81,784"],
    ),
    "a-number-before-none": (
        "<p>We define bookings in Note 14. Bookings rose 12% in 2025.</p>",
        ["Bookings rose 12% in 2025.", "We define bookings in Note 14."],
    ),
    "a-point-under-its-heading": (
        "<p>For the Quarter Ended March 31, 2025</p><p>&#8226;Sales grew 2%.</p>"
        "<p>&#8226;Bookings fell 3%.</p>",
        ["For the Quarter Ended March 31, 2025\n\u2022Bookings fell 3%."],
    ),
    "a-table-that-lays-out-text": (
        "<table><tr><td>&#8226;</td><td><div>Bookings may fall.</div></td></tr></table>",
        ["Bookings may fall."],
    ),
}


@pytest.mark.proves("alternative_evidence.a_filings_number_is_told_with_its_heads")
@pytest.mark.parametrize("case", _PAGES, ids=str)
def test_a_number_is_told_with_its_period_and_its_unit(case: str) -> None:
    """Each in the filing's own letters, those with a number first."""
    page, wanted = _PAGES[case]
    body = f"<html><head><title>bookings</title></head><body>{page}</body></html>".encode()
    assert [one.words for one in sec.said_with(body, ("bookings",), html=True)] == wanted
    text = sec.filing_text(body, html=True)
    assert all(sec.holds(text, line.replace(" | ", " ")) for line in wanted[0].split("\n"))


@pytest.mark.proves("alternative_evidence.a_filings_number_is_told_with_its_heads")
def test_a_long_sentence_is_cut_around_the_words() -> None:
    """What is left out on either side is marked, and no word is cut in two."""
    body = ("word " * 200 + "bookings of $5 " + "word " * 200).encode()
    [said] = sec.said_with(body, ("bookings",), html=False)
    assert said.figure and "bookings of $5" in said.words and len(said.words) < 640
    assert said.words.startswith("\u2026 word") and said.words.endswith("word \u2026")


@pytest.mark.proves("alternative_evidence.a_filings_number_is_told_with_its_heads")
@pytest.mark.parametrize(
    ("years", "wanted"),
    [((), [6, 5, 1]), ((2024, 2025), [1, 2]), ((2020,), [])],
    ids=["the-newest-of-each-form", "the-years-as-first-filed", "a-year-of-none"],
)
def test_the_filings_opened_are_few_and_the_newest(years: tuple[int, ...], wanted: list) -> None:
    """One of each form comes before a second of one; a year's report is the one first filed."""
    ends = {1: date(2025, 12, 31), 2: date(2024, 12, 31), 3: date(2024, 12, 31)}
    rows = [
        filed(1, 1, form="10-K", day=date(2026, 2, 1)),
        filed(2, 1, form="10-K", day=date(2025, 2, 1)),
        filed(3, 1, form="10-K/A", day=date(2025, 4, 1)),
        filed(4, 1, form="8-K", day=date(2026, 5, 1), kind="EX-99.1"),
        filed(5, 1, form="10-Q", day=date(2026, 8, 1)),
        filed(6, 1, form="8-K", day=date(2026, 8, 1), kind="EX-99.1"),
    ]
    source = SmallSec(*(replace(one, period_end=ends.get(one.number)) for one in rows))
    asked = question(
        forms=("10-K", "10-Q", "8-K"), filed_from=date(2025, 1, 1), press_releases=True
    )
    search = sec.first_pages(begun(asked, [1]), lambda url, cap: source.get(url, maximum_bytes=cap))
    opened = sec.worth_opening(search, years)
    assert [int(accession[-6:]) for accession in opened] == wanted
    assert source.counts() == {"search": 1}


@pytest.mark.proves("alternative_evidence.a_filings_number_is_told_with_its_heads")
def test_the_lines_given_are_shared_among_the_filings() -> None:
    """Every filing's numbers come before any line without one."""
    said = {
        name: [sec.Said(f"{name}{at}", row=False, figure=at < 2) for at in range(3)]
        for name in ("a", "b")
    }
    assert sec.given(said, 5) == {"a": ["a0", "a1", "a2"], "b": ["b0", "b1"]}
    assert sec.given(said, 2) == {"a": ["a0"], "b": ["b0"]}


@pytest.mark.parametrize(
    "asked",
    [
        {"phrases": ('say "this"',)},
        {"phrases": ("ab",)},
        {"phrases": ("labor*",)},
        {"phrases": ("Labor shortage", "labor shortage")},
        {"filed_from": date(1999, 1, 1)},
        {"filed_from": LAST, "filed_to": FIRST},
        {"first_since": FIRST},
    ],
    ids=["quoted", "short", "wildcard", "twice", "before 2001", "backwards", "no time before"],
)
@pytest.mark.proves("alternative_evidence.a_filing_question_is_one_the_search_can_be_asked")
def test_a_question_the_search_cannot_be_asked_is_refused(asked: dict) -> None:
    with pytest.raises(ValueError, match="sec_search"):
        question(**asked)
