"""A question asked of a list's filings through the Host, or of one company's own, to the sentences
that answer it."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from alphalattice.control.product_host.composition import data_question, filing_search_operations
from alphalattice.control.product_host.composition.operation_route_families import (
    WorkspaceOperationCall,
)
from alphalattice.control.product_host.composition.portfolio_research_operations import (
    PortfolioResearchOperations,
)
from alphalattice.control.workspace_runtime.network_access import set_network_access
from alphalattice.evidence.alternative_evidence.sources import admission, filing_search
from alphalattice.evidence.alternative_evidence.sources.admission import (
    DEFAULT_SOURCE_CONSENT,
    REVOKED,
    HeldOfficialTransport,
    OfficialSourceAdmission,
    admit_official_source,
    evidence_source_consent,
    record_evidence_source_consent,
)
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import SecEdgarSource
from alphalattice.interface.local_application.answers import ANSWERS
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    RequestProvenance,
)
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from tests._support.sec_full_text_search import Filed, SmallSec
from tests.integration.market_data_ops.runtime.test_asked_names import NOW
from tests.integration.product_host.composition.test_data_question import (
    _ALLOWED,
    _OFF,
    _host,
    workspace,
)

__all__ = ["workspace"]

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


ROCKET = "0001819994"
_filing = partial(Filed, cik=ROCKET, company="Rocket Lab Corp")
BACKLOG = "Our backlog was $1.1 billion."


@pytest.fixture
def small_sec(monkeypatch: pytest.MonkeyPatch) -> SmallSec:
    """A small SEC behind the product's own client, whose permission is asked at every request."""
    monkeypatch.delenv("ALPHALATTICE_NETWORK_DISABLED", raising=False)
    source = SmallSec(_filing(1, form="10-Q", filed_on=date(2026, 7, 30), text=BACKLOG))

    def answer(request: httpx.Request) -> httpx.Response:
        served = source.get(str(request.url), maximum_bytes=32_000_000)
        kind = {"Content-Type": served.content_type}
        return httpx.Response(200, content=served.content, headers=kind)

    def client(admitted: Any, **given: Any) -> HeldOfficialTransport:
        wire, wait = httpx.MockTransport(answer), lambda _seconds: source.waits()
        return HeldOfficialTransport(admitted, transport=wire, sleeper=wait, **given)

    monkeypatch.setattr(admission, "HeldOfficialTransport", client)
    return source


def _asked(host: SimpleNamespace, *, caller: str = "HUMAN", **fields: Any) -> dict[str, Any]:
    request = PortfolioResearchOperationRequest(operation="EVIDENCE_SEARCH", **fields)
    answer = filing_search_operations.route(WorkspaceOperationCall(host, request, caller))
    if "failure_code" not in answer:
        ANSWERS["EVIDENCE_SEARCH"].model_validate(answer)
    return answer


_backlog = partial(_asked, companies=("RKLB",), filing_phrases=("backlog",))


def _agreed(actor: str) -> Callable[..., None]:
    def recorded(folder: Path, _host: Any, _patch: pytest.MonkeyPatch) -> None:
        set_network_access(folder, enabled=True, now=NOW)
        consent = replace(DEFAULT_SOURCE_CONSENT, actor=actor)
        record_evidence_source_consent(folder, consent)

    return recorded


_CASES = {name: case for name, case in _ALLOWED.items() if name != "a-source-that-is-asked-for"} | {
    "filings-agreed-to": (_agreed("HUMAN"), "PERSON"),
    "filings-stopped": (_agreed(REVOKED), _OFF),
    "a-consent-that-does-not-read": (_agreed("UNREADABLE"), _OFF),
}


@pytest.mark.proves("product_host.a_companys_filings_are_read_under_its_question_alone")
@pytest.mark.parametrize("case", _CASES, ids=str)
def test_a_question_that_names_a_company_is_the_yes_to_its_filings(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, small_sec: SmallSec, case: str
) -> None:
    """For that answer alone: no consent is written, and the person's own off, their stop, their
    earlier no and whatever does not read stand above it, with nothing sent."""
    host, (arrange, wanted) = _host(workspace, None), _CASES[case]
    arrange(workspace, host, monkeypatch)
    before = evidence_source_consent(workspace)
    answer = _backlog(host)
    assert evidence_source_consent(workspace) == before
    if wanted == _OFF:
        assert answer["failure_code"] == "evidence_search.source_not_open"
        assert not small_sec.asked and "network_use" not in answer
        return
    assert answer["filings"][0]["sentences"] == [BACKLOG]
    whose = "PERSON" if case == "filings-agreed-to" else "ASKED"
    assert answer["network_use"]["under"] == whose
    assert answer["network_use"]["words"] == (
        "The SEC's filings of RKLB were searched just now, and the text of 1 was read."
    )


@pytest.mark.proves("product_host.a_companys_filings_are_read_under_its_question_alone")
def test_a_question_of_a_list_and_a_stop_meanwhile_are_not_covered(
    workspace: Path, small_sec: SmallSec
) -> None:
    """Where one company's question reads, a list's still waits for the person's yes; and a stop
    that comes between two requests ends the answer before the next one."""
    host = _host(workspace, None)
    host.official_source = host.review.official_source = None
    host.sec_source = partial(PortfolioResearchOperations.sec_source, host)
    assert _backlog(host)["status"] == "SENTENCES_FOUND"
    small_sec.asked.clear()
    days = {"filed_from": "2026-07-01", "filed_to": "2026-08-01"}
    listed = {"phrases": ["backlog"], "companies": ["RKLB"], **days}
    assert _asked(host, filing_question=listed)["failure_code"] == "evidence_search.source_not_open"
    assert not small_sec.asked
    small_sec.meanwhile = lambda: set_network_access(workspace, enabled=False, now=NOW)
    assert _backlog(host)["failure_code"] == "evidence_search.source_not_open"
    assert small_sec.counts() == {"search": 1}


@pytest.mark.proves("product_host.a_companys_filings_are_read_under_its_question_alone")
@pytest.mark.parametrize(
    ("failing", "sent"),
    [((), {"search": 1}), ((2,), {"search": 1, "body": 1}), (None, {"search": 1, "body": 1})],
    ids=["a-wait-for-its-turn", "a-wait-to-try-again", "what-was-read-last"],
)
def test_a_stop_that_comes_meanwhile_holds_the_request_and_the_answer(
    workspace: Path, small_sec: SmallSec, failing: tuple[int, ...] | None, sent: dict[str, int]
) -> None:
    """The person's setting is read as each request leaves, not only when it was asked for, and
    once more before what the last one brought is told."""

    def stops() -> None:
        if len(small_sec.asked) == sum(sent.values()):
            set_network_access(workspace, enabled=False, now=NOW)
        elif failing is None:
            small_sec.meanwhile = stops

    if failing is None:
        small_sec.meanwhile = stops
    else:
        small_sec.fail_at, small_sec.waits = set(failing), stops
    answer = _backlog(_host(workspace, None))
    assert answer["failure_code"] == "evidence_search.source_not_open"
    assert small_sec.counts() == sent


@pytest.mark.proves("product_host.a_companys_filings_are_read_under_its_question_alone")
@pytest.mark.parametrize(
    ("caller", "reading"),
    [("AGENT", True), ("SERVICE_AUTOMATION", False)],
    ids=["a-session-that-reads", "the-service-itself"],
)
def test_who_asks_no_question_of_their_own_reads_no_filing(
    workspace: Path, small_sec: SmallSec, caller: str, reading: bool
) -> None:
    """Their answer names the command for the person's own terminal."""
    given = REQUEST_PROVENANCE.set(RequestProvenance(reads_only=reading))
    try:
        answer = _backlog(_host(workspace, None), caller=caller)
    finally:
        REQUEST_PROVENANCE.reset(given)
    assert answer["failure_code"] == data_question.READS_ONLY and not small_sec.asked
    assert answer["command"] == "alphalattice evidence search RKLB --phrase backlog"


def _table(*rows: str) -> str:
    """A table as a filing writes it: a column of its own for each sign, and a first row of none."""
    cells = ("".join(f"<td>{one}</td>" for one in row.split("|")) for row in ("||", *rows))
    return f"</p><table>{''.join(f'<tr>{row}</tr>' for row in cells)}</table><p>"


def _airbnb(number: int, year: int, nights: str, value: str) -> Filed:
    unit = "The following table summarizes our key business metrics (in millions):"
    rows = _table(
        f"|{year - 1}|{year}",
        f"<div>Nights and Experiences Booked</div>|1&nbsp;||{nights}&nbsp;|",
        f"Gross Booking Value|$|1&nbsp;||$|{value}&nbsp;|",
    )
    text = f"{unit}</p><p>38</p>{rows}"
    ends = date(year, 12, 31)
    return Filed(
        number, "0001559720", "Airbnb, Inc.", "10-K", date(year + 1, 2, 15), text, period_end=ends
    )


_AIRBNB = [
    _airbnb(1, 2021, "300.6", "46,877"),
    _airbnb(2, 2022, "393.7", "63,212"),
    _airbnb(3, 2023, "448.2", "73,252"),
    _airbnb(4, 2024, "492", "81,784"),
]
_MICROSOFT = Filed(
    1,
    "0000789019",
    "MICROSOFT CORP",
    "10-K",
    date(2024, 7, 30),
    "Human capital matters. As of June 30, 2024, we employed approximately 228,000 people on a "
    "full-time basis, 126,000 in the U.S. and 102,000 internationally. See Note 7.",
    period_end=date(2024, 6, 30),
)
_CLOUDFLARE = Filed(
    1,
    "0001477333",
    "Cloudflare, Inc.",
    "10-K",
    date(2025, 2, 20),
    "Our channel partners are listed in Note 14."
    + _table(
        "|Year Ended December 31,",
        "|2024||2023",
        "|(dollars in thousands)",
        "|Amount||Percentage<br>of Revenue||Amount||Percentage<br>of Revenue",
        "<div>Channel partners</div>|$|337,394&nbsp;|||20&nbsp;|%||$|202,404&nbsp;|||16&nbsp;|%",
        "<div>Direct customers</div>|1,332,232&nbsp;|||80&nbsp;|%||1,094,341&nbsp;|||84&nbsp;|%",
    ),
    period_end=date(2024, 12, 31),
)
_FLOOR = Filed(
    1,
    "0001507079",
    "Floor & Decor Holdings, Inc.",
    "8-K",
    date(2025, 2, 20),
    "For the Fiscal Quarter Ended December 26, 2024</p><p>&#8226;Net sales of $1,107.4 million "
    "increased 5.7%.</p><p>&#8226;Comparable store sales decreased 0.8%.</p><p>For the Fiscal Year "
    "Ended December 26, 2024</p><p>&#8226;Comparable store sales decreased 7.1%.",
    kind="EX-99.1",
)
_PAPER: dict[str, tuple[list[Filed], dict[str, Any], list[list[str]]]] = {
    "a-rate-over-three-years": (
        _AIRBNB,
        {"companies": ("ABNB",), "filing_phrases": ("gross booking value",)}
        | {"filing_years": (2022, 2023, 2024)},
        [["2023 | 2024", "Gross Booking Value | $ 1 | $ 81,784"], ["$ 73,252"], ["$ 63,212"]],
    ),
    "a-value-a-night": (
        _AIRBNB,
        {"companies": ("ABNB",), "filing_years": (2024,)}
        | {"filing_phrases": ("gross booking value", "nights and experiences booked")},
        [["(in millions)", "Nights and Experiences Booked | 1 | 492", "$ 81,784"]],
    ),
    "a-count-in-a-sentence": (
        [_MICROSOFT],
        {"companies": ("MSFT",), "filing_phrases": ("full time",), "filing_years": (2024,)},
        [["228,000 people on a full-time basis, 126,000 in the U.S. and 102,000"]],
    ),
    "a-share-in-a-table": (
        [_CLOUDFLARE],
        {"companies": ("NET",), "filing_phrases": ("channel partners",), "filing_years": (2024,)},
        [["Year Ended December 31,\n2024 | 2023\n(dollars in thousands)", "$ 337,394 | 20%"]],
    ),
    "a-quarter-in-a-press-release": (
        [_FLOOR],
        {"companies": ("FND",), "filing_phrases": ("comparable store sales",)},
        [
            [
                "Quarter Ended December 26, 2024\n\u2022Comparable store sales decreased 0.8%.",
                "Year Ended December 26, 2024\n\u2022Comparable store sales decreased 7.1%.",
            ]
        ],
    ),
}
"""Questions on a company's own number, the SEC's answers in the form these filings have, and what
the answer must hold of each filing it opens."""


@pytest.mark.proves("product_host.one_call_quotes_what_a_companys_filings_say")
@pytest.mark.parametrize("case", _PAPER, ids=str)
def test_a_companys_own_number_is_quoted_in_one_call(
    workspace: Path, small_sec: SmallSec, case: str
) -> None:
    """Each number comes with its period, its unit and the filing it stands in, for as many reads
    as there are phrases and filings opened."""
    filed, asked, wanted = _PAPER[case]
    small_sec.filed = tuple(filed)
    host = _host(workspace, None)
    named = {"ABNB": "0001559720", "MSFT": "0000789019", "NET": "0001477333", "FND": "0001507079"}
    host.review.registry.entries = [
        SimpleNamespace(ticker=symbol, legal_name=symbol, cik=cik) for symbol, cik in named.items()
    ]
    host.goals.clock = lambda: NOW.replace(year=2025, month=7)
    answer = _asked(host, **asked)
    assert answer["status"] == "SENTENCES_FOUND", answer
    assert small_sec.counts() == {"search": len(asked["filing_phrases"]), "body": len(wanted)}
    assert len(answer["filings"]) == len(wanted)
    for filing, words in zip(answer["filings"], wanted, strict=True):
        said = "\n".join(filing["sentences"])
        assert all(one in said for one in words), said
        assert filing["link"].startswith("https://www.sec.gov/Archives/edgar/data/")
    kept = [one.name for one in (workspace / "runtime").glob("*")]
    assert "filing-searches" not in kept, "nothing of the filings' text is kept"


_ASKED_WRONG: dict[str, tuple[dict[str, Any], str]] = {
    "two-companies": (
        {"companies": ("RKLB", "ABNB"), "filing_phrases": ("backlog",)},
        "evidence_search.one_company",
    ),
    "no-company": ({"filing_phrases": ("backlog",)}, "evidence_search.one_company"),
    "no-words": ({"companies": ("RKLB",)}, "evidence_search.question_invalid"),
    "a-year-to-come": (
        {"companies": ("RKLB",), "filing_phrases": ("backlog",), "filing_years": (2027,)},
        "evidence_search.question_invalid",
    ),
    "a-company-nobody-knows": (
        {"companies": ("Some Private Firm",), "filing_phrases": ("backlog",)},
        "asked_names.no_such_company",
    ),
    "a-name-of-two": (
        {"companies": ("Alphabet",), "filing_phrases": ("backlog",)},
        "asked_names.several_fit",
    ),
}


@pytest.mark.proves("product_host.one_call_quotes_what_a_companys_filings_say")
@pytest.mark.parametrize("case", _ASKED_WRONG, ids=str)
def test_a_question_of_no_one_company_is_refused_by_name(
    workspace: Path, small_sec: SmallSec, case: str
) -> None:
    """Nothing is searched for it; where two companies fit a name, both are told."""
    asked, code = _ASKED_WRONG[case]
    answer = _asked(_host(workspace, None), **asked)
    assert answer["failure_code"] == code and not small_sec.asked
    fits = "GOOGL (Alphabet Inc.), GOOG (Alphabet Inc.)" in answer.get("detail", "")
    assert fits == (case == "a-name-of-two")


@pytest.mark.proves("product_host.one_call_quotes_what_a_companys_filings_say")
def test_a_company_that_does_not_say_it_is_told_so(workspace: Path, small_sec: SmallSec) -> None:
    """No sentence is made up: words no filing holds, a year whose annual report lacks them and an
    SEC that does not answer are each told as that, with why another word may be held."""
    host = _host(workspace, None)
    nothing = _asked(host, companies=("RKLB",), filing_phrases=("paid members",))
    assert nothing["status"] == "NO_SENTENCE_FOUND" and nothing["filings"] == []
    assert "next_action" not in nothing and "another word" in nothing["claim_limit"]
    small_sec.fail_at = {len(small_sec.asked) + again for again in (1, 2, 3)}
    assert _backlog(host)["failure_code"] == "evidence_search.sec_did_not_answer"
    ends = date(2025, 12, 31)
    small_sec.filed = (_filing(2, form="10-K", filed_on=date(2026, 2, 26), text=BACKLOG),)
    small_sec.filed = (replace(small_sec.filed[0], period_end=ends),)
    some = _asked(
        host, companies=("rocket lab",), filing_phrases=("backlog",), filing_years=(2024, 2025)
    )
    assert [one["period_end"] for one in some["filings"]] == ["2025-12-31"]
    assert some["left_out"] == {"years_with_no_report_that_says_it": [2024]}
