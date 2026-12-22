"""A dated delivery's page as a person reads it, from in-memory sections alone."""

import re
from copy import deepcopy
from dataclasses import replace
from html import unescape

import pytest

from alphalattice.interface.local_application.person_report import Question, Reading, person_page
from tests._support.person_report import disputes_shown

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
    questions=QUESTIONS,
    filings={"0001193125-26-000001": FILING},
)
KEPT = "An unexplained one-day move is kept as reported; it may be a data error."
ASIDE = "Set aside until its next recheck; the original inputs are kept."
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
            "decided": [{"caveat": KEPT, "symbol": "MPC"}, {"caveat": ASIDE, "symbol": "GL"}]
        },
    }


def _text(page):
    """The page's words outside its full record, one line a tag."""
    front = page.partition('<details class="record">')[0].partition("</style>")[2]
    return unescape(re.sub(r"\s*\n\s*", "\n", re.sub(r"<[^>]+>", "\n", front)))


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
    """The verdict, all holdings, those to watch, the disputes, the largest, then coverage."""
    text = _text(person_page(_snapshot(), RECORD, READING))
    parts = ["Passed, 2 disputed", "3 holdings", "To watch", "Disputed\n", "Largest weight"]
    parts += ["Largest change", "Checked", "All holdings", "What the filings say"]
    tables = text.index("Disputed\n")  # past the brief, which names the same facts first
    at = [text.index(part, 0 if n < 4 else tables) for n, part in enumerate(parts)]
    assert at == sorted(at)
    watched = text[text.index("To watch") : text.index("Disputed\n")]
    assert "Oracle Corporation" in watched and "Everpure" not in watched  # LOW is not to watch
    assert "60%" in text and "Not checked" not in text


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
@pytest.mark.parametrize(
    ("outcome", "disputed", "headline"),
    [
        ("PROCEED", True, "Passed, 2 disputed"),
        ("PROCEED_WITH_NOTES", False, "Passed, no dispute"),
        ("DECLINE", True, "Not passed, 2 disputed"),
        ("DECLINE", False, "Not passed"),
        ("FOR_THE_PERSON", True, "Yours to decide, 2 disputed"),
        ("FOR_THE_PERSON", False, "Yours to decide"),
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


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
@pytest.mark.parametrize(
    ("route", "headline"),
    [
        ("NO_MATERIAL_OBJECTION", "Passed review"),
        ("ACCEPT_WITH_LIMITS", "Passed review"),
        ("REQUEST_EVIDENCE_REFRESH", "Needs newer evidence"),
        ("HUMAN_REVIEW_REQUIRED", "Yours to decide"),
        ("MATERIAL_OBJECTION", "Did not pass review"),
    ],
)
def test_without_a_committee_the_headline_is_the_reviews_route(route, headline):
    snapshot = _without("committee")
    snapshot["committee_context"] = {"stage": "STANCES", "verdict": None}  # convened, still open
    value = snapshot["sections"]["evidence_cro"]["value"]
    value["review"]["recommendation"]["route"] = route
    page = person_page(snapshot, RECORD, READING)
    assert f"</i>{headline}</h1>" in page and "Disputed" not in _text(page)


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_the_labels_speak_chinese_and_an_authors_words_stay_as_written():
    page = person_page(_snapshot(), RECORD, Reading(language="zh", companies=NAMES))
    text = _text(page)
    assert '<html lang="zh-CN">' in page and "2 只有异议" in text and "方案未改" in text
    assert "建议减" in text and "purchases outrun cash." in text.lower()
    assert "To watch" not in text and "Plan unchanged" not in text


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_a_date_with_neither_says_it_was_not_reviewed():
    """No committee and no review: the holdings stand, with nothing claimed about either."""
    text = _text(person_page(_without("committee and review"), RECORD, READING))
    assert "Not reviewed" in text and "All holdings" in text
    assert not any(part in text for part in ("To watch", "Disputed", "Checked", "filings say"))


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_nothing_disputed_and_no_exit_are_said_plainly():
    snapshot = _snapshot()
    snapshot["commentary"] = []
    snapshot["sections"]["positions"]["value"]["exit_rows"] = []
    text = _text(person_page(snapshot, RECORD, READING))
    assert "Passed, no dispute" in text and "Disputed\nNothing here" in text
    assert "Exits" not in text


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


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_a_narrow_window_reads_the_tables_and_the_coverage_first_in_a_line_each():
    """The brief says the largest holding, the largest change and the coverage; it is shown on a
    narrow window alone, after the disputes, and leaves out what a date does not have."""
    page = person_page(_snapshot(), RECORD, READING)
    order = ["<h2>To watch</h2>", "<h2>Disputed</h2>", '<ul class="brief">', "<table>"]
    at = [page.index(part) for part in order]
    assert at == sorted(at)
    brief = re.search(r'<ul class="brief">(.*?)</ul>', page, re.S)[1]
    said = [
        " ".join(re.sub(r"<[^>]+>", " ", line).split()) for line in brief.split("</li>") if line
    ]
    assert said == [
        "Largest weight Marathon Petroleum MPC 2.45% → 2.44%",
        "Largest change WDC 0.56% → exit",
        "Review Checked 60% · No new filing 40%",
    ]
    bare = person_page(_without({"committee", "review"}), RECORD, READING)
    assert bare.partition('<ul class="brief">')[2].partition("</ul>")[0].count("<li>") == 2
    style = person_page(_snapshot(), RECORD, READING).partition("</style>")[0]
    wide, narrow = style.split("@media screen and (max-width:960px)")
    hidden = ".brief,#rest,#rest~label{display:none}"
    assert hidden in wide.replace("\n", "") and ".brief{display:block" in narrow
    assert ".fold{display:none}" in narrow and ".fold{" not in wide


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_a_share_that_prints_the_same_is_marked_and_never_coloured():
    page = person_page(_snapshot(), RECORD, READING)
    rows = {row: page[page.rindex(f"<small>{row}</small></th>") :][:260] for row in ("P", "MPC")}
    assert "unchanged" in rows["P"] and 'class="still"' in rows["P"]
    assert "2.45%" in rows["MPC"] and 'class="still"' not in rows["MPC"]


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_each_date_is_named_for_what_it_is():
    """Shares before are the last close's for an estimate and the open's for observed entry."""
    snapshot = _snapshot()
    observed = deepcopy(snapshot)
    observed["sections"]["positions"]["value"]["basis"] = "OBSERVED_RESEARCH_ENTRY"
    alone = Reading(companies=NAMES)
    heads = [
        re.findall(r"<th scope=col>([^<]*)</th>", person_page(value, RECORD, reading))[:3]
        for value, reading in ((snapshot, READING), (observed, READING), (snapshot, alone))
    ]
    assert heads == [
        ["Company", "Last close 12-17", "Holding day 12-18"],
        ["Company", "Before the open 12-17", "Holding day 12-18"],
        ["Company", "Holding day 12-18", "Company"],  # nothing to compare: no share before
    ]


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
def test_a_reason_opens_its_members_words_on_its_own_holding():
    """Each disputed holding opens what that member said of it, never of another holding."""
    page = person_page(_snapshot(), RECORD, READING)
    disputes = page[page.index("<h2>Disputed</h2>") :]
    rows = re.findall(r"<li><details>(.*?)</details></li>", disputes, re.S)
    opened = [
        re.findall(r"<p><b>(.*?)</b> (.*?)</p>", row.partition("</summary>")[2]) for row in rows
    ]
    assert opened == [
        [("Risk officer", "Object on Everpure: purchases outrun cash.")],
        [
            ("Risk officer", "Object on Oracle Corporation: the amount is not stated."),
            ("Stock analyst", "Oracle Corporation is past its exit line."),
        ],
    ]
    shown = [
        re.findall(r"<i>says reduce</i> (.*?)</span>", row.partition("</summary>")[0])
        for row in rows
    ]
    assert shown == [
        ["Purchases outrun cash."],
        ["The amount is not stated.", "Oracle Corporation is past its exit line."],
    ]


def _ruled(**reading):
    """How the page says each member's objection to each holding was ruled."""
    return disputes_shown(person_page(_snapshot(), RECORD, replace(READING, **reading)))


@pytest.mark.proves("local_application.a_disputed_holding_says_how_it_was_ruled")
@pytest.mark.parametrize(
    ("ruling", "said"),
    [
        ("REJECT", "Not adopted, still open"),
        ("ADOPT", "Adopted, plan unchanged"),
        ("FOR_THE_PERSON", "Waits for you to decide"),
        ("ANSWERED", "You have answered"),
    ],
)
def test_a_ruling_is_said_of_the_message_it_answers_alone(ruling, said):
    """Two members object to one holding; the one no ruling answers says so beside the other."""
    assert _ruled(rulings={"M-CRO": ruling}) == {
        "Everpure": {"Risk officer": said},
        "Oracle Corporation": {"Risk officer": said, "Stock analyst": "Not answered, still open"},
    }


@pytest.mark.proves("local_application.a_disputed_holding_says_how_it_was_ruled")
@pytest.mark.parametrize(
    ("ruling", "said"),
    [
        ("ADOPT", "Its point was adopted"),
        ("FOR_THE_PERSON", "Its point waits for you"),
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
    assert disputes_shown(page)["Marathon Petroleum"] == {"Risk analyst": "Waits for you to decide"}
    lines = _text(page).split("\n")
    assert lines[lines.index("Its Evidence is thin.") - 1] == "objects"  # never "says reduce"
    assert "The same point again." not in page.partition('<details class="record">')[0]


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
@pytest.mark.parametrize(("disputed", "rest"), [(3, 0), (8, 5)])
def test_a_narrow_window_shows_three_disputes_whole_and_counts_the_rest(disputed, rest):
    """The largest three stand; the rest are in the page behind a count the person presses."""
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
    assert column.count('<li class="fold">') == rest == page.count('class="fold"')
    assert re.findall(r'<label for="rest">(.*?)</label>', column) == (
        [f"{rest} more"] if rest else []
    )
    assert ('<input type="checkbox" id="rest">' in column) is bool(rest)


@pytest.mark.proves("local_application.a_disputed_holding_opens_its_members_words_on_it")
def test_an_authors_short_line_stands_before_their_first_sentence():
    """A risk's line and a stance's line for a holding are shown as written, in their language."""
    snapshot = _snapshot()
    review = snapshot["sections"]["evidence_cro"]["value"]["review"]
    review["lines"] = {"ISSUE-002": "合同被取消"}
    snapshot["commentary"][1]["lines"] = {"H1": "已过卖出线"}
    lines = _text(person_page(snapshot, RECORD, READING)).split("\n")
    assert lines[lines.index("合同被取消") - 1] == "0.53%"  # beside its holding's share
    assert lines[lines.index("已过卖出线") - 1] == "says reduce"


@pytest.mark.proves("local_application.a_dated_report_keeps_codes_to_its_full_record")
def test_no_code_or_alias_stands_outside_the_record():
    """What names a record or a message by code is in the full record alone."""
    snapshot = _snapshot()
    snapshot["commentary"][0]["text"] += " H1, T4, T6, T9 and M7 rest on S24 and ISSUE-002: noted."
    page = person_page(snapshot, RECORD, READING)
    text = _text(page)
    codes = r"\b[HTSM]\d+\b|\b(?:ISSUE|FIND|SPAN)-|blake3|[A-Z]+_[A-Z]+|\b(?:OBJECT|HIGH|RESERVE)\b"
    assert re.findall(codes, text) == []
    assert "update_publication_hash blake3:0a1b" in page and "Sealed positions" in page
    assert page.index("Sealed positions") > page.index('<details class="record">')


@pytest.mark.proves("local_application.a_dated_report_keeps_codes_to_its_full_record")
@pytest.mark.parametrize("head", ["<head><style>a{}</style></head>", ""], ids=["styled", "bare"])
def test_the_full_record_keeps_all_its_document_says(head):
    """The sealed page's words and links are kept whole, whatever its own head holds."""
    record = f"<!doctype html><html lang=en>{head}<body><h1>Sealed</h1><a href='#c'>c</a></body>"
    page = person_page(_snapshot(), record + "</html>", READING)
    assert "<h1>Sealed</h1><a href='#c'>c</a></div></details></body></html>" in page
    assert page.count("<body>") == page.count("</style>") == 1


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_a_cited_filing_opens_its_official_address():
    page = person_page(_snapshot(), RECORD, READING)
    assert f'<a class="filing" href="{FILING}">10-Q · 2026-12-15</a>' in page
    unknown = person_page(_snapshot(), RECORD, Reading(companies=NAMES))
    assert '<span class="filing">10-Q · 2026-12-15</span>' in unknown


@pytest.mark.proves("local_application.a_dated_report_answers_on_its_first_screen")
def test_each_data_decision_is_the_rules_own_sentence_and_its_names():
    """Said once in the page's language, however many listings the rule decided alike."""
    snapshot = _snapshot()
    snapshot["data_decisions"]["decided"].append({"caveat": KEPT, "symbol": "P"})
    footer = person_page(snapshot, RECORD, READING).partition("<footer>")[2]
    assert f"<p>{KEPT} <b>Marathon Petroleum, Everpure</b></p><p>{ASIDE} <b>GL</b></p>" in footer
    chinese = _text(person_page(snapshot, RECORD, Reading(language="zh", companies=NAMES)))
    assert (
        "按原值保留" in chinese
        and "Marathon Petroleum、Everpure" in chinese
        and KEPT not in chinese
    )


@pytest.mark.proves("local_application.a_dated_report_keeps_codes_to_its_full_record")
def test_the_file_needs_no_script_and_no_network_and_escapes_its_sources():
    page = person_page(_snapshot(), RECORD, READING)
    assert not re.search(r"<script|<link|<img|@import|url\(", page)
    assert set(re.findall(r'(?:src|href)="(http[^"]*)"', page)) == {FILING}
    assert "We &lt;discontinued&gt; certain contracts." in page
