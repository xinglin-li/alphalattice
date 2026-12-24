"""What the Workbench shows of one published review: its one word and what limits it, every holding
by what the review reached, each risk with its source, and the filings behind them.

One value for the two pages that show a review, its verdict and its sources. Every figure is the
sealed review's or its book's, counted and added up here; the pages only order, draw and word them.
An author's words stay as written, and what a review did not record is left out, never guessed.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.person_report import (
    Language,
    Watched,
    companies_to_watch,
    first_sentence,
    headline,
    is_serious,
    risk_tickers,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.static import format_book_weight

Reached = Literal["read", "quiet", "missed"]
KINDS: Final = ("watch", "read", "quiet", "missed")
"""A holding's groups: one to watch (`companies_to_watch`), whatever was read of it, one read with
nothing to watch, one whose company filed nothing in the window, and one the review could not
read."""

READ_STATES: Final = frozenset({"EXECUTED_WITH_FINDINGS", "EXECUTED_NO_FINDINGS", "UNSTATED"})
"""The states of a company the review read; an older review states none and read what it lists."""
AGAINST: Final = frozenset({"OBJECT", "CHALLENGE"})
"""What a committee member holds against a holding."""
_ROUTES: Final = (
    "MATERIAL_OBJECTION",
    "HUMAN_REVIEW_REQUIRED",
    "REQUEST_EVIDENCE_REFRESH",
    "ACCEPT_WITH_LIMITS",
)
"""The routes a risk asks for, the strictest first."""


_STANDS: Final = {
    "passed": "passed",
    "passed_disputed": "passed",
    "passed_limited": "passed",
    "review_passed": "passed",
    "declined": "declined",
    "declined_disputed": "declined",
    "review_failed": "declined",
    "yours": "yours",
    "yours_disputed": "yours",
    "review_stale": "again",
}
"""A review's one word (`headline`) as its first line says it: its rows say what limits it."""


@dataclass(frozen=True)
class Filing:
    """One SEC filing of a company.

    Attributes:
        accession: Its accession number.
        form: Its form, as 10-K.
        filed: Its filing date; None where the review's record names none.
        address: Its official address; None where its acquisition was not recorded.
        passages: Each passage the review quotes from it: its handle and its text.
        unread: Why it went unread: over the `size` limit, without readable `text`, never `fetched`,
            or not `admitted`; None for a filing that was read.
        missing: How many of its passages the text that was read does not hold; None where it was
            read before they were counted.
    """

    accession: str
    form: str
    filed: str | None = None
    address: str | None = None
    passages: tuple[tuple[str, str], ...] = ()
    unread: str | None = None
    missing: int | None = None


@dataclass(frozen=True)
class Stance:
    """What one committee member holds of one holding, why in the member's own short line, and how
    the chair ruled on the message that says so, where it was ruled on."""

    member: str
    position: str
    line: str = ""
    ruling: str = ""


@dataclass(frozen=True)
class ReviewReading:
    """What a review's pages need beside the sealed review.

    Attributes:
        weights: Each holding's share of the book, by its ticker.
        companies: Each ticker's recorded company name.
        filings: Each company's filings, by the review's name for the company.
        lines: The reviewer's own short line on each risk, whole, by the risk's handle.
        stances: What each committee member holds of a holding, by its ticker; none without one.
        outcome: What the committee decided; None while it has not, or without one.
    """

    weights: Mapping[str, float]
    companies: Mapping[str, str] = field(default_factory=dict)
    filings: Mapping[str, Sequence[Filing]] = field(default_factory=dict)
    lines: Mapping[str, str] = field(default_factory=dict)
    stances: Mapping[str, Sequence[Stance]] = field(default_factory=dict)
    outcome: str | None = None


def review_page(review: Mapping[str, Any], reading: ReviewReading) -> dict[str, Any]:
    """Compose the pages' one value.

    Args:
        review: The sealed review: its publication, dossier, recommendation and receipt.
        reading: The book's shares, and what the review's own records say beside it.

    Returns:
        The value both pages read: the verdict, the four groups and three totals, how many of the
        holdings read were read only in part, the companies to watch in their one order with a
        line on each, every holding, every risk and every filing.
    """
    return _Page(review, reading).value()


def review_verdict(
    review: Mapping[str, Any], stances: Mapping[str, Sequence[Stance]], outcome: str | None
) -> dict[str, Any]:
    """The review's one word (`headline`) with its slots and tone.

    Args:
        review: The sealed review's recommendation and its dossier's coverage.
        stances: What each committee member holds of a holding, by its ticker; none without one.
        outcome: What the committee decided; None while it has not, or without one.
    """
    key, slots, tone = headline(outcome, sum(_against(s) > 0 for s in stances.values()), review)
    return {"word": key, "slots": slots, "tone": tone}


def verdict_words(verdict: Mapping[str, Any], language: Language) -> dict[str, str]:
    """The verdict as the page says it: its words in one language, and its tone."""
    words = catalog_words()[f"report.{verdict['word']}"]["zh-CN" if language == "zh" else "en"]
    return {"words": words.format(**verdict["slots"]), "tone": verdict["tone"]}


def review_says(shown: Mapping[str, Any], language: Language, *, decided: bool, stale: bool) -> str:
    """The review's first line: what it came to, and how many companies to watch.

    Args:
        shown: The pages' value (`review_page`).
        language: The language of the words.
        decided: Whether its committee has decided, or none sat.
        stale: Whether its evidence ran out before the entry it was made for.
    """
    catalog, spoken = catalog_words(), "zh-CN" if language == "zh" else "en"
    stands = "again" if stale else _STANDS[shown["verdict"]["word"]] if decided else "open"
    watched = len(shown["watch"])
    said = [catalog[f"report.stands.{stands}"][spoken]]
    if watched:
        said.append(catalog["report.stands.watch"][spoken].format(n=watched))
    return " \u00b7 ".join(said)


class _Page:
    def __init__(self, review: Mapping[str, Any], reading: ReviewReading) -> None:
        self.review, self.reading = review, reading
        self.dossier: Mapping[str, Any] = review["dossier"]
        self.issuers = {t: i for i in self.dossier["issuers"] for t in i["tickers"]}
        self.held = sorted(
            ((t, w) for t, w in reading.weights.items() if w > 0), key=lambda row: (-row[1], row[0])
        )
        self.whole = math.fsum(weight for _, weight in self.held)
        self.found = Counter(
            entity
            for finding in self.dossier["findings"]
            for entity in finding["affected_entities"]
        )
        self.watched = companies_to_watch(
            review,
            [ticker for ticker, said in reading.stances.items() if _against(said)],
            {ticker: _share(weight) for ticker, weight in self.held},
        )
        self.risks = self._risks()

    def value(self) -> dict[str, Any]:
        """The pages' value; `review_page` says what it holds."""
        subject = self.dossier.get("update_subject") or {}
        recommendation = self.review["recommendation"]
        holdings = [self._holding(ticker, weight) for ticker, weight in self.held]
        return {
            "date": subject.get("entry_session"),
            "strategy": subject.get("strategy_package_id"),
            "verdict": review_verdict(self.review, self.reading.stances, self.reading.outcome),
            "said": self.review["receipt"]["submission"]["overall_rationale"],
            "window": self.dossier["coverage"].get("nothing_filed_window_days"),
            "times": {
                "published": self.review["publication"]["published_at"],
                "as_of": recommendation["evidence_as_of"],
                "expires": recommendation["evidence_expires_at"],
            },
            "groups": self._parts(holdings, "kind", KINDS),
            "totals": self._parts(holdings, "reached", KINDS[1:]),
            "partly": self._part([row["partly"] for row in holdings]),
            "watch": [self._watch(one) for one in self.watched],
            "holdings": holdings,
            "risks": self.risks,
            "filings": {
                entity: [_filing(filing) for filing in filings]
                for entity, filings in self.reading.filings.items()
            },
        }

    def _parts(
        self, holdings: Sequence[Mapping[str, Any]], by: str, order: Sequence[str]
    ) -> list[dict[str, Any]]:
        """The holdings parted by one of their own words: how many, and their share of the book."""
        return [{by: part, **self._part([row[by] == part for row in holdings])} for part in order]

    def _part(self, chosen: Sequence[bool]) -> dict[str, Any]:
        """The holdings chosen: how many, and their share of the book."""
        found = [weight for (_, weight), taken in zip(self.held, chosen, strict=True) if taken]
        return {"count": len(found), "share": _share(math.fsum(found) / (self.whole or 1.0))}

    def _holding(self, ticker: str, weight: float) -> dict[str, Any]:
        issuer = self.issuers.get(ticker)
        entity = ticker if issuer is None else issuer["entity_id"]
        reached = _reached(issuer)
        filings = self.reading.filings.get(entity, ())
        missing = None if issuer is None else issuer.get("missing_passages")
        unread = sum(filing.unread is not None for filing in filings)
        return {
            "ticker": ticker,
            "name": self.reading.companies.get(ticker, ""),
            "entity": entity,
            "share": _share(weight),
            "weight": round(100 * weight, 4),
            "reached": reached,
            "kind": "watch" if any(ticker in one.tickers for one in self.watched) else reached,
            "findings": self.found[entity],
            "unread": unread,
            "missing": missing,
            "uncounted": 0 if issuer is None else issuer.get("filings_uncounted", 0),
            "partly": reached == "read" and bool(unread or missing),
            "state": None if issuer is None else issuer.get("review_state"),
        }

    def _watch(self, one: Watched) -> dict[str, Any]:
        """A company to watch: its holdings at issue, their share together, and the first line said
        of why; none where a member only objects."""
        said = (r["title"] for r in self.risks if r["serious"] and one.ticker in r["tickers"])
        return {
            "ticker": one.ticker,
            "tickers": list(one.tickers),
            "name": self.reading.companies.get(one.ticker, ""),
            "share": _share(math.fsum(self.reading.weights.get(t, 0.0) for t in one.tickers)),
            "line": next(filter(None, said), ""),
        }

    def _risks(self) -> list[dict[str, Any]]:
        """Every risk the reviewer named, and each company to watch that only the committee objects
        to: the strictest route first, then the largest holding."""
        receipt = self.review["receipt"]
        evaluated = {v["issue_handle"]: v for v in receipt["outcome"]["issue_evaluations"]}
        ranked = [
            self._risk(issue, evaluated.get(issue["issue_handle"]) or {})
            for issue in receipt["submission"]["material_issues"]
        ]
        ranked += [(len(_ROUTES) - 1, self._objected(one)) for one in self.watched if not one.risks]
        ranked.sort(key=lambda row: (row[0], -row[1]["weight"], row[1]["id"]))
        return [risk for _, risk in ranked]

    def _risk(
        self, issue: Mapping[str, Any], evaluated: Mapping[str, Any]
    ) -> tuple[int, dict[str, Any]]:
        tickers = risk_tickers(self.review, issue)
        route = evaluated.get("route")
        rank = _ROUTES.index(route) if route in _ROUTES else len(_ROUTES)
        findings = {f["finding_handle"]: f for f in self.dossier["findings"]}
        cited = [
            span
            for handle in issue["cited_finding_handles"]
            if handle in findings
            for span in findings[handle]["supporting_span_handles"]
        ]
        line = self.reading.lines.get(issue["issue_handle"], "")
        why = issue["causal_channel"]
        return rank, {
            **self._subject(issue["issue_handle"], tickers),
            "entities": list(issue["affected_entities"]),
            "title": _without_ticker(line, tickers) or first_sentence(why),
            "why": why,
            "next": issue.get("recommendation", ""),
            "serious": is_serious(issue),
            "basis": evaluated.get("effective_interpretation", issue["evidence_interpretation"]),
            "structure": evaluated.get("structure"),
            "passages": list(dict.fromkeys(cited)),
        }

    def _objected(self, one: Watched) -> dict[str, Any]:
        """A company a member objects to that has no serious risk."""
        said = [v for ticker in one.tickers for v in self.reading.stances.get(ticker, ())]
        return {
            **self._subject(f"COMMITTEE-{one.ticker}", one.tickers),
            "entities": [],
            "title": next((v.line for v in said if v.position in AGAINST and v.line), ""),
            "why": "",
            "next": "",
            "serious": True,
            "basis": None,
            "structure": None,
            "passages": [],
        }

    def _subject(self, handle: str, tickers: Sequence[str]) -> dict[str, Any]:
        """Whose risk it is: its holdings, the largest first, and what the committee holds
        of each: a risk counts the votes on its largest."""
        weights = self.reading.weights
        ordered = sorted(tickers, key=lambda t: -weights.get(t, 0.0))
        first = ordered[0]
        judged = [(t, self.reading.stances[t]) for t in ordered if t in self.reading.stances]
        said = judged[0][1] if judged else ()
        weight = weights.get(first, 0.0)
        return {
            "id": handle,
            "tickers": ordered,
            "names": [self.reading.companies.get(t, "") for t in ordered],
            "share": _share(weight) if weight > 0 else None,
            "weight": round(100 * weight, 4),
            "stances": [
                {"ticker": t, "member": v.member, "position": v.position}
                | ({"line": v.line} if v.line else {})
                | ({"ruling": v.ruling} if v.ruling else {})
                for t, held in judged
                for v in held
            ],
            "against": _against(said),
            "reserved": sum(v.position == "RESERVE" for v in said),
        }


def _reached(issuer: Mapping[str, Any] | None) -> Reached:
    state = "" if issuer is None else issuer.get("review_state", "UNSTATED")
    if state == "NOTHING_FILED":
        return "quiet"
    return "read" if state in READ_STATES else "missed"


def _against(said: Iterable[Stance]) -> int:
    return sum(stance.position in AGAINST for stance in said)


def _share(weight: float) -> str:
    return str(format_book_weight(weight, precision=2))


def _without_ticker(line: str, tickers: Sequence[str]) -> str:
    """A risk's own short line without the ticker it opens with: its row already names it."""
    names = "|".join(re.escape(ticker) for ticker in tickers)
    return re.sub(rf"^(?:{names})[\s:,\u3001\uff0c\uff1a]+", "", " ".join(line.split()))


def _filing(filing: Filing) -> dict[str, Any]:
    return {
        "accession": filing.accession,
        "form": filing.form,
        "filed": filing.filed,
        "address": filing.address,
        "passages": [{"id": handle, "text": text} for handle, text in filing.passages],
        "unread": filing.unread,
        "missing": filing.missing,
    }
