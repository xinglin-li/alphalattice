"""A question asked of a list's filings through the Host, to the sentences that answer it."""

import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.control.product_host.composition import filing_search_operations
from alphalattice.control.workspace_runtime.network_access import set_network_access
from alphalattice.evidence.alternative_evidence.sources import filing_search
from alphalattice.evidence.alternative_evidence.sources.admission import (
    OfficialSourceAdmission,
    admit_official_source,
)
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import SecEdgarSource
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from tests._support.sec_full_text_search import Filed, SmallSec

TEST_SOURCE = "src/alphalattice/control/product_host/composition/filing_search_operations.py"
DAY = date(2026, 11, 2)
QUESTION = {
    "phrases": ["labor shortage"],
    "companies": ["AAA", "BBB.A", "BBB.B", "CCC", "NONE"],
    "filed_from": "2026-10-01",
    "filed_to": "2026-12-23",
}


def _sec(*filed: Filed) -> SmallSec:
    tickers = {"AAA": "1", "BBB-A": "2", "BBB-B": "2", "CCC": "3"}
    return SmallSec(*filed, tickers=tickers)


def _filed(number: int, text: str, *, company: int | None = None) -> Filed:
    company = number if company is None else company
    return Filed(number, f"{company:010d}", f"COMPANY {company}", "10-Q", DAY, text)


def _open(live, source: SmallSec) -> None:
    live.operations.official_source = OfficialSourceAdmission(
        source=SecEdgarSource(source), network_consent=True, transport_origin="INJECTED"
    )


def _ask(live, operation: str, **fields):
    return live.operations.execute(
        PortfolioResearchOperationRequest(operation=operation, **fields), caller="HUMAN"
    )


def _quote(live, found, quotes):
    return _ask(live, "EVIDENCE_QUOTE", filing_search_id=found["search_id"], filing_quotes=quotes)


def _codes(answer) -> dict[str, str]:
    return {row["accession"]: row["failure_code"] for row in answer["refused"]}


@pytest.mark.proves("product_host.a_company_is_listed_for_its_filings_own_sentence")
def test_a_question_ends_in_companies_each_with_its_filings_sentence(live, monkeypatch) -> None:
    """The agent opens what the search found and names a sentence; the filing must hold it."""
    source = _sec(
        _filed(1, "Costs rose. We face a labor shortage in our plants. Sales grew."),
        _filed(2, "A labor shortage may come."),
    )
    _open(live, source)
    found = _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION)
    assert found["status"] == "FILINGS_FOUND", found
    first, second = sorted(found["filings"], key=lambda row: row["cik"])
    assert second["tickers"] == ["BBB.A", "BBB.B"], "share classes are one company"
    assert first["accepted_at"] == "2026-11-02T21:00:49+00:00"
    assert first["link"].startswith("https://www.sec.gov/Archives/edgar/data/1/")
    assert found["left_out"]["no_sec_number"] == ["NONE"]
    assert found["left_out"]["no_filing_in_the_span"] == ["CCC"]
    asked, joined = len(source.asked), []
    pages = filing_search.FilingSearch.documents.fget
    monkeypatch.setattr(
        filing_search.FilingSearch,
        "documents",
        property(lambda one: joined.append(1) or pages(one)),
    )
    assert _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION) == found
    assert len(source.asked) == asked, "the same question answers what was read"
    assert len(joined) == 3, "whether it is done, and its answer: not once a filing"

    here, there = first["accession"], second["accession"]
    opened = _quote(live, found, {here: None})
    [row] = opened["opened"]
    assert row["sentences"] == ["We face a labor shortage in our plants."]
    assert "Costs rose." in Path(row["file"]).read_text(encoding="utf-8")
    assert opened["companies"] == [] and opened["found_and_not_opened"] == ["BBB.A", "BBB.B"]
    assert opened["opened_of"] == {"opened": 1, "at_most": filing_search_operations.MAXIMUM_OPENED}

    quotes = {
        here: "We face a labour shortage in our plants.",
        there: "A labor shortage\nmay come.",
    }
    listed = _quote(live, found, quotes)
    [company] = listed["companies"]
    [filing] = company["filings"]
    assert (company["company"], company["tickers"]) == ("COMPANY 2", ["BBB.A", "BBB.B"])
    assert (filing["accession"], filing["sentence"]) == (there, "A labor shortage may come.")
    assert filing["link"] == second["link"] and filing["filed_on"] == "2026-11-02"
    assert _codes(listed) == {here: "evidence_search.sentence_not_in_filing"}
    listed = _quote(live, found, {here: row["sentences"][0]})
    assert {one["company"] for one in listed["companies"]} == {"COMPANY 1", "COMPANY 2"}
    assert source.counts() == {"registry": 1, "search": 2, "header": 2, "body": 2}


@pytest.mark.proves("product_host.a_company_is_listed_for_its_filings_own_sentence")
def test_a_sentence_is_checked_against_the_words_the_host_read(live) -> None:
    """A changed copy proves nothing, nor does one laid down for a filing never opened; the
    Host's own words, once changed, are read again."""
    source = _sec(
        _filed(1, "We face a labor shortage in our plants."),
        _filed(2, "A labor shortage may come."),
    )
    _open(live, source)
    found = _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION)
    here, there = (one.accession for one in source.filed)
    copy = Path(_quote(live, found, {here: None})["opened"][0]["file"])
    forged = "A labor shortage closed every plant we own."
    copy.write_text(forged, encoding="utf-8")
    copy.with_name(f"{there}.txt").write_text(forged, encoding="utf-8")
    listed = _quote(live, found, {here: forged, there: forged})
    assert set(_codes(listed).values()) == {"evidence_search.sentence_not_in_filing"}
    assert listed["companies"] == [] and source.counts()["body"] == 2
    kept = live.workspace / "runtime" / "filing-searches" / found["search_id"] / f"{here}.txt"
    kept.write_text(forged, encoding="utf-8")
    listed = _quote(live, found, {here: forged})
    assert _codes(listed) == {here: "evidence_search.sentence_not_in_filing"}
    assert source.counts()["body"] == 3 and listed["opened_of"]["opened"] == 2
    _quote(live, found, {here: None})
    assert copy.read_text(encoding="utf-8") == "We face a labor shortage in our plants.\n"


@pytest.mark.parametrize("after", ["the same", "revised"])
@pytest.mark.proves("product_host.a_company_is_listed_for_its_filings_own_sentence")
def test_a_filing_read_again_is_held_to_the_sentence_named_from_it(live, after: str) -> None:
    """The Host's own words are lost. What the SEC then sends holds the sentence, or takes it off
    the list by its filing's name."""
    source = _sec(_filed(1, "We face a labor shortage in our plants. Costs rose."))
    _open(live, source)
    found = _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION)
    [here], said = (
        [one.accession for one in source.filed],
        "We face a labor shortage in our plants.",
    )
    assert len(_quote(live, found, {here: said})["companies"]) == 1
    kept = live.workspace / "runtime" / "filing-searches" / found["search_id"] / f"{here}.txt"
    kept.unlink()
    text = "Costs rose. We face a labor shortage in our plants." if after == "the same" else "None."
    source.filed = (_filed(1, text),)
    listed = _quote(live, found, {here: None})
    held = after == "the same"
    assert [row["filings"][0]["sentence"] for row in listed["companies"]] == [said] * held
    gone = {"accession": here, "company": "COMPANY 1", "sentence": said}
    assert listed["withdrawn"] == [gone] * (not held)


@pytest.mark.proves("product_host.a_company_is_listed_for_its_filings_own_sentence")
def test_two_calls_at_once_keep_both_sentences(live) -> None:
    """While one call waits for the SEC another names a sentence of a filing already open."""
    source = _sec(*(_filed(n, f"A labor shortage in {n} plants.", company=1) for n in (1, 2)))
    _open(live, source)
    found = _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION)
    one, two = (filing.accession for filing in source.filed)
    said = "A labor shortage in {} plants."
    _quote(live, found, {one: None})
    source.meanwhile = lambda: _quote(live, found, {one: said.format(1)})
    listed = _quote(live, found, {two: said.format(2)})
    [company] = listed["companies"]
    assert {row["accession"] for row in company["filings"]} == {one, two}, "one row a company"
    assert listed["found_and_not_opened"] == []


@pytest.mark.proves("product_host.a_company_is_listed_for_its_filings_own_sentence")
def test_the_last_opening_goes_to_one_of_two_calls(live, monkeypatch) -> None:
    """A call that waited for the SEC client while another opened the last filing reads nothing."""
    monkeypatch.setattr(filing_search_operations, "MAXIMUM_OPENED", 1)
    source = _sec(*(_filed(n, "A labor shortage may come.", company=1) for n in (1, 2)))
    _open(live, source)
    found = _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION)
    one, two = (filing.accession for filing in source.filed)
    admitted = live.operations.official_source

    class Waited(SimpleNamespace):
        """The client, had only after the other call is through with it."""

        @property
        def source(self) -> SecEdgarSource:
            live.operations.official_source = admitted
            if "body" not in source.counts():
                assert len(_quote(live, found, {two: None})["opened"]) == 1
            return admitted.source

    live.operations.official_source = Waited(refusal_code=None)
    listed = _quote(live, found, {one: None})
    assert _codes(listed) == {one: "evidence_search.enough_filings_opened"}
    assert source.counts()["body"] == 1 and listed["opened_of"] == {"opened": 1, "at_most": 1}
    assert listed["found_and_not_opened"] == [], "a company with a filing opened is not unopened"


@pytest.mark.proves("product_host.a_company_is_listed_for_its_filings_own_sentence")
def test_only_a_filing_the_search_answered_with_is_opened(live, monkeypatch) -> None:
    """One cut from a long answer has no moment accepted: it is counted, and never opened."""
    monkeypatch.setattr(filing_search, "MAXIMUM_FILINGS", 1)
    source = _sec(*(_filed(n, "A labor shortage may come.") for n in (1, 2)))
    _open(live, source)
    found = _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION)
    [shown] = found["filings"]
    [cut] = {one.accession for one in source.filed} - {shown["accession"]}
    assert found["filings_not_shown"] == 1
    assert _codes(_quote(live, found, {cut: None})) == {cut: "evidence_search.filing_not_in_search"}
    assert "body" not in source.counts()


@pytest.mark.proves("product_host.a_filing_search_refuses_by_name_and_keeps_what_it_read")
def test_a_search_that_cannot_be_read_is_refused_by_name(live) -> None:
    """No consent, an unknown list, a silent SEC and a changed answer: each says so, and a search
    asked again hours after the SEC was silent spends nothing on the pages it holds; one that was
    answered while its span was open is read anew by then."""

    def refused(**asked) -> str:
        return _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION | asked)["failure_code"]

    goals, noon = live.operations.goals, datetime(2026, 12, 24, 12, tzinfo=UTC)
    goals.clock = lambda: noon
    assert refused() == "evidence_search.source_not_open"  # the workspace's own consent: none
    source = _sec(*(_filed(n, "A labor shortage may come.") for n in (1, 2)))
    _open(live, source)
    assert refused(companies="SP500") == "evidence_search.list_unknown"
    assert refused(phrases=["labor*"]).startswith("evidence_search.question_invalid")
    assert source.asked == []
    source.fail_at = {3, 4, 5}
    assert refused() == "evidence_search.sec_did_not_answer"
    source.fail_at = set()
    goals.clock = lambda: noon + timedelta(hours=2)
    found = _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION)
    assert found["status"] == "FILINGS_FOUND" and source.counts()["registry"] == 1
    again = _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION)
    assert again["search_id"] != found["search_id"] and source.counts()["registry"] == 2
    changed = QUESTION | {"filed_from": "2026-10-02"}
    source.search = lambda _url: []
    code = _ask(live, "EVIDENCE_SEARCH", filing_question=changed)["failure_code"]
    assert code == "alternative_evidence.sec_search_form_changed"


@pytest.mark.proves("product_host.a_filing_search_spends_the_reviews_own_sec_client")
def test_a_search_borrows_the_reviews_client_and_waits_its_turn(live) -> None:
    """One SEC client a workspace: the review's, its campaign's budget spent by a search too."""
    workspace, now = live.workspace, live.clock()
    consent = {"network_consent": True, "campaign_id": "one", "maximum_total_attempts": 5}
    consent |= {"maximum_total_response_bytes": 10**8, "maximum_body_resources": 1}
    consent |= {"maximum_document_bytes": 10**7, "now": now}
    review, source = live.operations.review, _sec(_filed(1, "A labor shortage may come."))
    set_network_access(workspace, enabled=True, now=now)
    admission = admit_official_source(
        workspace_root=workspace, environment={"SEC_USER_AGENT": "QA qa@example.com"}, **consent
    )
    ledger = admission.campaign_ledger
    client = SecEdgarSource(source, ledger=ledger, maximum_body_resources=1)
    review.official_source = lambda: replace(admission, source=client)
    try:
        with review._source_turn:
            busy = _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION)
        assert busy["failure_code"] == "evidence_search.source_in_use"
        found = _ask(live, "EVIDENCE_SEARCH", filing_question=QUESTION)
        assert found["status"] == "FILINGS_FOUND", found
        client.body_resources.add("another filing, read by a review")
        spent = _quote(live, found, {found["filings"][0]["accession"]: None})
        assert spent["refused"][0]["failure_code"] == "evidence_search.budget_spent"
    finally:
        admission.source.close()


@pytest.mark.proves("product_host.an_idle_release_waits_for_a_source_outside_every_lock")
def test_an_idle_release_and_a_call_with_the_source_both_end(live) -> None:
    """The call reads the review meanwhile and ends first; the one composed for it stands on its own
    runtime, and the released one's is given back after the call, ten times. One that cannot be
    composed closes its source under no lock either."""
    operations, compose = live.operations, live.operations.review_factory
    admitted: list[SecEdgarSource] = []
    closing, closed, runtimes = threading.Event(), [], []

    def admit() -> OfficialSourceAdmission:
        admitted.append(source := SecEdgarSource(_sec()))
        source.close = lambda: closed.append(source)
        return OfficialSourceAdmission(
            source=source, network_consent=True, transport_origin="INJECTED"
        )

    def composed():
        assert runtimes == [], "composed on a runtime about to be closed"
        runtimes.append(object())
        review = compose()
        review.official_source, close = admit, review.close_source
        review.close_source = lambda held=False: (held or closing.set(), close(held=held))
        return review

    def call() -> tuple[object, Future[object]]:
        """Hold the source until the idle release waits for it, and ask for the review then."""
        with operations.sec_source():
            released = pool.submit(operations.release_idle_review, runtimes.pop)
            assert closing.wait(20)
            assert not released.done() and closed == admitted[:-1]
            return operations.review, released

    def broken():
        review = composed()
        review.evidence_task_adapter = SimpleNamespace()  # one with no runtime to bind
        return review

    operations.review_factory = broken
    with pytest.raises(AttributeError, match="runtime"):
        _ = operations.review
    assert closing.is_set() and runtimes.pop() is not None
    operations.review_factory = composed
    with ThreadPoolExecutor(max_workers=2) as pool:
        for _turn in range(10):
            closing.clear()
            before, runtime = operations.review, runtimes[0]
            after, released = pool.submit(call).result(20)
            assert released.result(20) is runtime and closed == admitted
            assert after is not before and operations.review is after
            assert len(runtimes) == 1 and runtimes[0] is not runtime
