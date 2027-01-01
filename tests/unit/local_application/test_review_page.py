"""One published review as the Workbench's two pages read it, from its sealed records in memory."""

import re
from datetime import UTC, datetime

import pytest

from alphalattice.interface.local_application import labels
from alphalattice.interface.local_application.person_report import (
    Reading,
    first_screen,
    person_page,
)
from alphalattice.interface.local_application.review_page import (
    Filing,
    ReviewReading,
    Stance,
    Turn,
    company_review,
    how_heavy,
    review_page,
    review_says,
    shared_words,
    verdict_words,
    watched_companies,
)
from alphalattice.interface.local_application.today_page import today_page

TEST_SOURCE = "src/alphalattice/interface/local_application/review_page.py"
WEIGHTS = {
    "ADI": 0.30,
    "HUM": 0.20,
    "KO": 0.15,
    "GOOG": 0.10,
    "GOOGL": 0.05,
    "DE": 0.12,
    "NEW": 0.08,
}
STATES = {
    "ADI": "EXECUTED_WITH_FINDINGS",
    "HUM": "EXECUTED_WITH_FINDINGS",
    "KO": "NOTHING_FILED",
    "GOOG": "EXECUTED_NO_FINDINGS",
    "DE": "SOURCE_MISSING",
    "SOLD": "EXECUTED_WITH_FINDINGS",
}
FILINGS = {
    "ADI": [Filing("0001-26-1", "10-K", "2026-11-24", "https://sec/1", (("SPAN-1", "Tax."),))],
    "DE": [Filing("0002-26-2", "10-K", None, "https://sec/2", unread="size")],
}


def _issue(handle, entities, why, *findings, severity="MODERATE"):
    return {
        "severity_if_true": severity,
        "issue_handle": handle,
        "affected_entities": entities,
        "causal_channel": why,
        "recommendation": "Read the next 10-Q.",
        "evidence_interpretation": "LIMITED",
        "cited_finding_handles": list(findings) or ["FIND-1"],
    }


ISSUES = [
    (_issue("ISSUE-1", ["HUM"], "A charge.", severity="LOW"), "NO_MATERIAL_OBJECTION"),
    (_issue("ISSUE-2", ["SOLD"], "It raised debt. It pays more."), "ACCEPT_WITH_LIMITS"),
    (_issue("ISSUE-3", ["ADI"], "A tax dispute.", "FIND-1", "FIND-2"), "ACCEPT_WITH_LIMITS"),
    (_issue("ISSUE-4", ["DE", "GOOG"], "A suit.", severity="HIGH"), "HUMAN_REVIEW_REQUIRED"),
]


def _review(issues=ISSUES, route="ACCEPT_WITH_LIMITS"):
    tickers = {"GOOG": ["GOOG", "GOOGL"]}
    return {
        "publication": {"published_at": "2026-12-22T22:14:04Z"},
        "recommendation": {
            "route": route,
            "evidence_as_of": "2026-12-22T22:09:35Z",
            "evidence_expires_at": "2026-12-23T13:00:14Z",
            "issuer_conclusions": [],
        },
        "dossier": {
            "update_subject": {"entry_session": "2026-12-21", "strategy_package_id": "BALANCED"},
            "issuers": [
                {"entity_id": name, "tickers": tickers.get(name, [name]), "review_state": state}
                for name, state in STATES.items()
            ],
            "findings": [
                {
                    "finding_handle": "FIND-1",
                    "affected_entities": ["ADI"],
                    "direction": "ADVERSE",
                    "summary": "A tax dispute.",
                    "supporting_span_handles": ["SPAN-1"],
                },
                {
                    "finding_handle": "FIND-2",
                    "affected_entities": ["ADI"],
                    "direction": "ADVERSE",
                    "summary": "It may pay more.",
                    "supporting_span_handles": ["SPAN-2", "SPAN-1"],
                },
            ],
            "coverage": {
                "reviewed_ending_weight_coverage": 0.65,
                "unreached_ending_weight_coverage": 0.2,
                "nothing_filed_window_days": 30,
            },
        },
        "receipt": {
            "submission": {
                "material_issues": [issue for issue, _ in issues],
                "overall_rationale": "Most findings rest on one filing.",
            },
            "outcome": {
                "issue_evaluations": [
                    {
                        "issue_handle": issue["issue_handle"],
                        "route": asked,
                        "effective_interpretation": "LIMITED",
                        "structure": "SINGLE_SOURCE",
                    }
                    for issue, asked in issues
                ]
            },
        },
    }


def _shown(review=None, **reading):
    return review_page(review or _review(), ReviewReading(weights=WEIGHTS, **reading))


@pytest.mark.proves("local_application.a_review_page_counts_every_holding_once")
def test_every_holding_stands_once_at_one_level():
    """A share class counts on its own, and a holding the review never listed went unread."""
    page = _shown(companies={"ADI": "Analog Devices"})
    assert [row["ticker"] for row in page["holdings"]] == [
        *("ADI", "HUM", "KO", "DE", "GOOG", "NEW", "GOOGL")
    ]
    levels = {row["ticker"]: (row["level"], row["reached"]) for row in page["holdings"]}
    assert levels == {
        "ADI": ("watch", "read"),
        "HUM": ("calm", "read"),
        "KO": ("quiet", "quiet"),
        "DE": ("watch", "missed"),  # its risk stands from before; its new filing was not read
        "GOOG": ("watch", "read"),
        "GOOGL": ("watch", "read"),
        "NEW": ("missed", "missed"),
    }
    parts = [(part["level"], part["count"], part["share"]) for part in page["levels"]]
    assert parts == [
        ("watch", 4, "57.00%"),
        ("minor", 0, "0.00%"),
        ("calm", 1, "20.00%"),
        ("quiet", 1, "15.00%"),
        ("missed", 1, "8.00%"),
    ]
    assert page["holdings"][0]["name"] == "Analog Devices" and page["holdings"][0]["findings"] == 2
    assert (page["date"], page["window"]) == ("2026-12-21", 30)


@pytest.mark.proves("local_application.a_book_stands_by_level_and_by_what_its_risks_are_about")
def test_the_book_stands_by_level_and_by_what_its_risks_are_about():
    """A small thing found against a holding sets it apart from one with nothing found. The topics
    stand by their share, whatever of it is to watch, and last what only a reviewer raised."""

    def found(handle, entity, topic, direction="ADVERSE"):
        return {
            "finding_handle": handle,
            "affected_entities": [entity],
            "direction": direction,
            "topic": topic,
            "summary": f"{topic} of {entity}",
            "supporting_span_handles": [],
        }

    review = _review(ISSUES[2:3])
    review["dossier"]["findings"] = [
        found("FIND-1", "ADI", "TAX"),
        found("FIND-2", "ADI", "TAX"),
        found("FIND-3", "ADI", "DEBT"),
        found("FIND-4", "HUM", "LEGAL"),
        found("FIND-5", "GOOG", "LEGAL", "MITIGATING"),
    ]
    stances = {"KO": [Stance("RISK", "OBJECT", "It trades thinly")]}
    weights = WEIGHTS | {"HUM": 0.40}
    page = review_page(review, ReviewReading(weights=weights, stances=stances))
    assert {row["ticker"]: (row["level"], row["topic"]) for row in page["holdings"]} == {
        "ADI": ("watch", "TAX"),
        "HUM": ("minor", "LEGAL"),
        "KO": ("watch", "OBJECTED"),
        "DE": ("missed", None),
        "GOOG": ("calm", None),
        "GOOGL": ("calm", None),
        "NEW": ("missed", None),
    }
    assert sum(part["count"] for part in page["levels"]) == len(WEIGHTS)
    topics = [(one["topic"], one["share"], one["watch"]["count"]) for one in page["topics"]]
    assert topics == [("LEGAL", "33.33%", 0), ("TAX", "25.00%", 1), ("OBJECTED", "12.50%", 1)]


@pytest.mark.proves("local_application.a_book_stands_by_level_and_by_what_its_risks_are_about")
def test_a_risk_weighs_more_the_larger_its_company_and_the_more_reviewers_object():
    """One small in the book that no one objects to is the lightest, and three is the most."""
    ranks = [how_heavy(share, against) for share in (0.009, 0.01) for against in (0, 1, 2, 3)]
    assert ranks == [1, 2, 3, 3, 2, 3, 3, 3]
    said = [Stance("CRO", "OBJECT", "One"), Stance("CRO", "CHALLENGE", "Two")]
    small = WEIGHTS | {"GOOG": 0.004, "GOOGL": 0.005}
    page = review_page(_review(), ReviewReading(weights=small, stances={"GOOG": said}))
    rows = page["holdings"]
    heavy = {row["ticker"]: row["heavy"] for row in rows}
    assert heavy == {"ADI": 2, "HUM": 0, "KO": 0, "DE": 2, "NEW": 0, "GOOG": 2, "GOOGL": 2}
    assert page["large"] == "1%"
    assert {row["ticker"] for row in rows if row["large"]} == {"ADI", "DE"}


@pytest.mark.proves("local_application.a_filings_words_a_reviewer_repeats_are_marked")
def test_a_filing_is_marked_where_it_says_what_the_reviewer_repeats():
    """A run of words the two share and each amount the reason names; small words alone are none."""
    text = "The company's tax dispute may cost $2.14 billion. It is one of the matters it reports."
    reason = "A loss in the company's tax dispute may cost it $2.14 a share: one of the risks."
    marked = [text[start:end] for start, end in shared_words(reason, text)]
    assert marked == ["company's tax dispute", "$2.14"]
    assert shared_words("It is one of the best.", text) == []


@pytest.mark.proves("local_application.a_review_page_names_each_risk_once_in_order")
def test_the_strictest_risk_leads_then_the_largest_holding():
    """A title is the reviewer's own line without its ticker, else the reason's first sentence."""
    risks = _shown(lines={"ISSUE-3": "ADI  所得税争议", "ISSUE-1": "HUMANA pays"})["risks"]
    assert [(r["id"], r["serious"], r["share"]) for r in risks] == [
        ("ISSUE-4", True, "12.00%"),
        ("ISSUE-3", True, "30.00%"),
        ("ISSUE-2", True, None),
        ("ISSUE-1", False, "20.00%"),
    ]
    titles = {r["id"]: r["title"] for r in risks}
    assert (titles["ISSUE-3"], titles["ISSUE-1"]) == ("所得税争议", "HUMANA pays")
    assert titles["ISSUE-2"] == "It raised debt."
    assert risks[0]["tickers"] == ["DE", "GOOG", "GOOGL"], "the largest of its holdings first"
    assert risks[1]["passages"] == ["SPAN-1", "SPAN-2"], "a passage two findings cite, once"


@pytest.mark.proves("local_application.a_review_page_says_what_the_committee_holds")
def test_a_holding_only_the_committee_objects_to_is_to_watch():
    stances = {
        "KO": [Stance("ALPHA", "OBJECT", "Its score is low"), Stance("PM", "RESERVE")],
        "ADI": [Stance("CRO", "RESERVE"), Stance("PM", "SUPPORT")],
    }
    page = _shown(stances=stances, outcome="PROCEED_WITH_NOTES")
    row = next(r for r in page["risks"] if r["tickers"] == ["KO"])
    assert (row["title"], row["why"], row["passages"]) == ("Its score is low", "", [])
    assert (row["against"], row["reserved"], row["serious"]) == (1, 1, True)
    assert row["stances"][0] == {
        "ticker": "KO",
        "member": "ALPHA",
        "position": "OBJECT",
        "line": "Its score is low",
    }
    named = next(r for r in page["risks"] if r["id"] == "ISSUE-3")
    assert (named["against"], named["reserved"]) == (0, 1)
    levels = {h["ticker"]: (h["level"], h["reached"]) for h in page["holdings"]}
    assert levels["KO"] == ("watch", "quiet"), "it is still a company that filed nothing"
    topics = {h["ticker"]: h["topic"] for h in page["holdings"]}
    assert (topics["KO"], topics["ADI"]) == ("OBJECTED", None), "a member raised it, no filing did"
    assert page["verdict"] == {"word": "passed_disputed", "slots": {"count": 1}, "tone": "good"}
    assert "1 只" in verdict_words(page["verdict"], "zh")["words"]


@pytest.mark.proves("local_application.a_company_to_watch_carries_its_reason_and_its_filing")
@pytest.mark.parametrize(
    ("line", "wrote", "on", "said"),
    [
        ("It is dear", "Its price ran up. Sell.", "KEPT_BY_RULE", "It is dear"),
        ("", "Its price ran up. Sell.", "KEPT_BY_RULE", "Its price ran up."),
        ("", "", "KEPT_BY_RULE", "A top-five weight, kept by rule past the top ranks"),
        ("", "", "RISK_GAP", "Disputed"),
    ],
    ids=["its own line", "its first sentence", "the question it is on", "no words for it"],
)
def test_a_disputed_company_says_the_most_its_member_said_of_it(line, wrote, on, said):
    """What another member wrote of the company is no reason of the one that objects."""
    stances = {
        "KO": [Stance("PM", "RESERVE", "A fair price"), Stance("CRO", "OBJECT", line, on=on)]
    }
    turns = [Turn(m, m, "STANCE", "", words=w) for m, w in (("PM", "Keep it."), ("CRO", wrote))]
    shown = _shown(_review([]), stances=stances, turns={"KO": turns})
    (row,) = watched_companies(shown, "en")
    assert (row["ticker"], row["line"], row["against"]) == ("KO", said, 1)


@pytest.mark.proves("local_application.a_review_page_says_what_the_committee_holds")
def test_an_author_s_words_name_a_strategy_and_never_its_code(monkeypatch):
    names = {"id": "TREND_G2", "title": "Trend Book", "title_zh": "趋势组合"}
    installed = labels.Label(kind="strategy", summary="A book.", summary_zh="组合", **names)
    monkeypatch.setattr(labels, "label", {"TREND_G2": installed}.get)
    review = _review([(_issue("ISSUE-1", ["ADI"], "TREND_G2 holds it."), "ACCEPT_WITH_LIMITS")])
    review["receipt"]["submission"]["overall_rationale"] = "The Trend Book TREND_G2 passes."
    page = _shown(review)
    assert (page["said"], page["risks"][0]["why"]) == (
        "The Trend Book passes.",
        "Trend Book holds it.",
    )


@pytest.mark.proves("local_application.a_review_page_says_what_the_committee_holds")
def test_a_risk_on_several_companies_keeps_what_was_said_of_each():
    """One risk stands on them all, and counts the votes on its largest."""
    stances = {
        "GOOGL": [Stance("CRO", "OBJECT", "Drop it: a court ruled against it")],
        "DE": [Stance("CRO", "RESERVE"), Stance("RISK", "OBJECT", "Hold less: orders fell")],
    }
    page = _shown(stances=stances)
    (risk,) = [r for r in page["risks"] if {"DE", "GOOGL"} <= {*r["tickers"]}]
    assert [(s["ticker"], s["member"], s.get("line")) for s in risk["stances"]] == [
        ("DE", "CRO", None),
        ("DE", "RISK", "Hold less: orders fell"),
        ("GOOGL", "CRO", "Drop it: a court ruled against it"),
    ]
    assert (risk["against"], risk["reserved"]) == (1, 1)


@pytest.mark.proves("local_application.a_review_page_names_each_risk_once_in_order")
def test_a_review_with_no_risk_and_no_committee_claims_neither():
    page = _shown(_review([], "NO_MATERIAL_OBJECTION"))
    assert page["risks"] == [] and [p["count"] for p in page["levels"]] == [0, 1, 3, 1, 2]
    assert verdict_words(page["verdict"], "en")["words"] == "Passed, with reservations"


@pytest.mark.proves("local_application.a_review_page_names_every_filing")
def test_a_filing_keeps_its_passages_or_why_it_went_unread():
    filings = _shown(_review(issues=[]), filings=FILINGS)["filings"]
    read, unread = filings["ADI"][0], filings["DE"][0]
    assert read["passages"] == [{"id": "SPAN-1", "text": "Tax."}] and read["unread"] is None
    assert (unread["form"], unread["filed"], unread["unread"]) == ("10-K", None, "size")
    assert unread["address"] == "https://sec/2"


@pytest.mark.proves("local_application.a_review_page_says_what_the_committee_holds")
def test_an_opened_company_has_its_filings_and_its_reviewers():
    """The line a reviewer drew from each filing, a risk's first, and each reviewer's own stance,
    the objection first; one the review found nothing of has no such part."""
    turns = {
        "ADI": [
            Turn("m1", "PM", "STANCE", "t1", position="SUPPORT", words="Keep it."),
            Turn("m2", "CRO", "STANCE", "t2", position="OBJECT", words="Tax first."),
            Turn("m3", "ALPHA", "CHALLENGE", "t3", under="m2", position="OBJECT", words="Why?"),
            Turn("m4", "RISK", "STANCE", "t4", words="See the note."),
        ]
    }
    page = _shown(filings=FILINGS, lines={"ISSUE-3": "ADI: A tax dispute"}, turns=turns)
    adi, unread = company_review(page, "ADI"), company_review(page, "DE")
    assert adi["filings"] == [
        {
            "accession": "0001-26-1",
            "form": "10-K",
            "filed": "2026-11-24",
            "address": "https://sec/1",
            "said": "A tax dispute",
        }
    ]
    assert adi["stances"] == [
        {"id": "m2", "member": "CRO", "position": "OBJECT", "said": "Tax first."},
        {"id": "m1", "member": "PM", "position": "SUPPORT", "said": "Keep it."},
        {"id": "m4", "member": "RISK", "said": "See the note."},
    ]
    (row,) = unread.pop("filings")
    assert (row["unread"], row.keys() & {"filed", "said"}, unread) == ("size", set(), {})
    assert company_review(page, "KO") == company_review(page, "NOT-HELD") == {}
    first = {**page, "risks": [], "holdings": [dict(page["holdings"][0])]}
    first["holdings"][0]["found"] = [{"words": "It owes more tax.", "passages": ["SPAN-1"]}]
    assert company_review(first, "ADI")["filings"][0]["said"] == "It owes more tax."


@pytest.mark.proves("local_application.a_review_page_names_every_filing")
def test_a_company_read_in_part_says_what_is_missing():
    """A company's passages missing, and its filings with no count, are its sealed review's own."""
    review = _review()
    for issuer in review["dossier"]["issuers"]:
        issuer |= {
            "ADI": {"missing_passages": 3, "filings_uncounted": 2},
            "DE": {"missing_passages": 3},
            "HUM": {"missing_passages": 0, "filings_uncounted": 1},
        }.get(issuer["entity_id"], {})
    page = _shown(
        review,
        filings={
            "ADI": [Filing("0001-26-1", "10-K", missing=3)],
            "HUM": [Filing("0005-26-5", "8-K", missing=0), Filing("0005-26-6", "8-K")],
            "DE": [Filing("0002-26-2", "10-K", unread="size")],
            "GOOG": [Filing("0003-26-3", "8-K", unread="text"), Filing("0003-26-4", "8-K")],
        },
    )
    parts = {
        row["ticker"]: (row["unread"], row["missing"], row["uncounted"], row["partly"])
        for row in page["holdings"]
    }
    assert parts == {
        "ADI": (0, 3, 2, True),
        "HUM": (0, 0, 1, False),
        "KO": (0, None, 0, False),
        "DE": (1, 3, 0, False),  # none of it was read, so it is not read in part
        "GOOG": (1, None, 0, True),
        "GOOGL": (1, None, 0, True),
        "NEW": (0, None, 0, False),
    }
    assert page["partly"] == {"count": 3, "share": "45.00%"}
    assert page["whole"] == {"count": 1, "share": "20.00%"}
    assert [filing["missing"] for filing in page["filings"]["ADI"]] == [3]
    assert [filing["missing"] for filing in page["filings"]["GOOG"]] == [None, None]


@pytest.mark.proves("local_application.a_review_says_its_result_in_one_line")
@pytest.mark.parametrize(
    ("route", "decided", "stale", "said"),
    [
        (
            "ACCEPT_WITH_LIMITS",
            True,
            False,
            ("Passed, with reservations", "\u901a\u8fc7\uff0c\u6709\u4fdd\u7559\u610f\u89c1"),
        ),
        ("ACCEPT_WITH_LIMITS", False, False, ("Incomplete", None)),
        ("ACCEPT_WITH_LIMITS", True, True, ("Review again", None)),
    ],
    ids=["passed", "the committee is still out", "its evidence ran out"],
)
def test_the_first_line_says_the_result_or_what_keeps_it_from_standing(route, decided, stale, said):
    shown = _shown(_review(route=route))
    english, chinese = said
    assert review_says(shown, "en", decided=decided, stale=stale) == english
    assert chinese in (None, review_says(shown, "zh", decided=decided, stale=stale))
    assert shown["levels"][0]["count"] == 4
    assert [(row["ticker"], row["share"], row["line"]) for row in shown["watch"]] == [
        ("ADI", "30.00%", "A tax dispute."),
        ("GOOG", "15.00%", "A suit."),  # both its share classes
        ("DE", "12.00%", "A suit."),
    ]
    assert shown["watch"][1]["tickers"] == ["GOOG", "GOOGL"]


def _objection(message, *tickers, words="It is dear."):
    """One message of the reviewer against these holdings, as a delivery keeps it."""
    holdings = ", ".join(f"H{at} ({t}, 1.00%)" for at, t in enumerate(tickers, 1))
    said = {"holdings": holdings, "member": "CRO", "message": message}
    return {"position": "OBJECT", "text": words, "attribution_words": said}


def _delivered(rows, exits, issues, commentary):
    return {
        "sections": {
            "positions": {"value": {"position_rows": rows, "exit_rows": exits}},
            "evidence_cro": {"value": {"review": _review(issues)}},
        },
        "commentary": commentary,
        "committee_context": {"verdict": {"outcome": "PROCEED"}},
    }


def _listed(shown):
    """The companies on watch as the day's own pages list them."""
    page = shown | {"companies": watched_companies(shown, "en")}
    day = {"holdings": [], "counts": {}, "compared": None, "top": {"now": "0.0%", "before": ""}}
    now = datetime(2026, 12, 23, tzinfo=UTC)
    waits = {"result": None, "first": "2026-12-24", "due": now, "picked": "2026-12-22"}
    facts = waits | {"sectors": {}, "listed": {}, "chosen": {}, "put_off": []}
    return today_page(day, facts, page, "en", now=now, names={})["reviewed_as"]["companies"]


DEAR, RULED = "It is dear.", "A court ruled against it."


@pytest.mark.proves("local_application.today_review_and_the_report_watch_one_set")
@pytest.mark.parametrize(
    ("issues", "against", "lines", "whys"),
    [
        ([], {"GOOG": DEAR, "GOOGL": DEAR}, [("GOOG, GOOGL", DEAR)], [DEAR, DEAR]),
        (
            [],
            {"GOOG": DEAR, "GOOGL": RULED},
            [("GOOG", DEAR), ("GOOGL", RULED)],
            [DEAR, RULED],
        ),
        ([], {"GOOGL": RULED}, [("", RULED)], ["", RULED]),
        (ISSUES, {"GOOGL": RULED}, [("GOOGL", RULED)], ["A suit.", "A suit."]),
    ],
    ids=[
        "the same words on both",
        "different words",
        "one class alone",
        "one class alone, of a company with a risk",
    ],
)
def test_a_company_of_two_share_classes_says_each_objection_of_its_own_holdings(
    issues, against, lines, whys
):
    """One row on every page, and one line for both classes only in the same words. Other words
    are a line of their own, with their own holding's code, and its own reason where it opens."""
    said = {ticker: [Stance("CRO", "OBJECT", words)] for ticker, words in against.items()}
    shown = _shown(_review(issues), stances=said, outcome="PROCEED")
    rows = [{"name": t, "weight": f"{100 * w:.2f}%", "change": "+0.00"} for t, w in WEIGHTS.items()]
    spoken = [_objection(f"M-{t}", t, words=words) for t, words in against.items()]
    snapshot = _delivered(rows, [], issues, spoken)

    (page,) = re.findall(
        r'<div class="two answers">(.*?)</section></div>',
        person_page(snapshot, "", Reading()),
        re.S,
    )
    page = re.sub(r'<span class="ruled">.*?</span>', "", page)
    holdings = {
        row["ticker"]: row for row in first_screen(snapshot, Reading()).answer()["holdings"]
    }

    codes = "GOOG, GOOGL" if issues or len(against) == 2 else "GOOGL"
    assert page.count(f'<b class="co">{codes}</b>') == 1
    told = re.findall(
        r"<(?:em|b)>Reviewer</(?:em|b)> (?:<small>(.*?)</small> )?(.*?)</(?:span|p)>", page
    )
    assert [on for on, _ in told] == [on for on, _ in lines]
    assert all(words.endswith(own) for (_, words), (_, own) in zip(told, lines, strict=True))
    assert [holdings[t]["why"] for t in ("GOOG", "GOOGL")] == whys
    listed = [row["tickers"] for row in _listed(shown) if "GOOGL" in row["tickers"]]
    assert listed == [codes.split(", ")]
    (risk,) = [r for r in shown["risks"] if r["serious"] and "GOOGL" in r["tickers"]]
    assert {s["ticker"]: s["line"] for s in risk["stances"]} == against


@pytest.mark.proves("local_application.today_review_and_the_report_watch_one_set")
@pytest.mark.parametrize(
    ("issues", "against", "watched", "alone"),
    [
        (ISSUES, ["KO"], ["KO", "ADI", "GOOG", "DE"], ["KO"]),
        (
            ISSUES,
            ["ADI", "GOOGL", "HUM", "KO"],
            ["ADI", "HUM", "GOOG", "KO", "DE"],
            ["HUM", "KO"],
        ),
        (ISSUES[:2], ["SOLD"], ["SOLD"], ["SOLD"]),
        ([], ["GOOG", "GOOGL"], ["GOOG"], ["GOOG"]),
        ([], [], [], []),
    ],
    ids=[
        "a dispute alone",
        "a risk and a dispute",
        "sold, and disputed",
        "two share classes disputed",
        "a day with none",
    ],
)
def test_three_pages_watch_the_same_companies(issues, against, watched, alone):
    """One review and one committee, on Today, on Risks and in the report: each company once, in
    one order, those disputed first and then the largest; the report sets apart those disputed
    `alone`."""
    said = {ticker: [Stance("CRO", "OBJECT", "Hold less: it is dear")] for ticker in against}
    shown = _shown(_review(issues), stances=said, outcome="PROCEED")
    rows = [{"name": t, "weight": f"{100 * w:.2f}%", "change": "+0.00"} for t, w in WEIGHTS.items()]
    exits = [{"name": "SOLD", "weight": "0.00%", "change": "-50.00"}]
    objection = _objection("M1", *against)
    snapshot = _delivered(rows, exits, issues, [objection] if against else [])
    report = first_screen(snapshot, Reading()).answer()
    assert report["watch"] == [ticker for ticker in watched if ticker not in alone]
    assert report["disputes"] == alone
    assert [row["ticker"] for row in shown["watch"]] == watched
    assert [row["ticker"] for row in _listed(shown)] == watched


@pytest.mark.proves("local_application.a_company_to_watch_carries_its_reason_and_its_filing")
def test_a_company_to_watch_says_its_reason_and_the_filing_it_rests_on():
    """In the review's own order, a company once whatever share classes of it are held; the quoted
    passage is the first that is prose."""
    dear, unsure = Stance("RISK", "CHALLENGE", "It is dear"), Stance("PM", "RESERVE")
    stances = {"KO": [Stance("ALPHA", "OBJECT")], "HUM": [dear, unsure]}
    stances |= {"GOOG": [dear], "GOOGL": [dear, unsure]}
    table = Filing("0001-26-1", "10-K", "2026-11-24", "https://sec/1", (("SPAN-1", "Columns: a"),))
    prose = Filing("0001-26-7", "8-K", "2026-12-04", "https://sec/7", (("SPAN-2", "Tax."),))
    shown = _shown(stances=stances, filings={"ADI": [table, prose]}, lines={"ISSUE-3": "Tax"})
    rows = {row["ticker"]: row for row in watched_companies(shown, "en")}
    assert [(t, row["line"], row["form"], row["filed"]) for t, row in rows.items()] == [
        ("HUM", "It is dear", "", ""),
        ("GOOG", "A suit.", "10-K", "2026-11-24"),
        ("KO", "Disputed", "", ""),
        ("ADI", "Tax", "8-K", "2026-12-04"),
        ("DE", "A suit.", "10-K", "2026-11-24"),
    ]
    (risk,) = rows["ADI"]["risks"]
    assert (risk["why"], risk["next"]) == ("A tax dispute.", "Read the next 10-Q.")
    quote = {"text": "Tax.", "form": "8-K", "filed": "2026-12-04", "address": "https://sec/7"}
    assert risk["quote"] == quote | {"marks": []}
    assert [rows[ticker]["against"] for ticker in ("GOOG", "DE", "HUM", "KO")] == [1, 0, 1, 1]
    said = [(s["member"], s["position"], s["on"]) for s in rows["GOOG"]["said"]]
    assert said == [("RISK", "CHALLENGE", ["GOOG", "GOOGL"]), ("PM", "RESERVE", ["GOOGL"])]


@pytest.mark.proves("local_application.a_company_to_watch_carries_its_reason_and_its_filing")
def test_a_minor_risk_puts_no_company_on_the_list():
    assert "HUM" not in {row["ticker"] for row in watched_companies(_shown(), "en")}
    assert watched_companies(_shown(_review([], "NO_MATERIAL_OBJECTION")), "en") == []
