"""Which published review the Workbench's review pages open, and the filings they show behind it."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest

from alphalattice.control.product_host.composition import committee, workbench_review
from alphalattice.control.product_host.composition.workbench_review import read_workbench_review
from alphalattice.evidence.alternative_evidence.documents.contracts import DocumentRejectionCode
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import (
    BookSelector,
    PortfolioEvidenceReviewError,
)
from tests._support.identity_fixtures import fixture_digest
from tests._support.listed_company import CHINESE, ENGLISH, reviewer

TEST_SOURCE = "src/alphalattice/control/product_host/composition/workbench_review.py"
NOW = datetime(2026, 12, 22, tzinfo=UTC)
TASKS = {"mon": UUID(int=1), "tue": UUID(int=2)}


def _selector(day):
    book = fixture_digest(f"the book of {day}")
    return BookSelector(
        update_task_id=TASKS[day],
        update_publication_hash=book,
        position_basis="CONDITIONAL_ESTIMATE",
    )


def _update(day, session, final=True):
    book = _selector(day).request_fields()
    said = {"positions_session": session, "final_delivery": final}
    said["recorded_at"] = f"{session}T12:00:00+00:00"
    return {"kind": "CONTINUOUS_UPDATE", "book": book, **said}


def _reviewed(day, name):
    return {
        "kind": "CRO_REVIEW",
        "book": _selector(day).request_fields(),
        "review_publication_hash": name,
    }


def _lost(kind, admitted=None, ended=None):
    """A record History could not read, as it lists one: a Task's says when it was admitted, and
    when it ended once it has."""
    at = {} if admitted is None else {"recorded_at": f"{admitted}T18:00:00+00:00", "ended_at": None}
    if ended is not None:
        at["ended_at"] = f"{ended}T18:00:00+00:00"
    return {"kind": kind, "failure_code": f"store.lost_{kind.lower()}", **at}


# the newest recorded first, as History lists them: Monday's was reviewed again on Wednesday
LISTED = [
    _reviewed("mon", "mon again"),
    _reviewed("tue", "tue"),
    _reviewed("mon", "mon first"),
    _update("tue", "2026-12-15"),
    _update("mon", "2026-12-14"),
]


class _nothing_held:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None


def _subject(day):
    """The update subject by which a review, or a book opened by its selector, says whose it is."""
    return SimpleNamespace(update_task_id=TASKS[day], update_publication_hash=day)


def _host(listed, opened, *, now=NOW, opens=NOW + timedelta(hours=1), published=NOW, at_work=()):
    """A Host whose review store answers any name with a review of Monday's book, over what
    History lists; each book it opens says its own day. The review's Evidence ran out a minute
    before `NOW`."""

    def read(name):
        opened.append(name)
        sealed = dict.fromkeys(("report_hash", "result_hash", "book_authority"))
        document = SimpleNamespace(
            model_dump=lambda mode: {},
            update_subject=_subject("mon"),
            experiment_subject=None,
            published_at=published,
            **sealed,
        )
        expires = SimpleNamespace(
            model_dump=lambda mode: {},
            evidence_as_of=NOW - timedelta(days=1),
            evidence_expires_at=NOW - timedelta(minutes=1),
        )
        return SimpleNamespace(
            publication=document, dossier=document, recommendation=expires, receipt=document
        )

    schedule = SimpleNamespace(entry_open_at=opens)
    review = reviewer(
        review_publications=SimpleNamespace(read=read),
        _selector_for_dossier=lambda _dossier: _selector("mon"),
    )

    def opened_day(book):
        return SimpleNamespace(
            book=SimpleNamespace(
                update_positions=SimpleNamespace(schedule=schedule),
                update_subject=_subject(
                    next(d for d, t in TASKS.items() if t == book.update_task_id)
                ),
                **dict.fromkeys(("experiment_subject", "report_hash", "result_hash", "authority")),
            )
        )

    return SimpleNamespace(
        dispatcher=SimpleNamespace(serving_request=_nothing_held, clock=lambda: now),
        goals=SimpleNamespace(store=None),
        workspace_session=SimpleNamespace(workspace=None),
        review=review,
        _published_day=opened_day,
        readbacks=SimpleNamespace(read=lambda _key, compose: compose()),
        todays={},
        activations=SimpleNamespace(running=lambda: [one.partition("#")[0] for one in at_work]),
        workspace_manifest=SimpleNamespace(
            decision_updates=[
                SimpleNamespace(strategy_package_id=one.partition("#")[0], checkpoint_hash=one)
                for one in at_work
            ]
        ),
        _research_history=lambda: SimpleNamespace(
            checkpoint=lambda named: SimpleNamespace(
                history_hash=named,
                activated_at=NOW + timedelta(days=[*at_work, named].index(named)),
            ),
            listing=lambda limit: {
                "entries": [row for row in listed if "failure_code" not in row],
                "blocked_entries": [row for row in listed if "failure_code" in row],
            },
        ),
    )


@pytest.fixture
def composed(monkeypatch):
    """The page's composer, told apart from which review it is given and what is read beside it."""
    seen = []

    def reading(_application, _view, _day, closed, _names):
        seen.append(closed)

    monkeypatch.setattr(workbench_review, "review_reading", reading)
    monkeypatch.setattr(workbench_review, "company_names", lambda *_: ENGLISH)
    verdict = {"word": "passed_limited", "slots": {}, "tone": "good"}
    page = {
        "verdict": verdict,
        "holdings": [
            {"ticker": ticker, "name": name, "kind": "quiet"} for ticker, name in ENGLISH.items()
        ],
        "watch": [
            {"ticker": ticker, "tickers": [ticker], "name": name, "line": "", "on": ""}
            for ticker, name in ENGLISH.items()
        ],
        "risks": [
            {"tickers": [*ENGLISH], "names": [*ENGLISH.values()], "serious": False, "stances": []}
        ],
        "filings": {},
    }
    monkeypatch.setattr(workbench_review, "review_page", lambda _review, _reading: page)
    monkeypatch.setattr(committee, "published_floor", lambda *_: None)
    return seen


@pytest.mark.proves("product_host.the_review_pages_open_the_review_asked_for")
@pytest.mark.parametrize(
    ("listed", "asked", "shown"),
    [
        (LISTED, {}, "tue"),
        (LISTED, _selector("mon").request_fields(), "mon again"),
        (LISTED, {"review_publication_hash": "mon first"}, "mon first"),
        (
            LISTED,
            _selector("mon").request_fields() | {"review_publication_hash": "mon first"},
            "mon first",
        ),
        (LISTED[2:], _selector("tue").request_fields(), None),
        ([_update("mon", "2026-12-14")], {}, None),
        ([_reviewed("mon", "alone")], {}, "alone"),
        ([*LISTED[2:], _lost("CRO_REVIEW")], {}, "store.lost_cro_review"),
        ([*LISTED, _lost("CRO_REVIEW")], {}, "tue"),
        (
            [*LISTED[2:], _lost("CRO_REVIEW")],
            _selector("tue").request_fields(),
            "store.lost_cro_review",
        ),
        ([*LISTED, _lost("CRO_REVIEW")], _selector("mon").request_fields(), "mon again"),
        (
            [*LISTED, _lost("portfolio_decision_update", "2026-12-16")],
            {},
            "store.lost_portfolio_decision_update",
        ),
        ([*LISTED, _lost("portfolio_decision_update", "2026-12-14", "2026-12-14")], {}, "tue"),
        (
            [*LISTED, _lost("portfolio_decision_update", "2026-12-14", "2026-12-16")],
            {},
            "store.lost_portfolio_decision_update",
        ),
        (
            [*LISTED, _lost("portfolio_decision_update", "2026-12-14")],
            {},
            "store.lost_portfolio_decision_update",
        ),
    ],
    ids=[
        *("the latest day", "a book's newest", "one named", "one named with its book"),
        *("a day not reviewed", "none", "no day"),
        *("the latest day's cannot be read", "another day's cannot be read"),
        *("the book's cannot be read", "another book's cannot be read"),
        *("a later update cannot be read", "one that had ended before cannot be read"),
        *("one that ended after cannot be read", "one that still runs cannot be read"),
    ],
)
def test_the_review_asked_for_is_the_one_opened(composed, listed, asked, shown):
    """With nothing named it is the latest holding day's, never the one recorded last."""
    opened = []
    if str(shown).startswith("store."):  # never another review in its place, nor none
        with pytest.raises(ValueError, match=shown):
            read_workbench_review(_host(listed, opened), {k: [v] for k, v in asked.items()})
        return
    answer = read_workbench_review(_host(listed, opened), {k: [v] for k, v in asked.items()})
    if shown is None:
        assert answer == {"status": "NOT_REVIEWED", "selector": asked or None} and not opened
        return
    assert opened == [shown] and answer["publication"] == shown
    assert answer["selector"] == _selector("mon").request_fields()
    assert (answer["entry_passed"], answer["expired"]) == (False, True)


@pytest.mark.proves("product_host.the_review_pages_open_the_review_asked_for")
@pytest.mark.parametrize(
    ("at_work", "shown"),
    [(("old", "new"), "mon again"), (("old#2", "new"), "tue"), (("old#2",), None)],
    ids=["the one at work longest", "one put to work again", "the only one, with no day yet"],
)
def test_the_review_with_nothing_named_is_of_a_strategy_at_work(composed, at_work, shown):
    """By its account: Monday's day is `old`'s, and none of its second account's."""
    opened, of = [], {"mon": "old", "tue": "new"}
    days = {str(_selector(day).request_fields()): one for day, one in of.items()}
    listed = [
        row
        if row["kind"] == "CRO_REVIEW"
        else row | dict.fromkeys(("strategy_package_id", "checkpoint_hash"), days[str(row["book"])])
        for row in LISTED
    ]
    answer = read_workbench_review(_host(listed, opened, at_work=at_work), {})
    assert answer.get("publication") == shown and opened == ([] if shown is None else [shown])


@pytest.mark.proves("product_host.a_reviewed_day_is_never_asked_for_again_by_the_clock")
@pytest.mark.parametrize(
    ("published", "now", "passed", "says"),
    [
        pytest.param(-10, 0, False, "Passed, with reservations", id="the-day-between"),
        pytest.param(-10, 47, False, "Passed, with reservations", id="before-the-open"),
        pytest.param(-10, 49, True, "Passed, with reservations", id="after-the-open"),
        pytest.param(-10, 24 * 9, True, "Passed, with reservations", id="nine-days-on"),
        pytest.param(0, 1, False, "Review again", id="made-on-lapsed-evidence"),
        pytest.param(0, 49, True, "Passed, with reservations", id="lapsed-after-the-open"),
    ],
)
def test_a_review_stands_for_its_positions(composed, published, now, passed, says):
    """Hours after its Evidence ran out a review still says what it came to, and to when it read."""
    host = _host(
        LISTED,
        [],
        now=NOW + timedelta(hours=now),
        opens=NOW + timedelta(hours=48),
        published=NOW + timedelta(hours=published),
    )
    answer = read_workbench_review(host, {"language": ["en"]})
    assert (answer["says"], answer["entry_passed"]) == (says, passed)
    assert answer["expired"] is (published == 0)
    assert "2026-12-20 19:00" in answer["read_to"]


@pytest.mark.proves("product_host.the_review_pages_open_the_review_asked_for")
@pytest.mark.parametrize("read_before", [False, True], ids=["first", "after the review was read"])
def test_a_review_named_with_another_book_is_refused(composed, read_before):
    """Its page would show one book, and hand its actions the other's address."""
    host = _host(LISTED, [])
    if read_before:
        read_workbench_review(host, {"review_publication_hash": ["mon first"]})
    asked = _selector("tue").request_fields() | {"review_publication_hash": "mon first"}
    with pytest.raises(PortfolioEvidenceReviewError, match="review_export_subject_mismatch"):
        read_workbench_review(host, {name: [value] for name, value in asked.items()})


@pytest.mark.proves("product_host.the_review_pages_open_the_review_asked_for")
@pytest.mark.parametrize("decided", [None, {"outcome": "PROCEED"}], ids=["open", "closed"])
def test_an_open_committee_is_named_and_not_read(composed, monkeypatch, decided):
    opened_with = {"update_task_id": "mon", "session": ("claude-code", "s-1")}
    floor = SimpleNamespace(opened=opened_with, messages=[{"id": "M1"}])
    monkeypatch.setattr(committee, "published_floor", lambda *_: floor)
    monkeypatch.setattr(committee, "verdict", lambda *_: decided)
    host = _host(LISTED, [])
    for language, words in (("zh", "需重新复核"), ("en", "Review again"), ("zh", "需重新复核")):
        answer = read_workbench_review(host, {"language": [language]})
        assert answer["says"] == words  # its evidence ran out before the entry
        names = [*(CHINESE if language == "zh" else ENGLISH).values()]
        assert [row["name"] for row in answer["holdings"]] == names
        assert [risk["names"] for risk in answer["risks"]] == [names]
    assert composed == [None if decided is None else (floor, decided)], "read once for all three"
    assert answer["committee"] == {
        "update_task_id": "mon",
        "native_session_id": "s-1",
        "open": decided is None,
    }


@pytest.mark.proves("product_host.the_review_pages_open_the_review_asked_for")
@pytest.mark.parametrize("sat", ["none", "open", "closed"])
def test_a_reviewed_day_comes_to_its_pages_word_once_its_committee_closed(
    composed, monkeypatch, sat
):
    closes = NOW + timedelta(minutes=20)
    floor = SimpleNamespace(opened={"closes_at": closes.isoformat()}, messages=[])
    decided = {"outcome": "PROCEED"} if sat == "closed" else None
    monkeypatch.setattr(committee, "published_floor", lambda *_: None if sat == "none" else floor)
    monkeypatch.setattr(committee, "verdict", lambda *_: decided)

    task, verdict, closes_at = workbench_review.reviewed_day(_host(LISTED, []), "mon first")

    word = {"word": "passed_limited", "slots": {}, "tone": "good"}
    assert task == str(TASKS["mon"])
    assert (verdict, closes_at) == ((None, closes) if sat == "open" else (word, None))


@pytest.mark.proves("product_host.the_review_pages_open_the_review_asked_for")
@pytest.mark.parametrize(
    ("query", "code"),
    [
        ({"language": ["fr"]}, "local_web.query_parameter_invalid:language"),
        ({"day": ["2026-12-14"]}, "workbench.query_field_unknown"),
    ],
    ids=["a language it has no words in", "a field it does not know"],
)
def test_an_unknown_question_is_refused_by_name(query, code):
    with pytest.raises(LocalWebError, match=code):
        read_workbench_review(_host(LISTED, []), query)


def _document(entity, accession, form="8-K", missing=0):
    return SimpleNamespace(
        entity_id=entity,
        revision_label=accession,
        document_type=form,
        published_at=NOW,
        missing_passages=missing,
    )


def _acquired(entity, accession, outcome="FETCHED"):
    return SimpleNamespace(
        entity_id=entity,
        accession=accession,
        cik="0000047217",
        document_name="a8k.htm",
        form="10-K",
        outcome=outcome,
    )


def _source(name, documents=(), rejected=(), acquired=(), spans=()):
    cited = [
        SimpleNamespace(
            semantic_handle=f"CIT-{handle}",
            revision=accession,
            document_type="8-K",
            published_at=NOW,
        )
        for handle, accession, _code in rejected
    ]
    refused = [
        SimpleNamespace(semantic_handle=f"DOC-{handle}", entity_id="HPQ", code=code)
        for handle, _accession, code in rejected
    ]
    acquisition = SimpleNamespace(documents=acquired) if acquired else None
    return SimpleNamespace(
        publication=SimpleNamespace(publication_hash=name),
        lineage=SimpleNamespace(
            snapshot=SimpleNamespace(acquisition=acquisition, citations=cited),
            document_set=SimpleNamespace(documents=documents, rejections=refused),
            cro_package=SimpleNamespace(verified_spans=spans),
        ),
    )


@pytest.mark.proves("product_host.a_review_page_reads_its_filings_from_their_records")
def test_each_filing_is_shown_once_with_its_passages_or_why_it_went_unread():
    """Two analyses hold one filing; one that failed in the first and was read in the second is
    read, and the rest say why they were not."""
    failed = DocumentRejectionCode.EXTRACTION_FAILED
    name = fixture_digest("an analysis")
    span = SimpleNamespace(
        span_handle="SPAN-1", entity_id="HPQ", revision_label="1-26-1", excerpt="It hired."
    )
    found = workbench_review._filings(
        [
            _source(
                name,
                documents=[_document("HPQ", "1-26-1", "10-K")],
                rejected=[
                    ("HPQ-002", "1-26-2", failed),
                    ("HPQ-003", "1-26-3", failed),
                    ("HPQ-006", "1-26-6", DocumentRejectionCode.RIGHTS_UNAVAILABLE),
                ],
                acquired=[
                    _acquired("HPQ", "1-26-1"),
                    _acquired("HPQ", "1-26-4", "DEFERRED"),
                    _acquired("HPQ", "1-26-5", "FAILED"),
                ],
                spans=[span],
            ),
            _source(
                fixture_digest("another"),
                documents=[
                    _document("HPQ", "1-26-1", "10-K"),
                    _document("HPQ", "1-26-2", "8-K", 3),
                ],
            ),
            _source(
                fixture_digest("one with a text kept from before its passages were counted"),
                documents=[
                    _document("KKR", "2-26-1", missing=None),
                    _document("KKR", "2-26-2", "8-K", 2),
                    _document("KKR", "2-26-3"),
                ],
            ),
        ]
    )
    rows = {filing.accession: filing for filing in found["HPQ"]}
    assert {a: f.unread for a, f in rows.items()} == {
        "1-26-1": None,
        "1-26-2": None,
        "1-26-3": "text",
        "1-26-4": "size",
        "1-26-5": "fetched",
        "1-26-6": "admitted",
    }
    assert (rows["1-26-1"].missing, rows["1-26-2"].missing) == (0, 3)
    assert {f.accession: f.missing for f in found["KKR"]} == {
        "2-26-1": None,
        "2-26-2": 2,
        "2-26-3": 0,
    }
    (passage,) = rows["1-26-1"].passages
    assert passage[0].endswith(":SPAN-1") and passage[1] == "It hired."
    assert rows["1-26-1"].address == "https://www.sec.gov/Archives/edgar/data/47217/1261/a8k.htm"
    assert (rows["1-26-4"].form, rows["1-26-4"].filed) == ("10-K", None)
    assert [f.accession for f in found["HPQ"]][-2:] == ["1-26-5", "1-26-4"], "no day comes last"
