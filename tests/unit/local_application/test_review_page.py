"""One published review as the Workbench's two pages read it, from its sealed records in memory."""

import re

import pytest

from alphalattice.interface.local_application.person_report import (
    Reading,
    first_screen,
    person_page,
)
from alphalattice.interface.local_application.review_page import (
    Filing,
    ReviewReading,
    Stance,
    review_page,
    review_says,
    verdict_words,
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
def test_every_holding_is_in_one_group_and_one_total():
    """A share class counts on its own, and a holding the review never listed went unread."""
    page = _shown(companies={"ADI": "Analog Devices"})
    assert [row["ticker"] for row in page["holdings"]] == [
        *("ADI", "HUM", "KO", "DE", "GOOG", "NEW", "GOOGL")
    ]
    kinds = {row["ticker"]: (row["kind"], row["reached"]) for row in page["holdings"]}
    assert kinds == {
        "ADI": ("watch", "read"),
        "HUM": ("read", "read"),
        "KO": ("quiet", "quiet"),
        "DE": ("watch", "missed"),  # its risk stands from before; its new filing was not read
        "GOOG": ("watch", "read"),
        "GOOGL": ("watch", "read"),
        "NEW": ("missed", "missed"),
    }
    parts = [(part["kind"], part["count"], part["share"]) for part in page["groups"]]
    assert parts == [
        ("watch", 4, "57.00%"),
        ("read", 1, "20.00%"),
        ("quiet", 1, "15.00%"),
        ("missed", 1, "8.00%"),
    ]
    totals = [(part["reached"], part["count"], part["share"]) for part in page["totals"]]
    assert totals == [("read", 4, "65.00%"), ("quiet", 1, "15.00%"), ("missed", 2, "20.00%")]
    assert page["holdings"][0]["name"] == "Analog Devices" and page["holdings"][0]["findings"] == 2
    assert (page["date"], page["window"]) == ("2026-12-21", 30)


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
    kinds = {h["ticker"]: (h["kind"], h["reached"]) for h in page["holdings"]}
    assert kinds["KO"] == ("watch", "quiet"), "it is still a company that filed nothing"
    assert page["verdict"] == {"word": "passed_disputed", "slots": {"count": 1}, "tone": "good"}
    assert "1 只" in verdict_words(page["verdict"], "zh")["words"]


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
    assert page["risks"] == [] and [p["count"] for p in page["groups"]] == [0, 4, 1, 2]
    assert verdict_words(page["verdict"], "en")["words"] == "Passed, with limits"


@pytest.mark.proves("local_application.a_review_page_names_every_filing")
def test_a_filing_keeps_its_passages_or_why_it_went_unread():
    filings = _shown(filings=FILINGS)["filings"]
    read, unread = filings["ADI"][0], filings["DE"][0]
    assert read["passages"] == [{"id": "SPAN-1", "text": "Tax."}] and read["unread"] is None
    assert (unread["form"], unread["filed"], unread["unread"]) == ("10-K", None, "size")
    assert unread["address"] == "https://sec/2"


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
            ("Passed \u00b7 3 to watch", "\u901a\u8fc7 \u00b7 \u7559\u610f 3 \u5bb6"),
        ),
        ("ACCEPT_WITH_LIMITS", False, False, ("Not finished \u00b7 3 to watch", None)),
        ("ACCEPT_WITH_LIMITS", True, True, ("Review again \u00b7 3 to watch", None)),
    ],
    ids=["passed", "the committee is still out", "its evidence ran out"],
)
def test_the_first_line_says_the_result_and_counts_the_rows(route, decided, stale, said):
    shown = _shown(_review(route=route))
    english, chinese = said
    assert review_says(shown, "en", decided=decided, stale=stale) == english
    assert chinese in (None, review_says(shown, "zh", decided=decided, stale=stale))
    assert sum(row["kind"] == "watch" for row in shown["holdings"]) == 4
    assert [(row["ticker"], row["share"], row["line"]) for row in shown["watch"]] == [
        ("GOOG", "15.00%", "A suit."),  # both its share classes; the high risk's, the largest first
        ("DE", "12.00%", "A suit."),
        ("ADI", "30.00%", "A tax dispute."),
    ]
    assert shown["watch"][0]["tickers"] == ["GOOG", "GOOGL"]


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
    today = today_page({"compared": None, "holdings": []}, None, "", shown, "en")["cards"]["watch"]

    codes = "GOOG, GOOGL" if issues or len(against) == 2 else "GOOGL"
    assert page.count(f'<b class="co">{codes}</b>') == 1
    told = re.findall(
        r"<(?:em|b)>Risk officer</(?:em|b)> (?:<small>(.*?)</small> )?(.*?)</(?:span|p)>", page
    )
    assert [on for on, _ in told] == [on for on, _ in lines]
    assert all(words.endswith(own) for (_, words), (_, own) in zip(told, lines, strict=True))
    assert [holdings[t]["why"] for t in ("GOOG", "GOOGL")] == whys
    listed = [row["tickers"] for row in today["lists"][0]["rows"] if "GOOGL" in row["tickers"]]
    assert listed == [codes.split(", ")]
    (risk,) = [r for r in shown["risks"] if r["serious"] and "GOOGL" in r["tickers"]]
    assert {s["ticker"]: s["line"] for s in risk["stances"]} == against


@pytest.mark.proves("local_application.today_review_and_the_report_watch_one_set")
@pytest.mark.parametrize(
    ("issues", "against", "risky", "disputed"),
    [
        (ISSUES, ["KO"], ["GOOG", "DE", "ADI"], ["KO"]),
        (ISSUES, ["ADI", "GOOGL", "HUM", "KO"], ["GOOG", "DE", "ADI"], ["HUM", "KO"]),
        (ISSUES[:2], ["SOLD"], [], ["SOLD"]),
        ([], ["GOOG", "GOOGL"], [], ["GOOG"]),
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
def test_three_pages_watch_the_same_companies(issues, against, risky, disputed):
    """One review and one committee, on Today, on Review and in the report: each company once, in
    one order. A low risk is not to watch, and a sold company is only while its sale is disputed.
    Alphabet is one company, whichever of its share classes the risk or the objection is on."""
    said = {ticker: [Stance("CRO", "OBJECT", "Hold less: it is dear")] for ticker in against}
    shown = _shown(_review(issues), stances=said, outcome="PROCEED")
    today = today_page({"compared": None, "holdings": []}, None, "", shown, "en")["cards"]["watch"]
    rows = [{"name": t, "weight": f"{100 * w:.2f}%", "change": "+0.00"} for t, w in WEIGHTS.items()]
    exits = [{"name": "SOLD", "weight": "0.00%", "change": "-50.00"}]
    objection = _objection("M1", *against)
    snapshot = _delivered(rows, exits, issues, [objection] if against else [])
    report = first_screen(snapshot, Reading()).answer()
    assert (report["watch"], report["disputes"]) == (risky, disputed)
    assert [row["ticker"] for row in shown["watch"]] == [*risky, *disputed]
    assert [row["ticker"] for row in today["lists"][0]["rows"]] == [*risky, *disputed]
    count = len(risky) + len(disputed)
    assert today["count"] == count
    assert (f"{count} to watch" in review_says(shown, "en", decided=True, stale=False)) is bool(
        count
    )


@pytest.mark.proves("local_application.a_review_says_its_result_in_one_line")
def test_a_review_with_nothing_to_watch_says_its_result_alone():
    shown = _shown(_review(issues=[], route="NO_MATERIAL_OBJECTION"))
    assert review_says(shown, "en", decided=True, stale=False) == "Passed"
