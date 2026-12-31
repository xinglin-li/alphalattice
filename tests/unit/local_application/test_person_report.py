"""A dated delivery's page as a person reads it, from in-memory sections alone."""

import re
from copy import deepcopy
from dataclasses import replace
from html import unescape
from types import SimpleNamespace
from typing import cast

import pytest

from alphalattice.interface.local_application.experiment_report import render_research_delivery
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.person_report import (
    Question,
    Reading,
    first_screen,
    headline,
    page_language,
    person_page,
)
from tests._support.person_report import disputes_shown
from tests._support.workspace_reporting import assert_tryout_page, report_workspace

TEST_SOURCE = "src/alphalattice/interface/local_application/person_report.py"
NAMES = {"ORCL": "Oracle Corporation", "P": "Everpure", "MPC": "Marathon Petroleum"}
QUESTIONS = {
    "T4": Question("HELD_WITH_ADVERSE_EVIDENCE", ("ORCL",)),
    "T5": Question("HELD_WITH_ADVERSE_EVIDENCE", ("P",)),
    "T6": Question("TURNOVER_ABOVE_MEDIAN", ("ORCL", "P")),
}
FILING = "https://www.sec.gov/Archives/edgar/data/1341439/000119312526000001/orcl-10q.htm"
READING = Reading(
    companies=NAMES,
    before={"ORCL": "1.08%", "P": "1.48%", "MPC": "2.45%", "WDC": "0.56%"},
    carried={"ORCL", "P", "MPC", "WDC"},
    questions=QUESTIONS,
    filings={"0001193125-26-000001": FILING},
)
KEPT = "An unexplained one-day move is kept as reported; it may be a data error."
LEFT_OUT = "Not evaluated because the recorded prices could not be confirmed: Everpure, GLT."
RECORD = (
    "<!doctype html><html><head><style>main{color:red}</style></head><body><main>"
    "<h1>Sealed positions</h1><p>update_publication_hash blake3:0a1b</p></main></body></html>"
)


def _row(name, weight, change):
    reference = {"unit": "bps", "prior_session": "2026-12-17"}
    return {"name": name, "weight": weight, "change": change, "change_reference": reference}


def _objection(member, holdings, text, **more):
    words = {"holdings": holdings, "member": member, "message": f"M-{member}"}
    return {"position": "OBJECT", "attribution_words": words, "text": text, **more}


def _risk(handle, entity, severity, why):
    return {
        "issue_handle": handle,
        "affected_entities": [entity],
        "severity_if_true": severity,
        "causal_channel": why,
        "recommendation": f"Read {entity}'s next filing.",
        "cited_finding_handles": ["FIND-1"],
    }


def _snapshot():
    """One date: two disputed holdings, one severe risk, one exit and a kept data move."""
    dossier = {
        "findings": [
            {
                "finding_handle": "FIND-1",
                "direction": "ADVERSE",
                "summary": "A rule ended some Oracle contracts.",
                "affected_entities": ["ORCL"],
                "supporting_span_handles": ["SPAN-1"],
            }
        ],
        "coverage": {
            "reviewed_ending_weight_coverage": 0.6,
            "nothing_filed_ending_weight_coverage": 0.4,
            "unreached_ending_weight_coverage": 0.0,
            "nothing_filed_window_days": 30,
        },
    }
    issues = [
        _risk("ISSUE-001", "P", "LOW", "Everpure's purchases are large."),
        _risk("ISSUE-002", "ORCL", "HIGH", "A rule ended contracts. The amount is not stated."),
    ]
    review = {
        "receipt": {"submission": {"material_issues": issues}},
        "dossier": dossier,
        "recommendation": {
            "route": "ACCEPT_WITH_LIMITS",
            "issuer_conclusions": [
                {"entity_id": "ORCL", "conclusion": "ISSUE_NOTED_WITHIN_LIMITS"},
                {"entity_id": "MPC", "conclusion": "NOTHING_FILED"},
            ],
        },
    }
    span = {
        "span_handle": "SPAN-1",
        "revision_label": "0001193125-26-000001",
        "document_type": "10-Q",
        "published_at": "2026-12-15T00:00:00Z",
        "excerpt": "We <discontinued> certain contracts.",
    }
    positions = {
        "basis": "CONDITIONAL_ESTIMATE",
        "schedule": {"formation_session": "2026-12-17", "entry_session": "2026-12-18"},
        "position_rows": [
            _row("ORCL", "0.53%", "-54.81"),
            _row("P", "1.48%", "+0.01"),
            _row("MPC", "2.44%", "-0.85"),
        ],
        "exit_rows": [_row("WDC", "0.00%", "-56.10")],
    }
    return {
        "sections": {
            "positions": {"value": positions},
            "evidence_cro": {"value": {"review": review, "evidence": {"verified_spans": [span]}}},
        },
        "commentary": [
            _objection(
                "CRO",
                "H1 (ORCL, 0.53%), H2 (P, 1.48%)",
                "OBJECT on T4: the amount is not stated (S21 (Of the book: 60%.)). "
                "OBJECT on T5: purchases outrun cash. RESERVE on T6.",
            ),
            _objection("ALPHA", "H1 (ORCL, 0.53%)", "H1 (ORCL, 0.53%) is past its exit line."),
        ],
        "committee_context": {"verdict": {"outcome": "PROCEED_WITH_NOTES"}},
        "data_decisions": {
            "words": "Decided by the rule.",
            "decided": [{"caveat": KEPT, "symbol": "MPC"}],
        },
        "left_out": [
            {
                "words": LEFT_OUT,
                "message": "data.left_out.not_chosen",
                "why": "data.left_out.prices",
                "companies": ["Everpure", "GLT"],
                "symbols": ["P", "GLT"],
            }
        ],
    }


def _text(page):
    """The page's words outside its full record, one line a tag."""
    front = page.partition('<details class="record">')[0].partition("</style>")[2]
    return unescape(re.sub(r"\s*\n\s*", "\n", re.sub(r"<[^>]+>", "\n", front)))


def _columns(page):
    """The lists the page shows, by the name its look is chosen by: a date may have one alone."""
    return re.findall(r'<section class="(watch|disputes)"><h2>', page)


def _without(part):
    """The fixture's date without its committee, its review or both, as a delivery omits them."""
    snapshot = _snapshot()
    if "committee" in part:
        del snapshot["committee_context"]
        snapshot["commentary"] = []
    if "review" in part:
        snapshot["sections"]["evidence_cro"] = {"status": "NOT_SELECTED"}
    return snapshot


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_the_first_screen_answers_in_the_persons_order():
    """The verdict, those to watch, the disputes, how many it holds and what was checked, then the
    tables: written as shown, which a screen reader follows."""
    page = person_page(_snapshot(), RECORD, READING)
    assert _columns(page) == ["watch", "disputes"]
    text = _text(page)
    parts = ["Passed, 2 disputed", "Watch", "Disputed\n", "All holdings\n3", "Checked"]
    parts += ["Largest weight", "Largest change", "All holdings"]
    at = 0
    for part in (*parts, "Key points of the filings"):
        at = text.index(part, at) + len(part)
    watched = text[text.index("Watch") : text.index("Disputed\n")]
    assert "Oracle Corporation" in watched and "Everpure" not in watched  # LOW is not to watch
    assert "60%" in text and "Not read" not in text


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
@pytest.mark.parametrize(
    ("outcome", "disputed", "headline"),
    [
        ("PROCEED", True, "Passed, 2 disputed"),
        ("PROCEED_WITH_NOTES", False, "Passed, with reservations"),
        ("DECLINE", True, "Not passed, 2 disputed"),
        ("DECLINE", False, "Not passed"),
        ("FOR_THE_PERSON", True, "Pending your decision, 2 disputed"),
        ("FOR_THE_PERSON", False, "Pending your decision"),
    ],
)
def test_the_headline_is_the_committees_outcome(outcome, disputed, headline):
    snapshot = _snapshot()
    snapshot["committee_context"]["verdict"]["outcome"] = outcome
    if not disputed:
        snapshot["commentary"] = []
    page = person_page(snapshot, RECORD, READING)
    assert f"</i>{headline}</h1>" in page
    assert ("Plan unchanged" in page) is disputed
    snapshot["sections"]["evidence_cro"] = {"status": "NOT_SELECTED"}
    assert _columns(person_page(snapshot, RECORD, READING)) == ["disputes"]


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
@pytest.mark.parametrize(
    ("route", "headline"),
    [
        ("NO_MATERIAL_OBJECTION", "Passed review"),
        ("ACCEPT_WITH_LIMITS", "Passed, with reservations"),
        ("REQUEST_EVIDENCE_REFRESH", "Requires newer evidence"),
        ("HUMAN_REVIEW_REQUIRED", "Pending your decision"),
        ("MATERIAL_OBJECTION", "Did not pass review"),
    ],
)
def test_without_a_committee_the_headline_is_the_reviews_route(route, headline):
    snapshot = _without("committee")
    snapshot["committee_context"] = {"stage": "STANCES", "verdict": None}  # convened, still open
    value = snapshot["sections"]["evidence_cro"]["value"]
    value["review"]["recommendation"]["route"] = route
    page = person_page(snapshot, RECORD, READING)
    assert f"</i>{headline}</h1>" in page and _columns(page) == ["watch"]


PASSED, LIMITED = "NO_MATERIAL_OBJECTION", "ACCEPT_WITH_LIMITS"


@pytest.mark.proves("local_application.a_pass_says_its_limits")
@pytest.mark.parametrize(
    ("outcome", "route", "read", "unread", "gaps", "key"),
    [
        (None, PASSED, 1.0, 0.0, [], "review_passed"),
        (None, PASSED, 0.6, 0.0, ["u01: HPQ CAPITAL_DILUTION: ROUTE_GAP"], "review_passed"),
        (None, PASSED, 0.6, 0.001, [], "passed_limited"),
        (
            None,
            PASSED,
            0.6,
            0.0,
            ["u01: Rejected DOC-HPQ-013: EXTRACTION_FAILED"],
            "passed_limited",
        ),
        (None, LIMITED, 1.0, 0.0, [], "passed_limited"),
        (None, PASSED, 1.0, None, [], "review_passed"),
        (None, PASSED, 0.9, None, [], "passed_limited"),
        (None, "MATERIAL_OBJECTION", 0.6, 0.4, [], "review_failed"),
        ("PROCEED", PASSED, 1.0, 0.0, [], "passed"),
        ("PROCEED", LIMITED, 1.0, 0.0, [], "passed_limited"),
        ("DECLINE", LIMITED, 0.6, 0.4, [], "declined"),
    ],
    ids=[
        "all read",
        "nothing filed",
        "a holding unread",
        "a filing unread",
        "the route",
        "older, all read",
        "older, the rest not parted",
        "objected",
        "committee, no limit",
        "committee, limits",
        "declined",
    ],
)
def test_a_pass_says_its_limits(outcome, route, read, unread, gaps, key):
    """Only the route or a filing that exists and went unread lowers a pass; quiet never does."""
    coverage = {"reviewed_ending_weight_coverage": read, "missing_evidence": gaps}
    if unread is not None:
        coverage["unreached_ending_weight_coverage"] = unread
    review = {"recommendation": {"route": route}, "dossier": {"coverage": coverage}}
    assert headline(outcome, 0, review)[0] == key


def _declined():
    snapshot = _snapshot()
    snapshot["committee_context"]["verdict"]["outcome"] = "DECLINE"
    return snapshot


def _with_a_line():
    snapshot = _snapshot()
    review = snapshot["sections"]["evidence_cro"]["value"]["review"]
    review["lines"] = {"ISSUE-002": "Contracts ended"}
    return snapshot


def _disputed_alone():
    """The fixture's date with no risk on the two holdings its members object to."""
    snapshot = _snapshot()
    review = snapshot["sections"]["evidence_cro"]["value"]["review"]
    review["receipt"]["submission"]["material_issues"] = []
    return snapshot


SENTENCE = "A rule ended contracts."
LATE = replace(READING, expired=True, open_passed=True)


@pytest.mark.proves("local_application.a_dated_reports_first_screen_is_one_plain_value")
@pytest.mark.parametrize(
    ("snapshot", "reading", "verdict", "tone", "late", "marked", "disputes", "why"),
    [
        (_snapshot(), READING, "Passed, 2 disputed", "good", 0, "P ORCL", "P", SENTENCE),
        (_declined(), READING, "Not passed, 2 disputed", "bad", 0, "P ORCL", "P", SENTENCE),
        (
            _with_a_line(),
            READING,
            "Passed, 2 disputed",
            "good",
            0,
            "P ORCL",
            "P",
            "Contracts ended",
        ),
        (
            _without("committee"),
            READING,
            "Passed, with reservations",
            "good",
            0,
            "ORCL",
            "",
            SENTENCE,
        ),
        (_without("committee and review"), READING, "Not reviewed", "warn", 0, "", "", ""),
        (_snapshot(), LATE, "Passed, 2 disputed", "good", 2, "P ORCL", "P", SENTENCE),
    ],
    ids=["passed", "declined", "its line", "no committee", "undelivered", "expired"],
)
def test_the_first_screen_is_one_value(
    snapshot, reading, verdict, tone, late, marked, disputes, why
):
    """The Workbench reads the page's own first screen, every figure of it computed here."""
    said = first_screen(snapshot, reading).answer()
    assert (said["date"], said["verdict"]) == ("2026-12-18", {"words": verdict, "tone": tone})
    passed = [("open_passed", "Entry time passed"), ("expired", "Review expired")]
    assert said["late"] == [{"what": what, "words": words} for what, words in passed[:late]]
    assert said["watch"] == (["ORCL"] if why else []) and said["disputes"] == disputes.split()
    moves = {"opened": 0, "increased": 0, "reduced": 1, "exited": 1}
    assert said["counts"] == {"held": 3, "before": 4, "net": -1, **moves}
    rows = {row["ticker"]: row for row in said["holdings"]}
    assert list(rows) == ["MPC", "P", "ORCL", "WDC"], "the largest first, then what was sold"
    assert [rows[t]["move"] for t in rows] == ["kept", "kept", "reduced", "exited"]
    held = {"before": "1.08%", "now": "0.53%", "was": 1.08, "held": 0.53, "points": -0.5481}
    assert held.items() <= rows["ORCL"].items() and rows["ORCL"]["name"] == NAMES["ORCL"]
    assert (rows["ORCL"]["why"], rows["MPC"]["why"]) == (why, "")
    assert (rows["ORCL"]["line"], rows["MPC"]["line"]) == (why, "")
    assert [t for t in rows if rows[t]["marked"]] == marked.split()
    page = person_page(snapshot, RECORD, reading)
    assert verdict in page and f"<b>{said['top']['now']}</b>" in page


@pytest.mark.proves("local_application.a_dated_reports_first_screen_is_one_plain_value")
def test_a_line_in_another_language_gives_way_to_the_filing_it_rests_on():
    """A page in Chinese shows no English line among its own words: the filing and its date stand
    there, a member's objection leaves nothing, and the whole sentence stays as it was written."""
    chinese = replace(READING, language="zh")
    rows = {r["ticker"]: r for r in first_screen(_snapshot(), chinese).answer()["holdings"]}
    assert (rows["ORCL"]["line"], rows["ORCL"]["why"]) == ("依据 2026-12-15 的 10-Q", SENTENCE)
    assert rows["P"]["line"] == "" and rows["P"]["why"]
    unreviewed = first_screen(_without("review"), chinese).answer()["holdings"]
    assert {r["ticker"]: bool(r["why"]) for r in unreviewed if r["marked"]} == {
        "P": True,
        "ORCL": True,
    }
    assert not any(r["line"] for r in unreviewed)  # a committee's words, with no review to cite
    written = _with_a_line()
    review = written["sections"]["evidence_cro"]["value"]["review"]
    review["lines"] = {"ISSUE-002": "合同已经终止"}
    rows = {r["ticker"]: r for r in first_screen(written, chinese).answer()["holdings"]}
    assert rows["ORCL"]["line"] == rows["ORCL"]["why"] == "合同已经终止"
    rows = {r["ticker"]: r for r in first_screen(written, READING).answer()["holdings"]}
    assert rows["ORCL"]["line"] == "Rests on the 10-Q of 2026-12-15"


@pytest.mark.proves("local_application.a_dated_reports_first_screen_is_one_plain_value")
def test_a_risk_on_a_company_not_in_the_book_names_the_holding_it_is_also_on():
    """What on watch opens a holding, so it names only one the date holds or sold."""
    snapshot = _snapshot()
    issues = snapshot["sections"]["evidence_cro"]["value"]["review"]["receipt"]["submission"]
    issues["material_issues"] = [
        _risk("ISSUE-001", "GONE", "HIGH", "It is not held."),
        {**_risk("ISSUE-002", "ORCL", "HIGH", "It is."), "affected_entities": ["GONE", "ORCL"]},
    ]
    assert first_screen(snapshot, READING).answer()["watch"] == ["ORCL"]


@pytest.mark.proves("local_application.a_dated_reports_first_screen_is_one_plain_value")
@pytest.mark.parametrize(
    ("carried", "move", "before", "net"),
    [({"ORCL", "P", "MPC", "WDC"}, "kept", 4, -1), ({"ORCL", "P", "WDC"}, "opened", 3, 0)],
    ids=["held too little to print", "not held"],
)
def test_a_share_that_prints_as_nothing_is_opened_only_where_the_book_held_none(
    carried, move, before, net
):
    """The counts are the book's own: 0.00% before is a holding it kept, or one it did not have."""
    shares = {**READING.before, "MPC": "0.00%"}
    snapshot = _snapshot()
    rows = snapshot["sections"]["positions"]["value"]["position_rows"]
    rows[2] = _row("MPC", "0.03%", "+2.70")
    reading = replace(READING, before=shares, carried=carried)
    said = first_screen(snapshot, reading).answer()
    assert next(r["move"] for r in said["holdings"] if r["ticker"] == "MPC") == move
    assert (said["counts"]["before"], said["counts"]["net"]) == (before, net)
    pages = [person_page(snapshot, RECORD, r) for r in (reading, replace(reading, carried=()))]
    assert pages[0] == pages[1], "the report prints its shares as it did"


@pytest.mark.proves("local_application.a_dated_reports_first_screen_is_one_plain_value")
def test_a_date_that_compares_with_none_counts_only_what_it_holds():
    said = first_screen(_snapshot(), replace(READING, before={})).answer()
    assert said["compared"] is None and said["counts"] == {"held": 3} and said["changes"] == []


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
@pytest.mark.parametrize(
    ("case", "english", "chinese"),
    [
        ("objection", "The review raised a material objection.", "复核提出了重大异议。"),
        ("person", "The review requests your decision.", "复核提请你决定。"),
        ("refresh", "The review asked for fresh evidence.", "复核要求补充新证据。"),
        ("unread", "Not read", "未查阅"),
        ("small-unread", "0.43%", "0.43%"),
        ("subprecision-unread", "Not read\n<0.01%", "未查阅\n<0.01%"),
        (
            "carried-finding",
            "Read as of 2026-12-11 (expired)",
            "截至 2026-12-11 的查阅\uff08已过期\uff09",
        ),
        ("partial", "Partly read (40% of the filing text)", "部分查阅\uff08占公告正文的 40%\uff09"),
        ("unstated", "Reading not recorded", "未记录查阅情况"),
        ("passages", "Read, 2 passages missing.", "已查阅\uff0c缺 2 段。"),
        (
            "uncounted",
            "Missing passages not recorded for 1 more filing.",
            "另有 1 份公告未记录缺段。",
        ),
        ("uncounted-one", "Missing passages not recorded", "缺段未记录"),
        ("before-the-count", "Missing passages not recorded", "缺段未记录"),
        ("omitted", "2 findings omitted by the limit.", "另有 2 条发现因达到上限未列出。"),
        ("carried", "Read as of 2026-12-11 (expired)", "截至 2026-12-11 的查阅\uff08已过期\uff09"),
        ("quote", "The quote could not be confirmed.", "无法确认该引文。"),
    ],
)
def test_a_dossier_only_claims_the_review_it_records(case, english, chinese):
    snapshot = _snapshot()
    value = snapshot["sections"]["evidence_cro"]["value"]
    review = value["review"]
    dossier = review["dossier"]
    recommendation = review["recommendation"]
    facts = {}
    routes = {
        "objection": "MATERIAL_OBJECTION",
        "person": "HUMAN_REVIEW_REQUIRED",
        "refresh": "REQUEST_EVIDENCE_REFRESH",
    }
    if case in routes:
        recommendation["route"] = routes[case]
    elif case == "unread":
        del dossier["coverage"]["nothing_filed_ending_weight_coverage"]
        del dossier["coverage"]["unreached_ending_weight_coverage"]
    elif case == "small-unread":
        dossier["coverage"].update(
            reviewed_ending_weight_coverage=0.54542,
            nothing_filed_ending_weight_coverage=0.45028,
            unreached_ending_weight_coverage=0.0043,
        )
    elif case == "subprecision-unread":
        dossier["coverage"].update(
            reviewed_ending_weight_coverage=0.600051,
            nothing_filed_ending_weight_coverage=0.39994,
        )
    elif case in {"partial", "unstated"}:
        recommendation["issuer_conclusions"].append(
            {"entity_id": "P", "conclusion": "NO_FINDING_IN_SCOPE"}
        )
        dossier["issuers"] = [
            {
                "entity_id": "P",
                **({"review_state": "EXECUTED_NO_FINDINGS"} if case == "partial" else {}),
            }
        ]
        if case == "partial":
            facts["passage_share"] = {"P": 0.4}
    elif case == "passages":
        dossier["issuers"] = [{"entity_id": "ORCL", "missing_passages": 2}]
    elif case in {"uncounted", "uncounted-one", "before-the-count"}:
        said = {
            "uncounted": {"missing_passages": 2, "filings_uncounted": 1},
            "uncounted-one": {"missing_passages": 0, "filings_uncounted": 2},
            "before-the-count": {},
        }[case]
        read = {"review_state": "EXECUTED_NO_FINDINGS"}
        dossier["issuers"] = [{"entity_id": "ORCL", **read, **said}]
        if said:
            dossier["issuers"].append({"entity_id": "AAPL", **read, "missing_passages": 0})
    elif case == "omitted":
        facts["findings_left_out"] = {"ORCL": 2}
    elif case in {"carried", "carried-finding"}:
        dossier["evidence_children"] = [
            {
                "unit_id": "c01",
                "ordered_entity_ids": ["ORCL"] if case == "carried" else [],
                "read_as_of": "2026-12-11T12:00:00Z",
                "evidence_expires_at": "2026-12-17T12:00:00Z",
            }
        ]
        facts.update(expired=True, expired_children=frozenset({"c01"}))
        if case == "carried-finding":
            facts["carried_findings"] = {dossier["findings"][0]["finding_handle"]: "c01"}
            facts["passage_share"] = {"ORCL": 0.4}
    else:
        dossier["findings"][0]["supporting_span_handles"].append("SPAN-MISSING")
    for language, expected in (("en", english), ("zh", chinese)):
        reading = cast(Reading, SimpleNamespace(**{**vars(READING), **facts, "language": language}))
        page = person_page(snapshot, RECORD, reading)
        words = _text(page)
        assert expected in words
        if case in routes:
            assert '<i class="mark warn"' in page
            assert ("Passed, 2 disputed" if language == "en" else "2 只持仓有异议") in words
        elif case in {"partial", "unstated"}:
            assert "Read, no findings" not in words
            assert "Everpure" in words
        elif case == "unread":
            assert "40%" in words
        elif case in {"uncounted-one", "before-the-count"}:
            named = page.partition(f"<b>{expected}</b>")[2].partition("</p>")[0]
            assert ("Oracle" in named, "AAPL" in named) == (case == "uncounted-one", False)
        elif case == "carried-finding":
            card = page.partition('<div class="cards">')[2].partition("</article>")[0]
            finding, _, issuer = card.partition("</ul>")
            assert expected in finding and expected not in issuer
            assert "40%" in issuer
        elif case == "quote":
            assert FILING in page


OPENED = "2026-12-18T14:30:00Z"
EARLY, THAT_EVENING, LATER = "2026-12-15T21:00:00Z", "2026-12-19T02:00:00Z", "2026-12-21T21:05:00Z"


def _reviewed(cutoff, findings, opened=OPENED, against=()):
    """The fixture's date, its review's cutoff and each finding's passages at these times, those
    against the first finding apart."""
    snapshot = _snapshot()
    snapshot["sections"]["positions"]["value"]["schedule"]["entry_open_at"] = opened
    evidence = snapshot["sections"]["evidence_cro"]["value"]
    dossier, [span] = evidence["review"]["dossier"], evidence["evidence"]["verified_spans"]
    dossier["evidence_as_of"], [finding] = cutoff, dossier["findings"]
    spans = {f"SPAN-{n}-{m}": at for n, f in enumerate(findings, 1) for m, at in enumerate(f)}
    contrary = {f"AGAINST-{m}": at for m, at in enumerate(against)}
    dossier["findings"] = [
        finding
        | {
            "finding_handle": f"FIND-{n}",
            "supporting_span_handles": [h for h in spans if h.startswith(f"SPAN-{n}-")],
            "contradicting_span_handles": list(contrary) if n == 1 else [],
        }
        for n in range(1, len(findings) + 1)
    ]
    evidence["evidence"]["verified_spans"] = [
        span | {"span_handle": h, "available_at": at, "published_at": at}
        for h, at in (spans | contrary).items()
    ]
    return snapshot


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
@pytest.mark.parametrize(
    ("snapshot", "line", "marked"),
    [
        (_reviewed("2026-12-18T14:30:00Z", [[EARLY]]), None, None),
        (
            _reviewed("2026-12-19T03:00:00Z", [[THAT_EVENING]]),
            (
                "Reviewed after the market opened on the holding day: "
                "Out of 1 reviewed, 1 finding uses a later filing.",
                "复核做于持仓日开盘之后\uff1a1 条发现中有 1 条引用更晚的公告。",
            ),
            ("2026-12-19", "after the open", "开盘之后"),
        ),
        (
            _reviewed("2026-12-23T03:00:00Z", [[EARLY, LATER], [LATER], [EARLY]]),
            (
                "Reviewed on 2026-12-22, after the holding day: "
                "Out of 3 reviewed, 2 findings use later filings.",
                "复核做于 2026-12-22\uff0c晚于持仓日\uff1a3 条发现中有 2 条引用更晚的公告。",
            ),
            ("2026-12-21", "after the holding day", "晚于持仓日"),
        ),
        (
            _reviewed("2026-12-22T20:03:00Z", [[EARLY]]),
            (
                "Reviewed on 2026-12-22, after the holding day: no finding uses a later filing.",
                "复核做于 2026-12-22\uff0c晚于持仓日\uff1a所有发现均未引用更晚的公告。",
            ),
            None,
        ),
        (
            _reviewed("2026-12-22T20:03:00Z", [[EARLY], [EARLY]], against=[EARLY, LATER]),
            (
                "Reviewed on 2026-12-22, after the holding day: "
                "Out of 2 reviewed, 1 finding uses a later filing.",
                "复核做于 2026-12-22\uff0c晚于持仓日\uff1a2 条发现中有 1 条引用更晚的公告。",
            ),
            None,
        ),
        (_reviewed("2026-12-22T20:03:00Z", [[LATER]], against=[None]), None, None),
        (_reviewed(None, [[LATER]]), None, None),
        (_reviewed("2026-12-22T20:03:00Z", [[LATER]], opened=None), None, None),
        (_reviewed("2026-12-22T20:03:00Z", [[LATER], [None]]), None, None),
    ],
    ids=[
        "before",
        "that-day",
        "later-day",
        "none-later",
        "contrary-later",
        "contrary-no-filed",
        "no-cutoff",
        "no-open",
        "no-filed",
    ],
)
def test_a_review_made_after_its_day_opened_says_so_and_marks_each_later_filing(
    snapshot, line, marked
):
    """By the market's clock; a delivery that lacks one of the times says nothing new."""
    for at, language in enumerate(("en", "zh")):
        page = person_page(snapshot, RECORD, replace(READING, language=language))
        front = page.partition('<details class="record">')[0]
        said = first_screen(snapshot, replace(READING, language=language)).answer()["notices"]
        assert said == ([] if line is None else [line[at]])  # the Workbench is told the same
        if line is None:
            untimed = deepcopy(snapshot)
            del untimed["sections"]["positions"]["value"]["schedule"]["entry_open_at"]
            assert page == person_page(untimed, RECORD, replace(READING, language=language))
            continue
        assert f'<p class="review-notice">{line[at]}</p></header>' in front
        risk = re.search(r"</details>(.*?)</li>", front.partition('<div class="two answers">')[2])
        if marked is None:
            assert 'class="tag late"' not in front
            continue
        # The one filing beside the risk is a later one, and no earlier filing carries the mark.
        assert risk and marked[0] in risk[1] and marked[1 + at] in risk[1]
        times = [
            s["available_at"]
            for s in snapshot["sections"]["evidence_cro"]["value"]["evidence"]["verified_spans"]
        ]
        assert front.count(f">{marked[1 + at]}</span>") == 1 + sum(t != EARLY for t in times)


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_the_labels_speak_chinese_and_an_authors_words_stay_as_written():
    page = person_page(_snapshot(), RECORD, replace(READING, language="zh"))
    text = _text(page)
    assert "{{html_open:zh-CN}}" in page and "2 只持仓有异议" in text and "方案不变" in text
    assert "建议减持" in text and "purchases outrun cash." in text.lower()
    assert "Watch" not in text and "Plan unchanged" not in text


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_a_trials_dated_page_says_so_once_and_keeps_the_persons_language(tmp_path):
    """The full record brings its own banner and frame; the page around it shows one of each."""
    snapshot = _without("committee and review") | {
        "claim": "A claim.",
        "question": "A question?",
        "input": {},
        "commentary_provenance": {},
    }
    snapshot["sections"]["positions"]["value"]["html"] = RECORD.replace(
        "<head>", "<head><title>Positions</title>"
    )
    page = render_research_delivery(
        snapshot, replace(READING, language="zh"), workspace=report_workspace(tmp_path, "TRYOUT")
    )
    assert_tryout_page(page)
    assert page.startswith('<!doctype html><html lang="zh-CN">') and page.count("<html") == 1
    assert "{{" not in page and "A question?" in page


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_a_date_with_neither_says_it_was_not_reviewed():
    """No committee and no review: the holdings stand, with nothing claimed about either."""
    text = _text(person_page(_without("committee and review"), RECORD, READING))
    assert "Not reviewed" in text and "All holdings" in text
    assert not any(part in text for part in ("Watch", "Disputed", "Checked", "filings say"))


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_nothing_disputed_and_no_exit_are_said_plainly():
    snapshot = _snapshot()
    snapshot["commentary"] = []
    snapshot["sections"]["positions"]["value"]["exit_rows"] = []
    text = _text(person_page(snapshot, RECORD, READING))
    assert "Passed, with reservations" in text and "Disputed\nNone" in text
    assert "Exits" not in text


@pytest.mark.proves("local_application.a_dated_reports_first_screen_is_one_plain_value")
@pytest.mark.parametrize(
    ("language", "said"),
    [
        pytest.param("en", "2026-12-17 16:05, New York time", id="english"),
        pytest.param("zh", "\u7ebd\u7ea6\u65f6\u95f4 2026-12-17 16:05", id="chinese"),
    ],
)
def test_the_page_says_to_when_filings_were_read(language, said):
    """The hour the review's filings were read to stands on its page, by the market's clock."""
    snapshot, reading = _snapshot(), replace(READING, language=language)
    review = snapshot["sections"]["evidence_cro"]["value"]["review"]
    review["dossier"]["evidence_as_of"] = "2026-12-17T21:05:00Z"
    told = first_screen(snapshot, reading).answer()["read_to"]
    assert said in told and told in _text(person_page(snapshot, RECORD, reading))
    assert first_screen(_without("committee and review"), reading).answer()["read_to"] == ""


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_each_late_state_is_its_own_mark():
    """An entry whose open has passed and evidence that has expired are said beside the title."""
    late = Reading(expired=True, open_passed=True)
    pages = [person_page(_snapshot(), RECORD, reading) for reading in (late, READING)]
    assert [
        [mark in page for mark in ("Entry time passed", "Review expired")] for page in pages
    ] == [
        [True, True],
        [False, False],
    ]


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_a_holding_without_a_recorded_name_is_its_ticker_alone():
    page = person_page(_snapshot(), RECORD, READING)
    assert '<b class="co">WDC</b></th>' in page
    assert '<b class="co">Oracle Corporation</b> <small>ORCL</small></th>' in page


@pytest.mark.proves("local_application.a_holding_with_no_price_says_since_when")
@pytest.mark.parametrize(("language", "words"), [("en", "en"), ("zh", "zh-CN")])
def test_a_holding_with_no_price_says_since_when_beside_its_name(language, words):
    """The holding's own line says since when it has no price and what it is held at."""
    said = catalog_words()["report.no_price"][words].format(date="12-22")
    assert (said == "No price since 12-22, held at its last close") is (language == "en")
    snapshot = _snapshot()
    held = snapshot["sections"]["positions"]["value"]["position_rows"]
    before = _text(person_page(snapshot, RECORD, replace(READING, language=language)))
    held[-1]["no_price_since"] = "2026-12-22"
    text = _text(person_page(snapshot, RECORD, replace(READING, language=language)))
    lines = [line for line in text.split("\n") if line]
    ticker = held[-1]["name"]
    assert said in lines and said not in before
    assert {lines[at - 1] for at, line in enumerate(lines) if line == said} == {ticker}
    # One that left the book is an exit that says at which close it left.
    gone = {**held.pop(), "weight": "0.00%", "left_at_close_of": "2026-12-22"}
    del gone["no_price_since"]
    snapshot["sections"]["positions"]["value"]["exit_rows"].append(gone)
    text = _text(person_page(snapshot, RECORD, replace(READING, language=language)))
    left = catalog_words()["report.left_book"][words].format(date="12-22")
    assert left in text.split("\n") and said not in text
    rows = first_screen(snapshot, replace(READING, language=language)).answer()["holdings"]
    assert [row["unpriced"] for row in rows if row["unpriced"]] == [
        left
    ]  # the Workbench says it too
    assert catalog_words()["report.left"][words] in text.split("\n")


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_a_report_names_the_strategy_it_is_of():
    """Two strategies at work have a report each of the same date: its head and its title tell."""
    page = person_page(_snapshot(), RECORD, replace(READING, strategy="Calm <8>"))
    head = page.partition("<header>")[2].partition("</header>")[0]
    assert "Calm &lt;8&gt;" in head and "2026-12-18" in head
    assert "2026-12-18 · Calm &lt;8&gt;</title>" in page
    assert "·" not in person_page(_snapshot(), RECORD, READING).partition("</title>")[0]


@pytest.mark.proves("local_application.a_holding_with_no_price_says_since_when")
@pytest.mark.parametrize(("language", "words"), [("en", "en"), ("zh", "zh-CN")])
def test_a_company_the_entry_before_could_not_buy_has_its_own_table(language, words):
    """The report of the day before names it among its holdings, so this one says where it went:
    the share it was to have, that it was not bought, and why; it counts as no holding."""
    off = {"name": "KDP", "planned": "0.50%", "since": "2026-12-23", "why": "data.left_out.prices"}
    reading = replace(READING, language=language, companies=NAMES | {"KDP": "Keurig Dr Pepper"})
    without = _text(person_page(_snapshot(), RECORD, reading))
    lines = _text(person_page(_snapshot(), RECORD, replace(reading, put_off=[off]))).split("\n")
    catalog = catalog_words()
    said = catalog["report.today.put_off.prices"][words].format(day="12-23")
    at = lines.index("KDP")
    assert lines[at - 1] == "Keurig Dr Pepper"
    assert [line for line in lines[at + 1 :] if line][:3] == [
        said,
        "0.50%",
        catalog["report.put_off.none"][words],
    ]
    assert "KDP" not in without and catalog["report.put_off"][words] not in without.split("\n")
    shown = first_screen(_snapshot(), replace(reading, put_off=[off])).answer()
    assert "KDP" not in {row["ticker"] for row in shown["holdings"]}


@pytest.mark.proves("local_application.a_book_on_an_unsettled_session_says_so")
@pytest.mark.parametrize(("language", "words"), [("en", "en"), ("zh", "zh-CN")])
def test_a_book_on_an_unsettled_session_says_its_volume_will_move(language, words):
    """The page's head says once that the session's volume is not final and who corrects it."""
    said = catalog_words()["report.provisional"][words].format(date="2026-12-22")
    snapshot = _snapshot()
    reading = replace(READING, language=language)
    assert said not in _text(person_page(snapshot, RECORD, reading))
    snapshot["sections"]["positions"]["value"]["provisional_data"] = {"session": "2026-12-22"}
    page = person_page(snapshot, RECORD, reading)
    assert _text(page[: page.index("</header>")]).count(said) == 1


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_what_to_watch_stands_first_and_the_largest_and_the_coverage_are_said_once():
    """What to watch and the disputes stand directly under the verdict. The largest holding and
    the largest change are their tables' first rows, and a change no date has is left out; the
    coverage is one line. A narrow window folds rows and print shows every one."""

    def tables(page):
        after = page.partition('<section class="book">')[2].partition('<section class="all">')[0]
        return [
            [" ".join(re.sub(r"<[^>]+>", " ", part).split()) for part in found]
            for found in re.findall(r"<caption>(.*?)</caption>.*?<tbody>(<tr.*?</tr>)", after)
        ]

    page = person_page(_snapshot(), RECORD, READING)
    assert page.partition("</header>")[2].startswith('<div class="two answers">')
    assert tables(page) == [
        ["Largest weight", "Marathon Petroleum MPC 2.45% 2.44%"],
        ["Largest change", "WDC 0.56% exit"],
    ]
    assert re.findall(r"Checked 60%|No new filing 40%", " ".join(_text(page).split())) == [
        "Checked 60%",
        "No new filing 40%",
    ]
    bare = _snapshot()["sections"]["positions"]["value"]
    still = {"position_rows": [_row("MPC", "2.44%", "+0.00")], "exit_rows": []}
    unmoved = _without("committee and review")
    unmoved["sections"]["positions"]["value"] = bare | still
    alone = person_page(unmoved, RECORD, READING)
    assert [name for name, _row in tables(alone)] == ["Largest weight"]
    # Rows are hidden under a screen's own rules alone, the three-row fold under a narrow one's.
    media, kept = "", {}
    for line in page.partition("<style>")[2].partition("</style>")[0].split("\n"):
        media = line if line.startswith("@media") else "" if not line.startswith(" ") else media
        for mark in ("li.fold{display:none}", "li.over{display:none}"):
            if mark in line:
                kept.setdefault(mark, set()).add(media)
    assert kept == {
        "li.fold{display:none}": {"@media screen and (max-width:960px){"},
        "li.over{display:none}": {"@media screen{"},
    }


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_a_share_that_prints_the_same_is_marked_and_never_coloured():
    page = person_page(_snapshot(), RECORD, READING)
    rows = {row: page[page.rindex(f"<small>{row}</small></th>") :][:260] for row in ("P", "MPC")}
    assert '<i class="same">unchanged</i>' in rows["P"]
    assert "2.45%" in rows["MPC"] and 'class="same"' not in rows["MPC"].partition("</tr>")[0]


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_each_date_is_named_for_what_it_is():
    """Shares before are the last close's for an estimate and the open's for observed entry."""
    snapshot = _snapshot()
    observed = deepcopy(snapshot)
    observed["sections"]["positions"]["value"]["basis"] = "OBSERVED_RESEARCH_ENTRY"
    alone = Reading(companies=NAMES)
    heads = [
        re.findall(
            r"<th scope=col>([^<]*)</th>",
            re.sub(r"</?span>", "", person_page(value, RECORD, reading)),
        )[:3]
        for value, reading in ((snapshot, READING), (observed, READING), (snapshot, alone))
    ]
    assert heads == [
        ["Company", "Last close 12-17", "Holding day 12-18"],
        ["Company", "Before the open 12-17", "Holding day 12-18"],
        ["Company", "Holding day 12-18", "Company"],  # nothing to compare: no share before
    ]


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
def test_a_reason_opens_its_members_words_on_its_own_holding():
    """Each disputed holding opens what that member said of it, never of another holding, and
    never again the sentence its row already shows."""
    page = person_page(_disputed_alone(), RECORD, READING)
    disputes = page[page.index("<h2>Disputed</h2>") :]
    rows = re.findall(r"<li><details>(.*?)</details></li>", disputes, re.S)
    opened = [
        re.findall(r"<p><b>(.*?)</b> (.*?)</p>", row.partition("</summary>")[2]) for row in rows
    ]
    assert opened == [
        [("Reviewer", NEGATIVE)],
        [("Reviewer", NEGATIVE)],
    ]
    shown = [
        re.findall(r"<i>suggests reducing</i> (.*?)</span>", row.partition("</summary>")[0])
        for row in rows
    ]
    assert shown == [
        ["Purchases outrun cash."],
        ["The amount is not stated.", "Oracle Corporation is past its exit line."],
    ]


NEGATIVE = '<span class="on">The review names a major negative.</span>'
"""The question of a holding's review, said before the words of a member who objects on it."""


def _ruled(**reading):
    """How the page says each member's objection to each holding was ruled."""
    return disputes_shown(person_page(_disputed_alone(), RECORD, replace(READING, **reading)))


@pytest.mark.proves("local_application.a_disputed_holding_says_how_it_was_ruled")
@pytest.mark.parametrize(
    ("ruling", "said"),
    [
        ("REJECT", "Not adopted, still open"),
        ("ADOPT", "Adopted, plan unchanged"),
        ("FOR_THE_PERSON", "Awaits your decision"),
        ("ANSWERED", "You have answered"),
    ],
)
def test_a_ruling_is_said_of_the_message_it_answers_alone(ruling, said):
    """Two members object to one holding; the one no ruling answers says so beside the other."""
    assert _ruled(rulings={"M-CRO": ruling}) == {
        "Everpure": {"Reviewer": said},
        "Oracle Corporation": {"Reviewer": said, "Signal analyst": "Not answered, still open"},
    }


@pytest.mark.proves("local_application.a_disputed_holding_says_how_it_was_ruled")
def test_a_ruling_is_said_in_the_pages_language():
    """A Chinese page names the member and the ruling in Chinese, as an English one in English."""
    assert _ruled(rulings={"M-CRO": "REJECT"}, language="zh")["Everpure"] == {
        "复核人": catalog_words()["report.ruling.reject"]["zh-CN"]
    }


@pytest.mark.proves("local_application.a_disputed_holding_says_how_it_was_ruled")
@pytest.mark.parametrize(
    ("ruling", "said"),
    [
        ("ADOPT", "Its point was adopted"),
        ("FOR_THE_PERSON", "Its point awaits your decision"),
        ("ANSWERED", "You answered its point"),
    ],
)
def test_a_stance_settled_by_anothers_challenge_says_what_became_of_its_point(ruling, said):
    settled = _objection("RISK", "H3 (MPC, 2.44%)", "Its Evidence is thin.", point_ruling=ruling)
    assert _ruled(objections=[settled])["Marathon Petroleum"] == {"Risk analyst": said}


@pytest.mark.proves("local_application.a_disputed_holding_says_how_it_was_ruled")
def test_a_challenge_with_no_suggestion_is_a_dispute_that_asks_for_no_cut():
    """A challenge handed to the person stands in the disputes; one repeating the member's own
    suggestion under the same ruling is said once."""
    handed = _objection("RISK", "H3 (MPC, 2.44%)", "Its Evidence is thin.")
    again = _objection("ALPHA", "H1 (ORCL, 0.53%)", "The same point again.")
    reading = replace(
        READING,
        objections=[one | {"position": "CHALLENGE"} for one in (handed, again)],
        rulings={"M-RISK": "FOR_THE_PERSON"},
    )
    page = person_page(_snapshot(), RECORD, reading)
    assert disputes_shown(page)["Marathon Petroleum"] == {"Risk analyst": "Awaits your decision"}
    lines = _text(page).split("\n")
    assert lines[lines.index("Its Evidence is thin.") - 1] == "objects"  # never "suggests reducing"
    assert "The same point again." not in page.partition('<details class="record">')[0]


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
@pytest.mark.parametrize(("disputed", "narrow", "wide"), [(3, 0, 0), (6, 3, 0), (7, 4, 1)])
def test_the_largest_disputes_stand_and_the_rest_wait_behind_a_count(disputed, narrow, wide):
    """Six stand on a wide window and three on a narrow one; each counts its rest, which the
    person opens in place, and the title counts them all."""
    snapshot, tickers = _snapshot(), [f"AB{letter}" for letter in "ABCDEFGH"[:disputed]]
    rows = [_row(ticker, f"{9 - at}.00%", "+0.00") for at, ticker in enumerate(tickers)]
    snapshot["sections"]["positions"]["value"]["position_rows"] = rows
    snapshot["commentary"] = [
        _objection("CRO", f"H{at} ({ticker}, 1.00%)", f"H{at} ({ticker}, 1.00%) is thin.")
        for at, ticker in enumerate(tickers, 1)
    ]
    page = person_page(snapshot, RECORD, READING)
    assert list(disputes_shown(page)) == tickers
    column = page[page.index("<h2>Disputed</h2>") :].partition("</section>")[0]
    marks = re.findall(r"<li(?: class=\"([a-z ]+)\")?><details>", column)
    assert [sum("fold" in mark for mark in marks), marks.count("fold over")] == [narrow, wide]
    assert marks == sorted(marks, key=len)  # the smallest wait
    assert re.findall(r'<label for="rest"( class="over")?>(.*?)</label>', column) == [
        (window, f"{rest} more") for window, rest in (("", narrow), (' class="over"', wide)) if rest
    ]
    assert column.count('<input type="checkbox" id="rest"') == bool(narrow)
    assert f"Passed, {disputed} disputed" in page


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
@pytest.mark.parametrize(("severe", "rest"), [(8, 0), (9, 1)])
def test_the_largest_to_watch_stand_and_the_rest_wait_behind_a_count(severe, rest):
    """Eight stand on every window, a narrow one included, and one count opens the rest."""
    snapshot, tickers = _snapshot(), [f"AB{letter}" for letter in "ABCDEFGHI"[:severe]]
    rows = [_row(ticker, f"{9 - at}.00%", "+0.00") for at, ticker in enumerate(tickers)]
    snapshot["sections"]["positions"]["value"]["position_rows"] = rows
    review = snapshot["sections"]["evidence_cro"]["value"]["review"]
    issues = [_risk(f"ISSUE-{t}", t, "HIGH", f"{t} is sued.") for t in reversed(tickers)]
    review["receipt"]["submission"]["material_issues"] = issues
    page = person_page(snapshot, RECORD, READING)
    column = page[page.index("<h2>Watch</h2>") :].partition("</section>")[0]
    shown = re.findall(r'<li( class="over")?><details><summary>.*?<b class="co">(.*?)</b>', column)
    assert [ticker for _, ticker in shown] == tickers
    assert [bool(mark) for mark, _ in shown] == [False] * 8 + [True] * rest
    counts = re.findall(r'<label for="rest-watch" class="over">(.*?)</label>', column)
    assert counts == [f"{rest} more"] * rest and column.count("<label") == rest


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
def test_an_authors_short_line_stands_before_their_first_sentence():
    """A risk's line and a stance's line for a holding are shown as written, in their language:
    on paper and beside the open paragraph too, however near it comes to the paragraph's words."""
    snapshot = _snapshot()
    review = snapshot["sections"]["evidence_cro"]["value"]["review"]
    review["lines"] = {"ISSUE-002": "合同被取消"}
    snapshot["commentary"][1]["lines"] = {"H1": "已过卖出线"}
    page = person_page(snapshot, RECORD, READING)
    assert '<span class="why">合同被取消</span>' in page and 'class="why again"' not in page
    hides = re.findall(r"([^{}]+)\{[^{}]*display:none", page.partition("</style>")[0])
    assert not [rule for rule in hides if ".watch" in rule and ".why" in rule]
    lines = _text(page).split("\n")
    assert lines[lines.index("合同被取消") - 1] == "0.53%"  # beside its holding's share
    # A company with a risk stands once, and who objects to it opens under the risk.
    at = next(at for at, line in enumerate(lines) if "已过卖出线" in line)
    assert [part.strip() for part in lines[at - 3 : at]] == [
        *("Signal analyst", "suggests reducing", "Not answered, still open")
    ]
    assert lines[lines.index("合同被取消") - 3] == "Disputed"  # then its share before and now
    assert list(disputes_shown(page)) == ["Everpure"]
    issue = next(
        one
        for one in review["receipt"]["submission"]["material_issues"]
        if one["issue_handle"] == "ISSUE-002"
    )
    issue["causal_channel"] = "Exposure is materially lower after the sale. It may rise."
    review["lines"] = {"ISSUE-002": "Exposure is material"}
    page = person_page(snapshot, RECORD, READING)
    assert '<span class="why">Exposure is material</span>' in page
    # The paragraph's first sentence whole says nothing twice, whoever wrote it there.
    for lines in ({}, {"ISSUE-002": "Exposure is materially lower after the sale."}):
        review["lines"] = lines
        page = person_page(snapshot, RECORD, READING)
        assert '<span class="why again">Exposure is materially lower after the sale.</span>' in page


TWO = "H1 (ORCL, 0.53%), H2 (P, 1.48%)"
POINT = catalog_words()["report.point.kept_by_rule"]
LARGE, LARGE_IN_CHINESE = POINT["en"], POINT["zh-CN"]


def _why(text, *, language="en", **questions):
    """What the page shows beside Everpure (H2) of an analyst's objection to it, and what opens."""
    snapshot = _snapshot()
    snapshot["commentary"] = [
        _objection(
            "ALPHA",
            TWO,
            text,
        )
    ]
    asked = {alias: Question(kind, on) for alias, (kind, on) in questions.items()}
    page = person_page(
        snapshot, RECORD, Reading(language=language, companies=NAMES, questions=asked)
    )
    row = re.search(r"<li><details>(?:(?!</li>).)*?<small>P</small>.*?</li>", page, re.S)[0]
    shown = re.search(r'<span class="why one"><em>.*?</em> <i>.*?</i> (.*?)</span>', row)[1]
    opened = re.search(r"<p><b>.*?</b> (.*?)</p>", row)
    return unescape(shown), unescape(opened[1]) if opened else ""


BOTH = ("ORCL", "P")


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
@pytest.mark.parametrize(
    ("text", "questions", "shown"),
    [
        pytest.param(
            "T7: OBJECT. H1 (ORCL, 0.53%) is held by an old tranche.",
            {"T7": ("KEPT_BY_RULE", BOTH)},
            LARGE,
            id="a stance on a question tells its point, never another holding's reason",
        ),
        pytest.param(
            "OBJECT on H2 (P, 1.48%). T7: these sit past the exit line.",
            {"T7": ("KEPT_BY_RULE", BOTH)},
            "These sit past the exit line.",
            id="a later sentence that gives the reason stands before the point",
        ),
        pytest.param(
            "T7: OBJECT. Both sit past the exit line.",
            {"T7": ("KEPT_BY_RULE", BOTH)},
            "Both sit past the exit line.",
            id="a sentence that names nothing is the reason of the stance before it",
        ),
        pytest.param(
            "T7: OBJECT. T8: RESERVE. The data may be wrong.",
            {"T7": ("KEPT_BY_RULE", BOTH), "T8": ("TOP_RISK_CONTRIBUTORS", BOTH)},
            LARGE,
            id="another stance's reason is not the objection's",
        ),
        pytest.param(
            "T7: OBJECT. T8: OBJECT. Its cash is short.",
            {"T7": ("KEPT_BY_RULE", BOTH), "T8": ("HELD_WITH_ADVERSE_EVIDENCE", ("ORCL",))},
            LARGE,
            id="the reason of a stance on another holding is not this one's",
        ),
        pytest.param(
            "Suggest avoiding or reducing H2 (P, 1.48%).",
            {"T7": ("HELD_WITH_ADVERSE_EVIDENCE", ("P",))},
            "The review names a major negative",
            id="a suggestion alone tells the only question on the holding",
        ),
        pytest.param(
            "I OBJECT on H2 (P, 1.48%).",
            {"T7": ("KEPT_BY_RULE", BOTH), "T8": ("TOP_RISK_CONTRIBUTORS", BOTH)},
            "",
            id="with two questions and none named there is no point to tell",
        ),
        pytest.param("OBJECT.", {}, "", id="a stance alone on no question has no words"),
    ],
)
def test_an_objection_that_gives_no_reason_tells_the_point_it_stands_on(text, questions, shown):
    """What a member says is shown only when it says more than the stance and the holding."""
    assert _why(text, **questions)[0] == shown


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
def test_an_objection_without_words_opens_what_its_member_asks():
    """A point already shown opens no more; with neither a reason nor a point the ask stands."""
    point = {"T7": ("KEPT_BY_RULE", BOTH)}
    assert _why("T7: OBJECT.", **point) == (LARGE, "")
    assert _why("T7 反对。", language="zh", **point) == (LARGE_IN_CHINESE, "")
    assert _why("OBJECT.") == ("", "suggests reducing")


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
@pytest.mark.parametrize(
    "text",
    [
        pytest.param("H1 (ORCL, 0.53%) is held by an old tranche.", id="another holding by name"),
        pytest.param("H1 (ORCL, 0.53%) is weak. Its cash is short.", id="and what follows it"),
        pytest.param("T7: H1 (ORCL, 0.53%) is weak.", id="another holding on a shared question"),
        pytest.param(
            "T7: OBJECT on H1 (ORCL, 0.53%). Its cash is short.",
            id="a stance on another holding and its reason",
        ),
    ],
)
def test_a_row_never_shows_or_opens_what_is_said_of_another_holding(text):
    """A member who spoke of another holding alone is shown with what they ask, or the point."""
    assert _why(text) == ("", "suggests reducing")
    assert _why(text, T7=("KEPT_BY_RULE", BOTH)) == (LARGE, "")
    assert _why(text, T7=("KEPT_BY_RULE", ("P",))) == (LARGE, "")


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
def test_a_stance_on_a_shared_question_tells_that_question_of_the_two():
    """The question the member named is the point, though the sentence speaks of another holding."""
    questions = {"T7": ("KEPT_BY_RULE", BOTH), "T8": ("TOP_RISK_CONTRIBUTORS", BOTH)}
    assert _why("T7: OBJECT, H1 (ORCL, 0.53%) is weak.", **questions) == (LARGE, "")


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
@pytest.mark.parametrize("language", ["en", "zh"])
@pytest.mark.parametrize(
    "kind",
    [
        "HELD_WITH_ADVERSE_EVIDENCE",
        "KEPT_BY_RULE",
        "LARGEST_POSITION",
        "LIQUIDITY_ABOVE_PARTICIPATION",
        "TOP_RISK_CONTRIBUTORS",
        "TURNOVER_ABOVE_MEDIAN",
    ],
)
def test_every_question_on_a_holding_has_its_point_in_words(kind, language):
    """Each kind of question that names holdings is told in the page's language."""
    said = _why("T7: OBJECT.", language=language, T7=(kind, BOTH))[0]
    assert said and bool(re.search("[\u4e00-\u9fff]", said)) is (language == "zh")


TREND, REBOUND = (f"C{n}" for n in (1, 2))  # as a committee calls a strategy's scores
SCORES = {TREND: "trend", REBOUND: "rebound"}


def _told(text, *, language="en", scores=SCORES, **questions):
    """What stands beside Everpure (H2) of an objection, and what opens, whole, without markup."""
    snapshot = _snapshot()
    snapshot["commentary"] = [
        _objection("ALPHA", TWO, text),
        {"attribution_words": {"member": "RISK", "message": "M1"}, "text": "Nothing to add."},
    ]
    asked = {alias: Question(kind, on) for alias, (kind, on) in questions.items()}
    reading = Reading(language=language, companies=NAMES, questions=asked, scores=scores)
    row = re.search(
        r"<li><details>(?:(?!</li>).)*?<small>P</small>.*?</li>",
        person_page(snapshot, RECORD, reading),
        re.S,
    )[0]
    shown = re.search(r'<span class="why one"><em>.*?</em> <i>.*?</i> (.*?)</span>', row)[1]
    opened = re.search(r"<p><b>.*?</b> (.*?)</p>", row)
    return unescape(shown), unescape(re.sub(r"<[^>]+>", "", opened[1])) if opened else ""


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
@pytest.mark.parametrize(
    ("text", "shown", "opened"),
    [
        pytest.param(
            "The PM's stance (M2) sets T5 and T7 to RESERVE and treats the T7 holdings as a note. "
            f"H2 (P, 1.48%) sits on an old tranche at the bottom of the {REBOUND} ranking. The "
            "report should carry an OBJECT suggestion on T5 for H2 (P, 1.48%), and on T7 for H1.",
            "Everpure sits on an old tranche at the bottom of the rebound ranking.",
            "The review names a major negative · A top-five weight, kept by rule past the top "
            "ranks.",
            id="a sentence about the committee's own steps is the full record's",
        ),
        pytest.param(
            "Challenge to M1 on T8. Its SUPPORT rests on a read dated before the positions. That "
            "read does not show their size is acceptable. T8 should stay RESERVE until then.",
            "Among the five largest in forecast risk",
            "Challenge to the Risk analyst. Its support rests on a read dated before the "
            "positions. That read does not show their size is acceptable.",
            id="a sentence that points back never stands alone, and opens behind the one it needs",
        ),
        pytest.param(
            "H1 (ORCL, 0.53%) sits past the exit line (T7). H2 (P, 1.48%) sits at the same depth.",
            LARGE,
            "",
            id="a comparison with another holding's sentence is no reason alone",
        ),
        pytest.param(
            "T4, T5 are held past the exit line with weak component scores.",
            "Oracle Corporation, Everpure are held past the exit line with weak scores.",
            "The review names a major negative.",
            id="a question on one holding's review is that holding",
        ),
        pytest.param(
            "T5: H2 (P, 1.48%) holds a major negative; OBJECT, suggest reducing it.",
            "Everpure holds a major negative; suggest reducing it.",
            "The review names a major negative.",
            id="a stance's name inside a reason goes, and the reason stays",
        ),
        pytest.param(
            f"H2 (P, 1.48%) is held by {REBOUND} at rank 158 (T7), and its {TREND} score fell.",
            "Everpure is held by the rebound score at rank 158, and its trend score fell.",
            "A top-five weight, kept by rule past the top ranks.",
            id="a score has the name its page gives it",
        ),
    ],
)
def test_a_members_sentence_stands_without_the_committees_own_terms(text, shown, opened):
    """What a row shows reads whole to someone who never saw the committee."""
    said = _told(
        text,
        T4=("HELD_WITH_ADVERSE_EVIDENCE", ("ORCL",)),
        T5=("HELD_WITH_ADVERSE_EVIDENCE", ("P",)),
        T7=("KEPT_BY_RULE", BOTH),
        T8=("TOP_RISK_CONTRIBUTORS", BOTH),
    )
    assert said == (shown, opened)


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
def test_a_score_the_page_cannot_name_leaves_its_sentence_to_the_record():
    """An unnamed score of several is no reader's word; a strategy's only score is the score."""
    text = f"H2 (P, 1.48%) ranks low on {REBOUND}."
    assert _told(text, scores={TREND: "trend"}, T7=("KEPT_BY_RULE", BOTH)) == (LARGE, "")
    only = f"H2 (P, 1.48%) is weak on {TREND}, and its {TREND} rank fell."
    said = "Everpure is weak on the score, and its rank fell."
    assert _told(only, scores={TREND: ""}) == (said, "")


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
@pytest.mark.parametrize(
    ("text", "shown"),
    [
        pytest.param(
            "H2 (PM, 1.48%) carries a high negative.",
            "Philip Morris carries a high negative.",
            id="the company",
        ),
        pytest.param("H2 (PM, 1.48%) waits: the PM keeps it.", LARGE, id="the seat"),
    ],
)
def test_a_ticker_spelled_as_a_seat_is_its_company(text, shown):
    """`PM` is a company's ticker and the portfolio manager's seat; only the seat is procedure."""
    snapshot = _snapshot()
    rows = snapshot["sections"]["positions"]["value"]["position_rows"]
    rows.append(_row("PM", "1.48%", "+0.00%"))
    snapshot["commentary"] = [_objection("ALPHA", "H2 (PM, 1.48%)", text)]
    names = NAMES | {"PM": "Philip Morris"}
    asked = {"T7": Question("KEPT_BY_RULE", ("PM",))}
    page = person_page(snapshot, RECORD, Reading(companies=names, questions=asked))
    disputes = page[page.index("<h2>Disputed</h2>") :]
    assert (
        re.search(r'<span class="why one"><em>.*?</em> <i>.*?</i> (.*?)</span>', disputes)[1]
        == shown
    )


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
def test_a_facts_alias_reads_as_what_the_committee_was_given():
    """A Chinese sentence says a fact's alias as a word that stands beside any verb."""
    said = "S22与S24分别记录影响H2 (P, 1.48%)的事项、S24的安排仍待生效。"
    assert _told(said, language="zh")[0] == "材料分别记录影响Everpure的事项、材料里的安排仍待生效。"


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
def test_a_chinese_sentence_ends_at_its_full_stop():
    """One of the committee's terms takes its own sentence off the row, never the ones beside it."""
    said = f"H2 (P, 1.48%)在{REBOUND}上排名靠后。T7应维持RESERVE。H2 (P, 1.48%)的承诺在增加。"
    assert _told(said, language="zh") == (
        "Everpure在反弹得分上排名靠后。",
        "Everpure的承诺在增加。",
    )


CHINESE, ENGLISH = "长期采购承诺可能加大现金压力", "Purchases may strain its cash"


@pytest.mark.proves("local_application.a_dated_report_speaks_the_language_its_lines_are_written_in")
@pytest.mark.parametrize(
    ("review", "stance", "objection", "asked", "spoken"),
    [
        pytest.param([CHINESE], [CHINESE, ENGLISH], [], "en", "zh", id="most lines are Chinese"),
        pytest.param([ENGLISH], [CHINESE, ENGLISH], [], "zh", "en", id="most lines are English"),
        pytest.param([CHINESE], [ENGLISH], [], "en", "en", id="a tie keeps the English sentence"),
        pytest.param([CHINESE], [ENGLISH], [], "zh", "zh", id="a tie keeps the Chinese sentence"),
        pytest.param([], [], [], "zh", "zh", id="no line keeps the sentence"),
        pytest.param([], [], [CHINESE], "en", "zh", id="an objection no suggestion words counts"),
    ],
)
def test_the_page_speaks_as_its_short_lines_do(review, stance, objection, asked, spoken):
    """The review's, the stances' and the other objections' lines are counted together."""
    snapshot = _snapshot()
    lines = {f"ISSUE-{at}": line for at, line in enumerate(review)}
    snapshot["sections"]["evidence_cro"]["value"]["review"]["lines"] = lines
    snapshot["commentary"][0]["lines"] = {f"H{at}": line for at, line in enumerate(stance)}
    other = _objection("RISK", TWO, "Thin.", lines={f"H{at}": t for at, t in enumerate(objection)})
    assert page_language(snapshot, [other], asked) == spoken


@pytest.mark.proves("local_application.a_dated_report_speaks_the_language_its_lines_are_written_in")
def test_a_chinese_persons_first_screen_is_chinese_whole():
    """The first real report's shape: Chinese lines under an English goal, twelve disputes and
    two stances without a reason. Outside company names and filings no English word is left."""
    snapshot, tickers = _snapshot(), [f"AB{letter}" for letter in "ABCDEFGHIJKL"]
    rows = [_row(ticker, f"{2.4 - at / 10:.2f}%", "+0.00") for at, ticker in enumerate(tickers)]
    rows.append(_row("ORCL", "0.10%", "+0.00"))
    snapshot["sections"]["positions"]["value"] |= {"position_rows": rows, "exit_rows": []}
    on = {ticker: f"H{at} ({ticker}, 2.00%)" for at, ticker in enumerate(tickers, 1)}
    kept, reasons = tickers[:5], {"H1": CHINESE, "H3": CHINESE, "H4": CHINESE}
    text = f"T7: OBJECT. {on['ABA']} and {on['ABC']} are held by old tranches."
    snapshot["commentary"] = [
        _objection("ALPHA", ", ".join(on[t] for t in kept), text, lines=reasons),
        _objection(
            "RISK",
            ", ".join(on[t] for t in tickers[5:]),
            "Each carries a risk share above its weight.",
            lines={f"H{at}": CHINESE for at in range(6, 13)},
        ),
    ]
    review = snapshot["sections"]["evidence_cro"]["value"]["review"]
    review["lines"] = {"ISSUE-002": CHINESE}
    questions = {"T7": Question("KEPT_BY_RULE", tuple(kept))}
    spoken = page_language(snapshot, (), "en")
    page = person_page(snapshot, RECORD, Reading(language=spoken, questions=questions))
    summaries = re.findall(r"<summary>(.*?)</summary>", page.partition('<div class="two">')[0])
    said = [re.sub(r"<[^>]+>", " ", re.sub(r"<(b|small)\b.*?</\1>", "", one)) for one in summaries]
    assert len(said) == 13 and not re.search("[A-Za-z]", " ".join(said))
    whys = re.findall(r'<span class="why one">.*?</i> (.*?)</span>', page)
    point = LARGE_IN_CHINESE
    assert whys == [CHINESE, point, CHINESE, CHINESE, point, *[CHINESE] * 7]
    assert "12 只持仓有异议</h1>" in page and ">另有 6 只</label>" in page


@pytest.mark.proves("local_application.a_dated_report_keeps_codes_to_its_full_record")
@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("H1, T4 and M7 rest on S24 and ISSUE-002: noted.", ["noted."]),
        (
            "对H1的担忧见ISSUE-002的说明、S22、S23有负面事项、属HIGH级别、FIND-7收入下降。",
            ["的担忧见的说明", "材料有负面事项", "级别、收入下降"],
        ),
    ],
    ids=["english", "chinese-beside-a-code"],
)
def test_no_code_or_alias_stands_outside_the_record(said, kept):
    """What names a record or a message by code is in the full record alone; Chinese stands
    against a code with no space, and every word of it stays."""
    snapshot = _snapshot()
    snapshot["commentary"][0]["text"] = said
    page = person_page(snapshot, RECORD, READING)
    text = _text(page)
    codes = r"\b[HTSM]\d+\b|\b(?:ISSUE|FIND|SPAN)-|blake3|[A-Z]+_[A-Z]+|\b(?:OBJECT|HIGH|RESERVE)\b"
    assert re.findall(codes, text, re.ASCII) == [] and all(words in text for words in kept)
    assert "update_publication_hash blake3:0a1b" in page and "Sealed positions" in page
    assert page.index("Sealed positions") > page.index('<details class="record">')


@pytest.mark.proves("local_application.a_dated_report_keeps_codes_to_its_full_record")
@pytest.mark.parametrize("head", ["<head><style>a{}</style></head>", ""], ids=["styled", "bare"])
def test_the_full_record_keeps_all_its_document_says(head):
    """The sealed page's words and links are kept whole, whatever its own head holds."""
    record = (
        f"<!doctype html><html lang=en>{head}<body>"
        "<h1>Sealed</h1><p>1 sessions</p><a href='#c'>c</a></body>"
    )
    page = person_page(_snapshot(), record + "</html>", READING)
    assert (
        "<h1>Sealed</h1><p>1 sessions</p><a href='#c'>c</a></div></details></body></html>" in page
    )
    assert page.count("<body>") == page.count("</style>") == 1


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_a_cited_filing_opens_its_official_address():
    page = person_page(_snapshot(), RECORD, READING)
    opens = f'<a class="filing" href="{FILING}" target="_blank" rel="noreferrer">'
    assert f"{opens}10-Q · 2026-12-15</a>" in page  # a page of its own, framed or not
    unknown = person_page(_snapshot(), RECORD, Reading(companies=NAMES))
    assert '<span class="filing">10-Q · 2026-12-15</span>' in unknown


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_only_a_company_a_data_fault_left_out_is_said():
    """One sentence in the page's language; what the rule settled is no part of the page."""
    page = person_page(_snapshot(), RECORD, READING)
    assert f"<footer><p>{LEFT_OUT}</p>" in page
    assert KEPT not in page
    told = first_screen(_snapshot(), READING).answer()["left_out"]
    assert told == [{"words": LEFT_OUT, "tickers": ["P", "GLT"]}]
    chinese = Reading(language="zh", companies=NAMES | {"P": "永纯"})
    ((said, _),) = first_screen(_snapshot(), chinese).left_out
    assert said == "因价格无法确认，未参与选股：永纯、GLT。"  # noqa: RUF001
    assert said in _text(person_page(_snapshot(), RECORD, chinese))
    settled = _snapshot()
    del settled["left_out"]
    assert "<footer><p>" + KEPT not in person_page(settled, RECORD, READING)
    assert first_screen(settled, READING).answer()["left_out"] == []


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_the_schedules_own_line_is_said_in_the_pages_language_and_only_when_owed():
    snapshot = _snapshot()
    line = "The automatic daily run stopped when another strategy was added."
    assert line not in person_page(snapshot, RECORD, READING)
    snapshot["schedule_notices"] = {
        "schedule_goes_on_again": {"words": "the command's own"},
        "schedule_decides": {"words": "the command's own", "cases": 10, "share": "2%"},
    }
    footer = person_page(snapshot, RECORD, READING).partition("<footer>")[2]
    assert footer.startswith(f"<p>{line} It resumes from this day.</p>")
    chinese = _text(person_page(snapshot, RECORD, Reading(language="zh", companies=NAMES)))
    assert all(bound in page for page in (footer, chinese) for bound in ("10", "2%"))
    assert "已恢复" in chinese and line not in chinese


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
@pytest.mark.parametrize("language", ["en", "zh"])
def test_a_day_the_index_changed_names_who_moved_and_what_it_did(language):
    """The companies by name, and either that the day kept the list it had, or the two days the
    change was read on and the day of the person's yes; what was sold for it is named on the day
    that sells it, and the evening before says it applies from the next day."""
    reading = Reading(language=language, companies=NAMES)
    change = {
        "joined": {"NEW": "Newcomer"},
        "left": {"GLT": ""},
        "read_on": ["2026-12-21"],
        "sold": [],
        "state": "WAITS",
    }

    def said(**more):
        page = person_page(_snapshot() | {"index_changes": [change | more]}, RECORD, reading)
        return unescape(page.partition("<footer><p>")[2].partition("</p>")[0])

    waits = said()
    assert "Newcomer" in waits and "GLT" in waits and "21" not in waits
    of = {"read_on": ["2026-12-21", "2026-12-22"], "yes_at": "2026-11-03T15:00:00+00:00"}
    taken, applied = said(state="TAKEN", **of), said(state="APPLIED", sold=["GLT"], **of)
    chinese = ("12 月 21 日", "12 月 22 日", "11 月 3 日")
    days = chinese if language == "zh" else ("Dec 21", "Dec 22", "Nov 3")
    assert all(day in page for day in days for page in (taken, applied))
    assert (taken.count("GLT"), applied.count("GLT")) == (1, 2)
    alone = said(state="APPLIED", **of)
    assert taken.startswith(alone) and len(taken) > len(alone)


@pytest.mark.proves("local_application.a_dated_report_keeps_codes_to_its_full_record")
def test_the_file_needs_no_script_and_no_network_and_escapes_its_sources():
    page = person_page(_snapshot(), RECORD, READING)
    assert not re.search(r"<script|<link|<img|@import|url\(", page)
    assert set(re.findall(r'(?:src|href)="(http[^"]*)"', page)) == {FILING}
    assert "We &lt;discontinued&gt; certain contracts." in page
