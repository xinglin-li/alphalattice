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
from dataclasses import asdict, dataclass, field
from typing import Any, Final, Literal

from alphalattice.interface.local_application.labels import by_name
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
LEVELS: Final = ("watch", "minor", "calm", "quiet", "missed")
"""How a holding stands, the gravest first: one to watch (`companies_to_watch`), whatever was read
of it; of the others read, one something was found against, however small, and one nothing was; one
whose company filed nothing in the window; and one the review could not read."""
_RISKY: Final = LEVELS[:2]

READ_STATES: Final = frozenset({"EXECUTED_WITH_FINDINGS", "EXECUTED_NO_FINDINGS", "UNSTATED"})
"""The states of a company the review read; an older review states none and read what it lists."""
AGAINST: Final = frozenset({"OBJECT", "CHALLENGE"})
"""What a committee member holds against a holding."""
_STANCES: Final = ("OBJECT", "RESERVE", "SUPPORT", None)
"""What a member's stance can hold of a holding, the objection first; None where it only names
it."""
_RAISED: Final = "OBJECTED"
"""What the risk of a company is about where only a member's objection says so."""
_LARGE: Final = 0.01
"""The share of the book from which a company is large in it: were it to halve, the book would lose
a two-hundredth."""
_HEAVIEST: Final = 3
_WORD: Final = re.compile(r"[$\u20ac\u00a3]?[^\W_]+(?:[.,'\u2019/&-][^\W_]+)*%?")
"""A word or a figure, as one reads it: `$2.14`, `10-K`, `company's`."""
_SHARED: Final = 3
"""How many words in a row a reviewer's reason and a filing share before they are marked."""
_OURS: Final = re.compile(
    r"^\[(?:Table of [^\]]*canonical text[^\]]*|rows \d+-\d+ of \d+)\]$\n?|^Caption: ", re.MULTILINE
)
"""What the reading of a filing wrote into its text: a table left out, which rows of one stand."""
_TABLE: Final = "Columns: "
"""How a passage taken from a filing's table opens."""
_ROUTES: Final = (
    "MATERIAL_OBJECTION",
    "HUMAN_REVIEW_REQUIRED",
    "REQUEST_EVIDENCE_REFRESH",
    "ACCEPT_WITH_LIMITS",
)
"""The routes a risk asks for, the strictest first."""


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
    """What one committee member holds of one holding, why in the member's own short line, how the
    chair ruled on the message that says so, where it was ruled on, and the question it was taken
    `on`, by its kind."""

    member: str
    position: str
    line: str = ""
    ruling: str = ""
    on: str = ""


@dataclass(frozen=True)
class Turn:
    """One message of the committee that speaks of a holding.

    Attributes:
        id: The message's own name on its floor.
        member: Who wrote it.
        kind: What it is: a stance, a challenge, a reply, a ruling or the verdict.
        at: When it was said.
        under: The message it answers, where that one speaks of the holding too.
        seconds: How long after that one it came; None without one.
        position: What it holds of the holding; None where it takes no position.
        outcome: What a ruling or the verdict decided.
        words: What it says of the holding, in the member's own words.
        whole: The whole message.
    """

    id: str
    member: str
    kind: str
    at: str
    under: str | None = None
    seconds: int | None = None
    position: str | None = None
    outcome: str | None = None
    words: str = ""
    whole: str = ""


@dataclass(frozen=True)
class ReviewReading:
    """What a review's pages need beside the sealed review.

    Attributes:
        weights: Each holding's share of the book, by its ticker.
        companies: Each ticker's recorded company name.
        filings: Each company's filings, by the review's name for the company.
        lines: The reviewer's own short line on each risk, whole, by the risk's handle.
        stances: What each committee member holds of a holding, by its ticker; none without one.
        turns: What the committee said of a holding, in the order it was said, by its ticker.
        outcome: What the committee decided; None while it has not, or without one.
    """

    weights: Mapping[str, float]
    companies: Mapping[str, str] = field(default_factory=dict)
    filings: Mapping[str, Sequence[Filing]] = field(default_factory=dict)
    lines: Mapping[str, str] = field(default_factory=dict)
    stances: Mapping[str, Sequence[Stance]] = field(default_factory=dict)
    turns: Mapping[str, Sequence[Turn]] = field(default_factory=dict)
    outcome: str | None = None


def review_page(review: Mapping[str, Any], reading: ReviewReading) -> dict[str, Any]:
    """Compose the pages' one value.

    Args:
        review: The sealed review: its publication, dossier, recommendation and receipt.
        reading: The book's shares, and what the review's own records say beside it.

    Returns:
        The value the page reads: the verdict, the holdings by how they stand and by what their
        risks are about, how many of those read were read only in part, the companies to watch in
        their one order with a line on each, every holding, every risk, every filing and what the
        committee said of a holding. `large` is the share of the book from which a company weighs
        more (`how_heavy`), and each holding says whether its own company has it.
    """
    return _Page(review, reading).value()


def review_watch(
    review: Mapping[str, Any],
    stances: Mapping[str, Sequence[Stance]],
    weights: Mapping[str, float],
) -> tuple[Watched, ...]:
    """The companies a review says to watch (`companies_to_watch`), its committee's objections
    among them.

    Args:
        review: The sealed review's receipt and its dossier's issuers.
        stances: What each committee member holds of a holding, by its ticker; none without one.
        weights: Each holding's share of the book, by its ticker.
    """
    disputed = [ticker for ticker, said in stances.items() if _against(said)]
    return companies_to_watch(
        review, disputed, {ticker: _share(weight) for ticker, weight in weights.items()}
    )


def how_heavy(share: float, against: int) -> int:
    """How heavy a risk to watch weighs, from one to three: one for the risk, one more where the
    company is large in the book (`_LARGE`), and one for each reviewer who objects to it. A risk
    that is not one to watch is one.

    Args:
        share: The company's part of the book, all its holdings at issue together.
        against: How many reviewers object to it.
    """
    return min(_HEAVIEST, 1 + (share >= _LARGE) + against)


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
    """The review's first line: what it came to, or what keeps that from standing.

    Args:
        shown: The pages' value (`review_page`).
        language: The language of the words.
        decided: Whether its committee has decided, or none sat.
        stale: Whether its evidence ran out before the entry it was made for.
    """
    if decided and not stale:
        return verdict_words(shown["verdict"], language)["words"]
    stands = catalog_words()["report.stands.again" if stale else "report.stands.open"]
    return stands["zh-CN" if language == "zh" else "en"]


def watched_companies(shown: Mapping[str, Any], language: Language) -> list[dict[str, Any]]:
    """Each company to watch as a person reads it, in the review's own order (`shown["watch"]`).

    Args:
        shown: The pages' value (`review_page`).
        language: The language of the page's own words; an author's stay as written.

    Returns:
        For each, its holdings at issue, its name and its share; `line`, its reason, else the
        question a member objects on, with the `form` and the day `filed` of what that rests on;
        its `risks`, each with why it matters, what to look for next and the filing's own words;
        and what each reviewer holds of it, with how many of them are `against`.
    """
    spoken: Final = "zh-CN" if language == "zh" else "en"
    sources = {
        passage["id"]: {**{key: filing[key] for key in ("form", "filed", "address")}, **passage}
        for filings in shown["filings"].values()
        for filing in filings
        for passage in filing["passages"]
    }
    words = catalog_words()
    rows = []
    for one in shown["watch"]:
        held = set(one["tickers"])
        own = [r for r in shown["risks"] if r["serious"] and not held.isdisjoint(r["tickers"])]
        risks = [_told(risk, sources) for risk in own]
        said = _voices(s for risk in own for s in risk["stances"] if s["ticker"] in held)
        named = next((risk for risk in risks if risk["title"]), None)
        quote = (named and named["quote"]) or {}
        asked = words.get(f"report.point.{one['on'].lower()}", words["report.disputes"])
        rows.append(
            {
                **{key: one[key] for key in one if key != "on"},
                "line": one["line"] or asked[spoken],
                "form": quote.get("form") or "",
                "filed": quote.get("filed") or "",
                "risks": risks,
                "said": said,
                "against": len({s["member"] for s in said if s["position"] in AGAINST}),
            }
        )
    return rows


def company_review(shown: Mapping[str, Any], ticker: str) -> dict[str, list[dict[str, Any]]]:
    """What a review found of one holding, for the page that opens the company.

    Args:
        shown: The pages' value (`review_page`).
        ticker: The holding's ticker.

    Returns:
        `filings`, each filing of the company the review took up, with what was `said` of it: the
        one line a reviewer drew from it, a risk's before a finding's; and `stances`, each
        reviewer's own, the objections first, with what was `said`. What the review does not hold
        is left out: a field without a value, a list without a row, and all of it for a company
        that is no holding of it.
    """
    holding = next((one for one in shown["holdings"] if one["ticker"] == ticker), None)
    if holding is None:
        return {}
    lines = [(r["title"], r["passages"]) for r in shown["risks"] if ticker in r["tickers"]]
    lines += [(found["words"], found["passages"]) for found in holding["found"]]

    def drawn(filing: Mapping[str, Any]) -> str:
        own = {passage["id"] for passage in filing["passages"]}
        return next((line for line, cited in lines if line and not own.isdisjoint(cited)), "")

    filings = [
        {key: filing[key] for key in ("accession", "form", "filed", "address", "unread")}
        | {"said": drawn(filing)}
        for filing in shown["filings"].get(holding["entity"], ())
    ]
    stances = [
        {**{key: turn[key] for key in ("id", "member", "position")}, "said": turn["words"]}
        for turn in shown["turns"].get(ticker, ())
        if turn["kind"] == "STANCE" and turn["under"] is None
    ]
    stances.sort(key=lambda one: _STANCES.index(one["position"]))
    parts = {"filings": filings, "stances": stances}
    return {
        part: [{key: value for key, value in row.items() if value} for row in rows]
        for part, rows in parts.items()
        if rows
    }


def _voices(stances: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """What the members hold of a company, each once with the holdings it is `on`: one line says
    what is on several only where the member, the ruling and every word are the same."""
    found: dict[tuple[str, ...], dict[str, Any]] = {}
    for stance in stances:
        same = tuple(stance.get(key, "") for key in ("member", "position", "ruling", "line"))
        on = found.setdefault(same, {**stance, "on": []})["on"]
        if stance["ticker"] not in on:
            on.append(stance["ticker"])
    return [{key: said[key] for key in said if key != "ticker"} for said in found.values()]


def _told(risk: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """A risk with one passage behind it: the first that is prose, else the first of a table."""
    cited = [sources[handle] for handle in risk["passages"] if handle in sources]
    prose = [one for one in cited if not one["text"].startswith(_TABLE)]
    quote = next(iter(prose or cited), None)
    return {
        **{key: risk[key] for key in ("title", "why", "next")},
        "quote": quote
        and {
            **{key: quote[key] for key in ("text", "form", "filed", "address")},
            "marks": risk["marks"].get(quote["id"], []),
        },
    }


def shared_words(reason: str, text: str) -> list[list[int]]:
    """Where a filing's text says what a reviewer's reason repeats of it: each run of words the two
    share in the same order, and each amount or share the reason names, as its first and last place
    in the text. A run of small words alone is none.

    Args:
        reason: Why the reviewer named the risk.
        text: The filing's own words.

    Returns:
        The places in order, two that touch as one.
    """
    said = [_plain(word) for word in _WORD.findall(reason)]
    runs = {tuple(said[i : i + _SHARED]) for i in range(len(said) - _SHARED + 1)}
    runs = {run for run in runs if sum(len(word) > _SHARED + 1 for word in run) > 1}
    amounts = {word for word in said if re.search(r"\d", word) and re.search(r"[$%.,]", word)}
    found = [(match.span(), _plain(match.group())) for match in _WORD.finditer(text)]
    words = [word for _, word in found]
    taken = {i for i, word in enumerate(words) if word in amounts}
    for i in range(len(words) - _SHARED + 1):
        if tuple(words[i : i + _SHARED]) in runs:
            taken.update(range(i, i + _SHARED))
    places: list[list[int]] = []
    before = -2
    for i in sorted(taken):
        (start, end), _ = found[i]
        if i == before + 1:
            places[-1][1] = end
        else:
            places.append([start, end])
        before = i
    return places


def _bad(finding: Mapping[str, Any]) -> bool:
    """Whether a finding speaks against its company, wholly or in part."""
    return finding.get("direction") != "MITIGATING"


def _own_words(text: str) -> str:
    """A passage as the filing says it, without what our reading wrote into it."""
    return re.sub(r"\n{3,}", "\n\n", _OURS.sub("", text)).strip()


def _plain(word: str) -> str:
    return word.casefold().replace("\u2019", "'")


class _Page:
    def __init__(self, review: Mapping[str, Any], reading: ReviewReading) -> None:
        self.review, self.reading = review, reading
        self.dossier: Mapping[str, Any] = review["dossier"]
        self.issuers = {t: i for i in self.dossier["issuers"] for t in i["tickers"]}
        self.held = sorted(
            ((t, w) for t, w in reading.weights.items() if w > 0), key=lambda row: (-row[1], row[0])
        )
        self.whole = math.fsum(weight for _, weight in self.held)
        self.found: dict[str, list[Mapping[str, Any]]] = {}
        for finding in self.dossier["findings"]:
            for entity in finding["affected_entities"]:
                self.found.setdefault(entity, []).append(finding)
        self.texts = {
            handle: _own_words(text)
            for filings in reading.filings.values()
            for filing in filings
            for handle, text in filing.passages
        }
        self.watched = review_watch(review, reading.stances, dict(self.held))
        self.heavy = {ticker: self._heavy(one) for one in self.watched for ticker in one.tickers}
        self.large = {
            ticker
            for one in self.watched
            if self._share_of(one) >= _LARGE
            for ticker in one.tickers
        }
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
            "said": by_name(self.review["receipt"]["submission"]["overall_rationale"]),
            "window": self.dossier["coverage"].get("nothing_filed_window_days"),
            "times": {
                "published": self.review["publication"]["published_at"],
                "as_of": recommendation["evidence_as_of"],
                "expires": recommendation["evidence_expires_at"],
            },
            "large": f"{100 * _LARGE:g}%",
            "levels": self._parts(holdings, "level", LEVELS),
            "topics": self._topics(holdings),
            "whole": self._part([r["reached"] == "read" and not r["partly"] for r in holdings]),
            "partly": self._part([row["partly"] for row in holdings]),
            "watch": [self._watch(one) for one in self.watched],
            "holdings": holdings,
            "risks": self.risks,
            "filings": {
                entity: [_filing(filing) for filing in filings]
                for entity, filings in self.reading.filings.items()
            },
            "turns": {
                ticker: [asdict(turn) for turn in turns]
                for ticker, turns in self.reading.turns.items()
            },
        }

    def _heavy(self, one: Watched) -> int:
        """How heavy a company to watch weighs (`how_heavy`)."""
        held = self.reading.stances
        against = {v.member for t in one.tickers for v in held.get(t, ()) if _against([v])}
        return how_heavy(self._share_of(one), len(against))

    def _share_of(self, one: Watched) -> float:
        """A company's part of the book, all its holdings at issue together."""
        return math.fsum(self.reading.weights.get(t, 0.0) for t in one.tickers)

    def _parts(
        self, holdings: Sequence[Mapping[str, Any]], by: str, order: Sequence[str]
    ) -> list[dict[str, Any]]:
        """The holdings parted by one of their own words: how many, and their share of the book."""
        return [{by: part, **self._part([row[by] == part for row in holdings])} for part in order]

    def _topics(self, holdings: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """The holdings with a risk by what it is about, each once: how many and their share of the
        book, of all of them, to watch and minor. The kinds a filing names come first, the largest
        share before the rest, then those no filing names, and last those a reviewer raised."""

        def those(topic: str | None, *levels: str) -> list[bool]:
            return [row["topic"] == topic and row["level"] in levels for row in holdings]

        def weigh(topic: str | None) -> float:
            return -math.sumprod([weight for _, weight in self.held], those(topic, *_RISKY))

        topics = {row["topic"] for row in holdings if row["level"] in _RISKY}
        return [
            {
                "topic": topic,
                **self._part(those(topic, *_RISKY)),
                "watch": self._part(those(topic, "watch")),
                "minor": self._part(those(topic, "minor")),
            }
            for topic in sorted(
                topics, key=lambda one: (one == _RAISED, one is None, weigh(one), one or "")
            )
        ]

    def _topic(self, ticker: str, found: Sequence[Mapping[str, Any]]) -> str | None:
        """What a holding's risk is about: the topic most of what its serious risks cite is on, or
        most of what was found against it; where none says, that a member raised it (`_RAISED`),
        and None without that either."""
        cited = {
            handle
            for risk in self.risks
            if risk["serious"] and ticker in risk["tickers"]
            for handle in risk["cited"]
        }
        said = [f for f in found if f["finding_handle"] in cited] or [f for f in found if _bad(f)]
        topics = Counter(f["topic"] for f in said if f.get("topic"))
        raised = _RAISED if _against(self.reading.stances.get(ticker, ())) else None
        return topics.most_common(1)[0][0] if topics else raised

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
        found = self.found.get(entity, [])
        watched = any(ticker in one.tickers for one in self.watched)
        return {
            "ticker": ticker,
            "name": self.reading.companies.get(ticker, ""),
            "entity": entity,
            "share": _share(weight),
            "weight": round(100 * weight, 4),
            "reached": reached,
            "level": "watch"
            if watched
            else reached
            if reached != "read"
            else "minor"
            if any(map(_bad, found))
            else "calm",
            "heavy": self.heavy.get(ticker, int(reached == "read" and any(map(_bad, found)))),
            "large": ticker in self.large,
            "topic": self._topic(ticker, found),
            "findings": len(found),
            "found": [
                {
                    "topic": f.get("topic"),
                    "eases": f.get("direction") == "MITIGATING",
                    "words": f.get("summary", ""),
                    "passages": list(f["supporting_span_handles"]),
                }
                for f in found
            ],
            "unread": unread,
            "missing": missing,
            "uncounted": 0 if issuer is None else issuer.get("filings_uncounted", 0),
            "partly": reached == "read" and bool(unread or missing),
            "state": None if issuer is None else issuer.get("review_state"),
        }

    def _watch(self, one: Watched) -> dict[str, Any]:
        """A company to watch: its holdings at issue, their share together, and the first line said
        of why; where no one wrote one, the question a member objects `on`."""
        said = (r["title"] for r in self.risks if r["serious"] and one.ticker in r["tickers"])
        against = (v for t in one.tickers for v in self.reading.stances.get(t, ()) if _against([v]))
        return {
            "ticker": one.ticker,
            "tickers": list(one.tickers),
            "name": self.reading.companies.get(one.ticker, ""),
            "share": _share(self._share_of(one)),
            "line": next(filter(None, said), ""),
            "on": next((v.on for v in against if v.on), ""),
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
        passages = list(dict.fromkeys(cited))
        marks = {one: shared_words(f"{line} {why}", self.texts.get(one, "")) for one in passages}
        return rank, {
            **self._subject(issue["issue_handle"], tickers),
            "entities": list(issue["affected_entities"]),
            "title": by_name(_without_ticker(line, tickers) or first_sentence(why)),
            "why": by_name(why),
            "next": by_name(issue.get("recommendation", "")),
            "serious": is_serious(issue),
            "basis": evaluated.get("effective_interpretation", issue["evidence_interpretation"]),
            "structure": evaluated.get("structure"),
            "cited": list(issue["cited_finding_handles"]),
            "passages": passages,
            "marks": {one: places for one, places in marks.items() if places},
        }

    def _objected(self, one: Watched) -> dict[str, Any]:
        """A company a member objects to that has no serious risk: its line is that member's own,
        else the first sentence the member wrote of it."""
        held, turns = self.reading.stances, self.reading.turns
        said = [v for t in one.tickers for v in held.get(t, ()) if _against([v])]
        members = {v.member for v in said}
        wrote = (v.words for t in one.tickers for v in turns.get(t, ()) if v.member in members)
        lines = [v.line for v in said if v.line] or [first_sentence(w) for w in wrote if w]
        return {
            **self._subject(f"COMMITTEE-{one.ticker}", one.tickers),
            "entities": [],
            "title": next(iter(lines), ""),
            "why": "",
            "next": "",
            "serious": True,
            "basis": None,
            "structure": None,
            "cited": [],
            "passages": [],
            "marks": {},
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
        "passages": [{"id": one, "text": _own_words(text)} for one, text in filing.passages],
        "unread": filing.unread,
        "missing": filing.missing,
    }
