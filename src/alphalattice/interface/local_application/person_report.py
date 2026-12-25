"""A dated delivery's page as a person reads it: the answer on its first screen, in few words.

What the first screen says is one plain value (`first_screen`), which the Workbench's Today
draws too. The page is composed from the delivery's structured sections and holds no id, hash,
enum or alias; the full record, closed, keeps every one of them at its end. It is one file that
needs no script and no network, and it prints.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from alphalattice.capabilities.domain_contracts.page_frame import (
    TITLE_SLOT,
    document_open_slot,
    page_content,
)
from alphalattice.interface.local_application.cli_contract import ANSWER_LANGUAGE, worded
from alphalattice.interface.local_application.message_catalog import catalog_words, language_of

Language = Literal["en", "zh"]

LARGEST: Final = 10
"""How many of the largest holdings, and of the largest changes, the first screen lists."""
SHOWN: Final = {"watch": 8, "disputes": 6}
"""The companies to watch, and those disputed, a window shows; the rest is one press away."""
FIRST: Final = 3
"""The disputes a narrow window shows whole before its count."""

CHANGED: Final = 10.0
"""A change under this many basis points of the book is no change a person reads."""

MARKET: Final = ZoneInfo("America/New_York")
"""The clock a holding day and its open are told by."""

NO_SHARE: Final = "0.00%"
"""A share as it prints when nothing readable is held."""


@dataclass(frozen=True)
class Question:
    """What a committee question asks about: its kind, and the holdings it names by ticker."""

    kind: str
    holdings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Reading:
    """What the page needs beside the delivery's own sections.

    Attributes:
        language: The labels' language; an author's words stay as written.
        companies: Each ticker's recorded company name.
        before: Each ticker's share before the date, as it prints; empty when none compares.
        carried: Each ticker the book held before the date, by the book's own rule: a share too
            small to print is still held. The Workbench's counts read it; the page prints none.
        questions: Each committee question, by the alias its members call it.
        scores: Each of the strategy's scores, by the alias a committee calls it, as the pages
            name it (`trend`); empty for the only score of a strategy that names none.
        rulings: The ruling that answers each message: ADOPT, REJECT, FOR_THE_PERSON, or ANSWERED
            once the person did; a message no ruling answers is not named.
        objections: The objections the commentary suggests nothing for: a challenge not adopted,
            and a stance whose point another member's challenge settled (`point_ruling`).
        filings: Each cited filing's official address, by its accession.
        passage_share: Verified share of each issuer's filing text delivered by the review.
        findings_left_out: The analyst receipt's count of findings past the limit by issuer.
        carried_findings: Earlier findings by their qualified handle, with their child unit.
        expired_children: Earlier units whose evidence window ended before the page was made.
        expired: Whether the review's evidence had expired when the page was made.
        open_passed: Whether the date's entry open had passed when the page was made.
    """

    language: Language = "en"
    companies: Mapping[str, str] = field(default_factory=dict)
    before: Mapping[str, str] = field(default_factory=dict)
    carried: Collection[str] = ()
    questions: Mapping[str, Question] = field(default_factory=dict)
    scores: Mapping[str, str] = field(default_factory=dict)
    rulings: Mapping[str, str] = field(default_factory=dict)
    objections: Sequence[Mapping[str, Any]] = ()
    filings: Mapping[str, str] = field(default_factory=dict)
    expired: bool = False
    open_passed: bool = False
    passage_share: Mapping[str, float] = field(default_factory=dict)
    findings_left_out: Mapping[str, int] = field(default_factory=dict)
    expired_children: frozenset[str] = frozenset()
    carried_findings: Mapping[str, str] = field(default_factory=dict)


Move = Literal["opened", "increased", "reduced", "exited", "kept"]


def moved(*, held: bool, carried: bool | None, change: float) -> Move:
    """What a date did to a holding: a change under `CHANGED` moved nothing a person reads.

    Args:
        held: Whether the book holds it on the date.
        carried: Whether the book held it before; None when the date compares with no day.
        change: Its change, in basis points of the book.
    """
    if not held:
        return "exited"
    if carried is None:
        return "kept"
    if not carried:
        return "opened"
    if abs(change) < CHANGED:
        return "kept"
    return "increased" if change > 0 else "reduced"


def day_counts(moves: Iterable[Move], *, compared: bool) -> dict[str, int]:
    """How many a date holds and, where it compares with a day before, held then and what it did
    to them."""
    said = Counter(moves)
    held = said.total() - said["exited"]
    counts = {"held": held}
    if compared:
        before = held - said["opened"] + said["exited"]
        counts |= {"before": before, "net": held - before}
        counts |= {move: said[move] for move in ("opened", "increased", "reduced", "exited")}
    return counts


@dataclass(frozen=True)
class Holding:
    """One holding or exit: its shares before and now, as they print, and its change in basis
    points; no share before when the date compares with none. `carried`: the book held it before,
    however small its share prints. One with no price on the date names the session of the close it
    is held at (`since`), and one that left the book for want of a price that of the close it left
    at (`left`)."""

    ticker: str
    before: str | None
    now: str
    change: float
    exit: bool = False
    carried: bool = False
    since: str | None = None
    left: str | None = None

    @property
    def same(self) -> bool:
        """Whether both shares print the same."""
        return self.before == self.now

    @property
    def held(self) -> float:
        """The share now, in percent."""
        return float(self.now.rstrip("%"))

    @property
    def was(self) -> float:
        """The share before, in percent; zero when none compares."""
        return float((self.before or NO_SHARE).rstrip("%"))

    @property
    def move(self) -> Move:
        """What the date did to it (`moved`)."""
        carried = None if self.before is None else self.carried
        return moved(held=not self.exit, carried=carried, change=self.change)


@dataclass(frozen=True)
class Watched:
    """A company to watch: its holdings at issue, one for each share class, the largest first; and
    the serious risks its filings gave it, the most severe first, as the review recorded them, none
    where only a reviewer objects to it."""

    tickers: tuple[str, ...]
    risks: tuple[Mapping[str, Any], ...] = ()

    @property
    def ticker(self) -> str:
        """The holding its row opens and is named by."""
        return self.tickers[0]


def is_serious(risk: Mapping[str, Any]) -> bool:
    """Whether a risk makes its company one to watch: the review's own rule passes a low one
    without a limit, and no other."""
    return bool(risk["severity_if_true"] != "LOW")


def _below_high(risk: Mapping[str, Any]) -> int:
    return int(risk["severity_if_true"] != "HIGH")


def risk_tickers(review: Mapping[str, Any], risk: Mapping[str, Any]) -> list[str]:
    """The holdings a risk is on: a company's every share class, by the review's own list."""
    listed = {i["entity_id"]: i.get("tickers") for i in review["dossier"].get("issuers", ())}
    named = risk["affected_entities"]
    return list(dict.fromkeys(t for one in named for t in listed.get(one) or (one,)))


def companies_to_watch(
    review: Mapping[str, Any] | None, disputed: Iterable[str], shares: Mapping[str, str]
) -> tuple[Watched, ...]:
    """The companies to watch, each once whatever share classes of it are held. Today, the review's
    page and the report read this one set, so what one counts can be checked on another.

    Args:
        review: The sealed review; None when none is published.
        disputed: The holdings, one just sold among them, a reviewer objects to.
        shares: Each share now held, as it prints: a filing's risk is on what is held.

    Returns:
        Those with a high risk, with another serious one, then those only a reviewer objects to,
        each the largest first.
    """
    issuers = () if review is None else review["dossier"].get("issuers", ())
    company = {ticker: i["entity_id"] for i in issuers for ticker in i.get("tickers") or ()}
    at_issue: dict[str, set[str]] = {}
    for ticker in disputed:
        at_issue.setdefault(company.get(ticker, ticker), set()).add(ticker)
    risks: dict[str, list[Mapping[str, Any]]] = {}
    if review is not None:
        issues = filter(is_serious, review["receipt"]["submission"]["material_issues"])
        for risk in sorted(issues, key=_below_high):
            on: dict[str, set[str]] = {}
            for ticker in shares.keys() & set(risk_tickers(review, risk)):
                on.setdefault(company.get(ticker, ticker), set()).add(ticker)
            for one, held in on.items():
                at_issue.setdefault(one, set()).update(held)
                risks.setdefault(one, []).append(risk)

    def weight(ticker: str) -> float:
        return float(shares.get(ticker, NO_SHARE).rstrip("%"))

    def place(one: Watched) -> tuple[int, float, str]:
        part = _below_high(one.risks[0]) if one.risks else 2
        return part, -sum(map(weight, one.tickers)), one.ticker

    found = (
        Watched(
            tuple(sorted(tickers, key=lambda t: (-weight(t), t))),
            tuple(risks.get(one, ())),
        )
        for one, tickers in at_issue.items()
    )
    return tuple(sorted(found, key=place))


@dataclass(frozen=True)
class FirstScreen:
    """What a dated delivery says first, in plain words and figures, with no markup.

    Attributes:
        date: The holding day.
        verdict: The answer's words: what the committee decided, else the review.
        tone: Its tone: good, warn or bad.
        late: Each thing that has passed and its words: its entry open, its review's evidence.
        notices: What the reader is told of the review, a sentence each.
        compared: The day the shares before are of, and that in words; None when none compares.
        held: Every holding, the largest first.
        exits: Every holding sold, the largest before first.
        moved: Those whose share changed, the largest change first.
        top: The `LARGEST` holdings' share together, now and before, as each prints.
        watch: Each company with a serious risk, by its holdings at issue, and why, in the set's
            order.
        disputes: Each other company a reviewer objects to, the same way, the largest first.
        whys: Why each marked holding is: the risk its company has, else the first reason a
            reviewer gave against that holding itself.
        lines: The same in the page's language: its author's own words where they are written in
            it, else the filing they rest on, or nothing.
        names: Each holding's name, by its ticker.
        unpriced: What one with no price on the date is held at, or left the book at.
        covered: The book's weight by what the review could do with it, in percent.
    """

    date: str
    verdict: str
    tone: str
    late: tuple[tuple[str, str], ...]
    notices: tuple[str, ...]
    compared: tuple[str, str] | None
    held: tuple[Holding, ...]
    exits: tuple[Holding, ...]
    moved: tuple[Holding, ...]
    top: tuple[str, str]
    watch: tuple[tuple[tuple[str, ...], str], ...]
    disputes: tuple[tuple[tuple[str, ...], str], ...]
    whys: Mapping[str, str]
    lines: Mapping[str, str]
    names: Mapping[str, str]
    unpriced: Mapping[str, str]
    covered: tuple[tuple[str, float], ...]

    @property
    def marked(self) -> Set[str]:
        """The holdings to watch or disputed."""
        return {ticker for tickers, _ in (*self.watch, *self.disputes) for ticker in tickers}

    def answer(self) -> dict[str, Any]:
        """The value as the Workbench reads it: every figure it shows, computed here. A risk or an
        objection on a company the date neither holds nor sold names no holding to open."""
        moves = (row.move for row in (*self.held, *self.exits))
        disputed = {ticker for tickers, _ in self.disputes for ticker in tickers}
        top = {row.ticker for row in self.held[:LARGEST]}
        marked, known = self.marked, {row.ticker for row in (*self.held, *self.exits)}
        return {
            "date": self.date,
            "verdict": {"words": self.verdict, "tone": self.tone},
            "late": [{"what": key, "words": words} for key, words in self.late],
            "notices": list(self.notices),
            "compared": {"session": self.compared[0], "words": self.compared[1]}
            if self.compared
            else None,
            "counts": day_counts(moves, compared=self.compared is not None),
            "top": {"count": LARGEST, "now": self.top[0], "before": self.top[1]},
            "holdings": [
                {
                    "ticker": row.ticker,
                    "name": self.names.get(row.ticker, ""),
                    "before": row.before,
                    "now": row.now,
                    "was": row.was,
                    "held": row.held,
                    "points": round(row.change / 100, 4),
                    "move": row.move,
                    "top": row.ticker in top,
                    "marked": row.ticker in marked,
                    "disputed": row.ticker in disputed,
                    "why": self.whys.get(row.ticker, ""),
                    "line": self.lines.get(row.ticker, ""),
                    "unpriced": self.unpriced.get(row.ticker, ""),
                }
                for row in (*self.held, *self.exits)
            ],
            "changes": [row.ticker for row in self.moved if self.compared],
            "watch": [tickers[0] for tickers, _ in self.watch if tickers[0] in known],
            "disputes": [tickers[0] for tickers, _ in self.disputes if tickers[0] in known],
            "covered": [{"part": key, "share": share} for key, share in self.covered],
        }


_LEAD_IN: Final = re.compile(
    r"^(?:(?:I|SUPPORT|OBJECT|RESERVE|on|to|and|[HT]\d+(?: \((?:[^()]|\([^()]*\))*\))?)[ ,]*)+:\s*"
)
"""A sentence's opening that only names the position and what it is on, as its row does."""

_OUTCOMES: Final = {"DECLINE": "declined", "FOR_THE_PERSON": "yours"}
"""The committee's outcomes that do not pass the date, by their headline."""

_ROUTES: Final = {
    "REQUEST_EVIDENCE_REFRESH": ("review_stale", "warn"),
    "HUMAN_REVIEW_REQUIRED": ("yours", "warn"),
    "MATERIAL_OBJECTION": ("review_failed", "bad"),
}
"""The review's routes that do not pass, by their headline and its tone."""

_ROUTE_NOTICES: Final = {
    "REQUEST_EVIDENCE_REFRESH": "review_asked_refresh",
    "HUMAN_REVIEW_REQUIRED": "review_asked_person",
    "MATERIAL_OBJECTION": "review_objected",
}

_UNREAD_FILING: Final = re.compile(r"\bRejected DOC-")
"""The gap a review records for a filing it fetched and could not read."""

_EDGE: Final = r"(?a:\b)"
"""Where an alias, a code or a position word ends: Chinese beside it is no part of it."""

_STANCE_ONLY: Final = re.compile(
    rf"{_EDGE}[HTM]\d+{_EDGE}"
    r"(?: \((?:[^()]|\([^()]*\))*\))?|\b(?:ALPHA|RISK|CRO|PM)\b|(?i:\b(?:(?:support|"
    r"object|reserv|challeng|suggest|consider|recommend|avoid|reduc|trim|stance|position|view|final"
    r"|blind|holding|point|question|name|record)\w*|stands?|still|here|see|per|from|both|all|i|we|my|"
    r"our|its?|on|to|and|or|for|of|the|an?|this|that|these|those|at|in|is|are|as|with)\b)|反对|支持|"
    r"保留|异议|意见|立场|观点|建议|考虑|减持|减仓|降低|仓位|回避|避开|持仓|持有|问题|[对于和与及或我们的该此这在上"
    r"是为持点个只均都也]|[\d_]|[^\w]"
)
"""What a sentence says when it only takes a stance on a holding: nothing is left without it."""

_DIRECTIONS: Final = {"ADVERSE": "hurts", "MITIGATING": "helps", "MIXED": "mixed"}
_HOLDING: Final = re.compile(rf"{_EDGE}(H\d+) \(([A-Z][A-Z0-9.\-]*), [\d.]+%\)")
_ASKED: Final = (
    rf"{_EDGE}T\d+{_EDGE}"
    rf"(?:\s*(?:(?:,|、|和|与|及|至|到|and|to|through)\s*)+{_EDGE}T\d+{_EDGE})*"
)
"""One of the committee's questions by its alias, or several in a row."""

_POINTERS: Final = tuple(
    re.compile(pointer, re.IGNORECASE)
    for pointer in (
        rf"\s*[(\uff08]{_ASKED}[)\uff09]",
        rf"^(?:for|on|under|关于|对于|对|就)\s*{_ASKED}\s*[,:\uff0c\uff1a]\s*(?!T\d)",
        rf"^{_ASKED}\s*[:\uff1a]\s*",
        rf"\bon {_ASKED} (?=for\b)",
        rf"\s+(?:on|under|about) {_ASKED}(?=[.;:]|$)",
        r"(?<=[;,:] )OBJECT,\s*",
    )
)
"""Where a sentence only points at a question, or repeats its stance: it is whole without."""

_HOUSE: Final = re.compile(
    rf"(?:\b[Tt]he )?{_EDGE}(?:RESERVE|ALPHA|RISK|CRO|PM){_EDGE}"
    rf"|(?<!\bI )(?<!我){_EDGE}OBJECT{_EDGE}"
    r"|\b(?:bundle|the floor|data platform)\b"
)
"""The committee's own terms: a sentence that needs one is about its procedure or its papers."""

_LEANS: Final = re.compile(
    rf"(?:That|This|Likewise|Similarly|Its (?:SUPPORT|OBJECT|RESERVE)){_EDGE}"
    r"|.*\bat the same (?!time\b)|上述|同样|同理|[这该此](?!只|家|股|公司|持仓|标的)"
)
"""A sentence that points back at the one before it."""

_SCORE: Final = re.compile(
    rf"(\b[Tt]he )?{_EDGE}(C\d+){_EDGE}"
    r"(\s*(?:(?:scores?|rank(?:s|ing)?|moves?|signals?|carry)\b|得分|分数|打分|评分|排名))?"
)
"""One of the strategy's scores by its alias, and what of it is said."""

_CODES: Final = re.compile(rf"{_EDGE}(?:ISSUE|FIND|SPAN|DOC)-[A-Z0-9][A-Za-z0-9_\-]*:?\s?")
_STANCES: Final = re.compile(
    rf"{_EDGE}(?:SUPPORT|OBJECT|RESERVE|ADOPT|REJECT|HIGH|MEDIUM|MODERATE|LOW|[A-Z]+(?:_[A-Z]+)+)"
    + _EDGE
)


@dataclass(frozen=True)
class _Objection:
    """Who objects to a holding and what they ask (`reduce`, or `objects` for a challenge alone),
    why in their own short line or their first sentence that gives a reason, else the point they
    object on, else nothing; their sentences on it that stand without the committee's own terms;
    the question they object on in the page's words, and the ruling that answers it, or what
    became of its point."""

    member: str
    asks: str
    why: str
    about: list[str]
    on: str
    ruling: str


def has_limits(review: Mapping[str, Any]) -> bool:
    """Whether a review passes only with limits: its route says so, or a filing that exists went
    unread. A company that filed nothing in the window is no limit."""
    coverage = review["dossier"]["coverage"]
    unread = coverage.get("unreached_ending_weight_coverage")
    if unread is None:  # an older review did not part what it left unread from what filed nothing
        unread = 1.0 - coverage["reviewed_ending_weight_coverage"]
    return (
        review["recommendation"]["route"] in {"ACCEPT_WITH_LIMITS", *_ROUTE_NOTICES}
        or unread > 0
        or any(_UNREAD_FILING.search(gap) for gap in coverage.get("missing_evidence", ()))
    )


def headline(
    outcome: str | None, disputed: int, review: Mapping[str, Any] | None
) -> tuple[str, dict[str, object], str]:
    """A date's one word, the same in its report, on Today and on its review's page.

    Args:
        outcome: What its committee decided; None when none decided.
        disputed: How many holdings a member objects to.
        review: Its published review's recommendation and dossier; None when none is published.

    Returns:
        The message that says it, that message's slots, and its tone.
    """
    route = "" if review is None else str(review["recommendation"]["route"])
    if outcome:
        key = _OUTCOMES.get(outcome, "passed")
        tone = {"declined": "bad", "yours": "warn"}.get(key, "good")
        if tone == "good" and route in _ROUTE_NOTICES:
            tone = "warn"
        if disputed:
            return f"{key}_disputed", {"count": disputed}, tone
    elif review is None:
        return "review_absent", {}, "warn"
    else:
        key, tone = _ROUTES.get(route, ("review_passed", "good"))
    if key in {"passed", "review_passed"} and review is not None and has_limits(review):
        key = "passed_limited"
    return key, {}, tone


def first_screen(snapshot: Mapping[str, Any], reading: Reading) -> FirstScreen:
    """Compose what a dated delivery says first, once for its page and the Workbench's Today.

    Args:
        snapshot: The delivery, whole or its positions alone while its review is unfinished.
        reading: The language, company names and committee's rulings it is read with.
    """
    return _Page(snapshot, reading).shown


def person_page(snapshot: Mapping[str, Any], record: str, reading: Reading) -> str:
    """Compose a dated delivery's page.

    Args:
        snapshot: The delivery, whole, before its page.
        record: The full record, itself a whole HTML document, shown closed at the end.
        reading: The language, company names and filings the page is read with.

    Returns:
        One self-contained HTML document, its opening and title left to `page_frame`.
    """
    return _Page(snapshot, reading).document(record)


def page_language(
    snapshot: Mapping[str, Any], objections: Sequence[Mapping[str, Any]], otherwise: Language
) -> Language:
    """The language most of a delivery's short lines are written in, so its labels match them.

    Args:
        snapshot: The delivery, with its review's lines and its commentary's.
        objections: The objections the commentary suggests nothing for, whose lines are shown too.
        otherwise: The language with no line, or as many lines in each.
    """
    review = (snapshot["sections"]["evidence_cro"].get("value") or {}).get("review") or {}
    said = (review, *(snapshot.get("commentary") or ()), *objections)
    written = [language_of(line) for one in said for line in (one.get("lines") or {}).values()]
    chinese = written.count("zh")
    if 2 * chinese == len(written):
        return otherwise
    return "zh" if 2 * chinese > len(written) else "en"


class _Page:
    def __init__(self, snapshot: Mapping[str, Any], reading: Reading) -> None:
        self.reading, self.snapshot = reading, snapshot
        self.chinese = reading.language == "zh"
        sections = snapshot["sections"]
        self.positions: Mapping[str, Any] = sections["positions"]["value"]
        self.review: Mapping[str, Any] | None = (sections["evidence_cro"].get("value") or {}).get(
            "review"
        )
        self.spans: dict[str, Mapping[str, Any]] = {
            span["span_handle"]: span
            for span in (sections["evidence_cro"].get("value") or {})
            .get("evidence", {})
            .get("verified_spans", ())
        }
        self.carried_children = {
            child["unit_id"]: child
            for child in (
                () if self.review is None else self.review["dossier"].get("evidence_children", ())
            )
            if child.get("read_as_of")
        }
        self.commentary: Sequence[Mapping[str, Any]] = snapshot.get("commentary") or ()
        self.held = sorted(self._rows("position_rows"), key=lambda row: (-row.held, row.ticker))
        self.exits = sorted(self._rows("exit_rows"), key=lambda row: (-row.was, row.ticker))
        self.by_ticker = {row.ticker: row for row in (*self.held, *self.exits)}
        self.aliases = {
            alias: ticker
            for item in self.commentary
            for alias, ticker in _HOLDING.findall(
                f"{item.get('attribution', '')} {item.get('text', '')}"
            )
        }
        self.members = {
            words["message"]: f"member.{words['member'].lower()}"
            for item in self.commentary
            if {"message", "member"} <= set(words := item.get("attribution_words") or {})
        }
        committee = snapshot.get("committee_context") or {}
        self.outcome: str | None = (committee.get("verdict") or {}).get("outcome")
        self.available = {
            one["span_handle"]: at
            for one in (
                *(() if self.review is None else self.review["dossier"].get("citations", ())),
                *self.spans.values(),
            )
            if (at := _market_time(one.get("available_at"))) is not None
        }
        self.hindsight = self._hindsight()
        self.disputes = self._disputes()
        shares = {row.ticker: row.now for row in self.held}
        self.watched = companies_to_watch(self.review, dict(self.disputes), shares)
        self.shown = self._first_screen()

    # Words.

    def word(self, key: str, **slots: object) -> str:
        return html.escape(self.said(key, **slots))

    def said(self, key: str, **slots: object) -> str:
        """The page's own words, before they are markup."""
        return self._words(key, self.chinese, **slots)

    @staticmethod
    def _words(key: str, chinese: bool, **slots: object) -> str:
        words = catalog_words()[f"report.{key}"]["zh-CN" if chinese else "en"]
        return str(words.format(**slots))

    def name(self, ticker: str) -> str:
        known, code = self.reading.companies.get(ticker), html.escape(ticker)
        if not known:
            return f'<b class="co">{code}</b>'
        return f'<b class="co">{html.escape(known)}</b> <small>{code}</small>'

    def plain(self, text: str) -> str:
        """An author's words with every alias as what it names, and no code."""
        return html.escape(self._plain(text))

    def _plain(self, text: str) -> str:
        chinese = language_of(text) == "zh"
        text = _HOLDING.sub(lambda m: self._called(m[2]), _CODES.sub("", _without_facts(text)))
        text = self._named("H", text, lambda m: self._called(self.aliases.get(m[0], m[0])))
        text = self._named("T", text, lambda m: self._question(m[0], chinese))
        text = _SCORE.sub(lambda m: self._score(m, chinese), text)
        if self.reading.scores:
            text = re.sub(r"\bcomponent (?=scores?\b)", "", text)
            text = re.sub(r"\bcomponents\b", "scores", text)
        text = re.sub(rf"\s*[(\uff08]{_EDGE}M\d+{_EDGE}[)\uff09]", "", text)
        text = re.sub(
            rf"(?:\b[Tt]he )?{_EDGE}(M\d+){_EDGE}", lambda m: self._member(m[1], chinese), text
        )
        text = _STANCES.sub(lambda m: m[0].replace("_", " ").lower(), text)
        text = re.sub(r"(\b[^().;:]{2,60}?) \(\1\)", r"\1", " ".join(text.split()))
        text = re.sub(r"\s+([,.;:)])", r"\1", text)
        return text[:1].upper() + text[1:]

    @staticmethod
    def _named(kind: str, text: str, word: Callable[[re.Match[str]], str]) -> str:
        """The text with each alias of one kind as what it names."""
        return re.sub(rf"{_EDGE}{kind}\d+{_EDGE}", word, text)

    def _question(self, alias: str, chinese: bool) -> str:
        """A question as what it asks about: the holding under evidence, else its subject."""
        asked = self.reading.questions.get(alias)
        if asked is None:
            return self._words("earlier", chinese)
        if asked.kind == "HELD_WITH_ADVERSE_EVIDENCE":
            return ("、" if chinese else ", ").join(self._called(t) for t in asked.holdings)
        return self._words(f"question.{asked.kind.lower()}", chinese)

    def _member(self, message: str, chinese: bool) -> str:
        """Who wrote a message, inside a sentence."""
        member = self.members.get(message)
        word = self._words(member or "earlier", chinese)
        return word if chinese or member is None else f"the {word}"

    def _score(self, found: re.Match[str], chinese: bool) -> str:
        """One of the strategy's scores as the pages name it, with what is said of it."""
        article, alias, noun = found[1] or "", found[2], found[3] or ""
        known = self.reading.scores.get(alias)
        if known is None:
            return found[0]
        name = self._words(f"score.{known}", chinese) if known else ""
        if noun:
            return f"{article}{name}{noun}" if name else f"{article}{noun.lstrip()}"
        score = self._words("score.own", chinese)
        return f"{name}{score}" if chinese else " ".join(filter(None, ("the", name, score)))

    def _called(self, ticker: str) -> str:
        return self.reading.companies.get(ticker) or ticker

    def _names(self, tickers: Iterable[str]) -> str:
        return ("、" if self.chinese else ", ").join(self._called(t) for t in tickers)

    # Facts.

    def _rows(self, table: str) -> Iterator[Holding]:
        for row in self.positions.get(table) or ():
            ticker, change = str(row["name"]), str(row["change"])
            moved = float(change) if re.fullmatch(r"[+-]?[\d.]+", change) else 0.0
            yield Holding(
                ticker,
                self.reading.before.get(ticker),
                str(row["weight"]),
                moved,
                table == "exit_rows",
                ticker in self.reading.carried,
                row.get("no_price_since"),
                row.get("left_at_close_of"),
            )

    def _disputes(self) -> list[tuple[str, list[_Objection]]]:
        """Each holding a member objects to, the largest first, with each objection once."""
        found: dict[str, list[_Objection]] = {}
        for item in (*self.commentary, *self.reading.objections):
            if item.get("position") not in {"OBJECT", "CHALLENGE"}:
                continue
            asks = "reduce" if item["position"] == "OBJECT" else "objects"
            words, lines = item["attribution_words"], item.get("lines") or {}
            ruling = self.reading.rulings.get(words["message"], "none")
            if "point_ruling" in item:
                ruling = f"point_{item['point_ruling']}"
            for alias, ticker in _HOLDING.findall(words["holdings"]):
                why, about, on = self._reason(alias, ticker, str(item["text"]))
                why = self._alone(str(lines.get(alias) or "")) or why
                member, others = words["member"].lower(), found.setdefault(ticker, [])
                if (member, ruling) not in {(one.member, one.ruling) for one in others}:
                    others.append(_Objection(member, asks, why, about, on, ruling))
        return sorted(found.items(), key=lambda one: (-self._now(one[0]), one[0]))

    def _objected(self, one: Watched) -> list[tuple[_Objection, list[str]]]:
        """Who objects to a company, each with the holdings it is on: one line says what is on
        several of them only where the member, the ruling and every word are the same."""
        objected, found = dict(self.disputes), list[tuple[_Objection, list[str]]]()
        for ticker in one.tickers:
            for said in objected.get(ticker, ()):
                same = next((on for known, on in found if known == said), None)
                if same is None:
                    found.append((said, [ticker]))
                else:
                    same.append(ticker)
        return found

    def _now(self, ticker: str) -> float:
        row = self.by_ticker.get(ticker)
        return 0.0 if row is None else row.held

    def _cited(self, handles: Sequence[str]) -> list[Mapping[str, Any]]:
        """The passages the named findings rest on."""
        assert self.review is not None
        findings = {f["finding_handle"]: f for f in self.review["dossier"]["findings"]}
        spans = [
            self.spans[span]
            for handle in handles
            if handle in findings
            for span in findings[handle]["supporting_span_handles"]
            if span in self.spans
        ]
        return list({span["span_handle"]: span for span in spans}.values())

    def _short(self, issue: Mapping[str, Any]) -> str:
        """Why a risk is watched, in a line: the reviewer's own, else their first sentence."""
        lines = (self.review or {}).get("lines") or {}  # as the reviewer wrote each issue's
        short = lines.get(issue["issue_handle"]) or first_sentence(str(issue["causal_channel"]))
        return self._plain(str(short))

    def _in_this_language(self, words: str, handles: Sequence[str] = ()) -> str:
        """An author's line where it is in the page's language, else the filing it rests on: a line
        in another language is read whole, as written, where the holding is opened."""
        if (language_of(words) == "zh") == self.chinese:
            return words
        spans = self._cited(handles) if handles else ()
        named = [(s["document_type"], str(s["published_at"] or "")[:10]) for s in spans]
        return self.said("rests_on", form=named[0][0], date=named[0][1]) if named else ""

    def _first_screen(self) -> FirstScreen:
        """What the first screen says, from the sections and the reading alone."""
        verdict, tone = self._verdict()
        objected = dict(self.disputes)
        whys = {
            ticker: self._short(one.risks[0])
            if one.risks
            else next((self._plain(o.why) for o in objected.get(ticker, ()) if o.why), "")
            for one in self.watched
            for ticker in one.tickers
        }
        lines = {
            ticker: self._in_this_language(
                whys[ticker], one.risks[0]["cited_finding_handles"] if one.risks else ()
            )
            for one in self.watched
            for ticker in one.tickers
        }
        late = [("open_passed", self.reading.open_passed), ("expired", self.reading.expired)]
        rows = (*self.held, *self.exits)
        return FirstScreen(
            date=self._date(),
            verdict=verdict,
            tone=tone,
            late=tuple((key, self.said(key)) for key, passed in late if passed),
            notices=tuple(self._notices()),
            compared=self._compared(),
            held=tuple(self.held),
            exits=tuple(self.exits),
            moved=tuple(self._moved()),
            top=(self._top([row.held for row in self.held]), self._top([row.was for row in rows])),
            watch=tuple((one.tickers, whys[one.ticker]) for one in self.watched if one.risks),
            disputes=tuple(
                (one.tickers, whys[one.ticker]) for one in self.watched if not one.risks
            ),
            whys=whys,
            lines=lines,
            names={ticker: self._called(ticker) for ticker in self.by_ticker},
            unpriced={row.ticker: said for row in rows if (said := self._unpriced(row))},
            covered=tuple(self._covered()),
        )

    @staticmethod
    def _top(shares: list[float]) -> str:
        return f"{sum(sorted(shares, reverse=True)[:LARGEST]):.1f}%"

    # Parts.

    def _verdict(self) -> tuple[str, str]:
        """The answer's words and its tone: what the committee decided, else the review."""
        key, slots, tone = headline(self.outcome, len(self.disputes), self.review)
        return self.said(key, **slots), tone

    def _route(self) -> str:
        """What the review asks for; nothing where none stands."""
        return "" if self.review is None else str(self.review["recommendation"]["route"])

    def _notices(self) -> list[str]:
        """What the reader is told under the answer: what the review asked where the committee
        passed the date, that it was made after the day opened, and that a volume may change."""
        asked = _ROUTE_NOTICES.get(self._route()) if self.outcome else None
        told = [self.said(asked)] if asked else []
        return [*told, *self._made_later(), *self._provisional()]

    def _head(self) -> str:
        shown = self.shown
        kept = [self.word("unchanged")] if self.disputes else []
        notices = (f'<p class="review-notice">{html.escape(n)}</p>' for n in shown.notices)
        return (
            f'<header><h1><i class="mark {shown.tone}" aria-hidden="true"></i>'
            f"{html.escape(shown.verdict)}</h1>"
            + "".join(f'<span class="tag">{t}</span>' for t in kept)
            + "".join(f'<span class="tag late">{html.escape(t)}</span>' for _, t in shown.late)
            + f"<time>{self.word('day', date=shown.date)}</time>{''.join(notices)}</header>"
        )

    def _provisional(self) -> list[str]:
        """That the source had not settled the last session's volume when the book was formed."""
        data = self.positions.get("provisional_data")
        return [] if data is None else [self.said("provisional", date=data["session"])]

    def _hindsight(self) -> tuple[datetime, datetime] | None:
        """The day's open and the review's cutoff, when the cutoff came after it; None where a
        time the page would tell by is not held."""
        if self.review is None:
            return None
        dossier = self.review["dossier"]
        opened = _market_time((self.positions.get("schedule") or {}).get("entry_open_at"))
        cutoff = _market_time(dossier.get("evidence_as_of"))
        cited = {handle for finding in dossier["findings"] for handle in _citations(finding)}
        if opened is None or cutoff is None or cutoff <= opened or cited - self.available.keys():
            return None
        return opened, cutoff

    def _came_later(self, handle: str) -> bool:
        """Whether a passage's filing could not be known when its day opened."""
        return self.hindsight is not None and self.available[handle] > self.hindsight[0]

    def _made_later(self) -> list[str]:
        """That the review was made after its day opened, and how many findings rest on filings
        that came after it: nothing here was known to who held the positions from the open."""
        if self.hindsight is None or self.review is None:
            return []
        opened, cutoff = self.hindsight
        shown = [f for f in self.review["dossier"]["findings"] if f["affected_entities"]]
        later = sum(any(map(self._came_later, _citations(f))) for f in shown)
        key = {0: "later_none", 1: "later_one"}.get(later, "later_some")
        counted = self._words(key, self.chinese, count=later, total=len(shown))
        if cutoff.date() == opened.date():
            return [self.said("reviewed_after_open", counted=counted)]
        return [self.said("reviewed_after_day", date=cutoff.date(), counted=counted)]

    def _date(self) -> str:
        return str((self.positions.get("schedule") or {}).get("entry_session", ""))

    def _book(self) -> str:
        """How many it holds, what its largest weigh together, and what the amber mark means."""
        shown = self.shown
        key = f'<span><i class="key pin"></i>{self.word("marked")}</span>' if shown.marked else ""
        return (
            f'<section class="book"><p><b>{self.word("count", count=len(shown.held))}</b>'
            f"<span>{self.word('top')} <b>{shown.top[0]}</b></span>{key}</p></section>"
        )

    def _share(self, ticker: str) -> str:
        row = self.by_ticker.get(ticker)
        if row is None:
            return ""
        before, now = self._shares(row)
        if row.same or not before:
            return f'<span class="share"><b>{now}</b> {before}</span>'
        return f'<span class="share">{before} → <b>{now}</b></span>'

    def _company(self, tickers: Sequence[str]) -> str:
        """A company by its largest holding's name, with the code of each at issue."""
        known, codes = self.reading.companies.get(tickers[0]), html.escape(", ".join(tickers))
        if not known:
            return f'<b class="co">{codes}</b>'
        return f'<b class="co">{html.escape(known)}</b> <small>{codes}</small>'

    def _held_of(self, tickers: Sequence[str]) -> list[Holding]:
        return [row for ticker in tickers if (row := self.by_ticker.get(ticker)) is not None]

    @staticmethod
    def _together(rows: Sequence[Holding]) -> str:
        """What several holdings of one company weigh together now."""
        return f"{sum(row.held for row in rows):.2f}%"

    def _company_share(self, tickers: Sequence[str]) -> str:
        """A company's share: its one holding's, before and now, or what several weigh together."""
        rows = self._held_of(tickers)
        if len(rows) < 2:
            return self._share(rows[0].ticker) if rows else ""
        return f'<span class="share"><b>{self._together(rows)}</b></span>'

    def _shares(self, row: Holding) -> tuple[str, str]:
        """A row's share before, that it is new or that it is unchanged, and now, or that it
        was sold; nothing before when the date compares with none."""
        before = row.before or ""
        if row.same:
            before = f'<i class="same">{self.word("same")}</i>'
        elif before == NO_SHARE:
            before = self.word("new")
        if row.left:
            return before, self.word("left")
        return before, self.word("exited") if row.exit else row.now

    def _filing(self, span: Mapping[str, Any]) -> str:
        """A passage's filing, as a link where its address is recorded, and that it came after
        the day opened."""
        address, later = self.reading.filings.get(span["revision_label"]), ""
        words = html.escape(f"{span['document_type']} · {str(span['published_at'] or '')[:10]}")
        if self.hindsight is not None and self._came_later(span["span_handle"]):
            same = self.available[span["span_handle"]].date() == self.hindsight[0].date()
            key = "filed_after_open" if same else "filed_after_day"
            later = f' <span class="tag late">{self.word(key)}</span>'
        if address is None:
            return f'<span class="filing">{words}</span>{later}'
        way = f'href="{html.escape(address, quote=True)}" target="_blank" rel="noreferrer"'
        return f'<a class="filing" {way}>{words}</a>{later}'

    def _risk(self, one: Watched, why: str, fold: str) -> str:
        """A company with a serious risk: its share, why, each risk whole, and who objects to it."""
        said = self._objected(one)
        spans = self._cited([h for risk in one.risks for h in risk["cited_finding_handles"]])
        # Only the paragraph's own first sentence, whole, is put away once the paragraph is read.
        first = first_sentence(str(one.risks[0]["causal_channel"]))
        again = " again" if why == self._plain(first) else ""
        # One filing stands beside a risk: a later one, where the risk rests on any.
        spans.sort(key=lambda span: not self._came_later(span["span_handle"]))
        filings = list(dict.fromkeys(self._filing(span) for span in spans))
        return (
            f"<li{fold}><details><summary>"
            f'<span class="who">{self._company(one.tickers)}</span>'
            + (f'<span class="ruled">{self.word("disputes")}</span>' if said else "")
            + self._company_share(one.tickers)
            + f'<span class="why{again}">{html.escape(why)}</span></summary>'
            + "".join(
                f"<p>{self.plain(str(risk['causal_channel']))}</p>"
                f"<p><b>{self.word('next')}</b> {self.plain(str(risk['recommendation']))}</p>"
                for risk in one.risks
            )
            + "".join(
                f"<p><b>{self.word(f'member.{o.member}')}</b> {self._on(one, on)}"
                f"{self.word(o.asks)} {self._ruled(o)} "
                f"{' '.join(filter(None, (self.plain(o.why), self._opened(o))))}</p>"
                for o, on in said
            )
            + f"</details>{filings[0] if filings else ''}</li>"
        )

    def _dispute(self, company: Watched, fold: str) -> str:
        """A disputed company: its share, and who objects to it, why and how that was ruled: said
        once where every objection ended alike, else on each member's own line. `fold` marks one a
        window keeps behind its count."""
        rows, said = self._held_of(company.tickers), self._objected(company)
        held = self._shares(rows[0])[1] if len(rows) == 1 else self._together(rows) if rows else ""
        ruled = [self._ruled(o) for o, _ in said]
        alike = len(set(ruled)) == 1
        return (
            f'<li{fold}><details><summary><span class="who">{self._company(company.tickers)}</span>'
            f'{ruled[0] if alike else ""}<span class="share"><b>{held}</b></span>'
            + "".join(
                f'<span class="why one"><em>{self.word(f"member.{one.member}")}</em> '
                f"{self._on(company, on)}<i>{self.word(one.asks)}</i> "
                f"{'' if alike else ruling + ' '}{self.plain(one.why)}</span>"
                for (one, on), ruling in zip(said, ruled, strict=True)
            )
            + "</summary>"
            + "".join(
                f"<p><b>{self.word(f'member.{one.member}')}</b> {self._on(company, on)}"
                f"{'' if alike else ruling + ' '}{words}</p>"
                for (one, on), ruling in zip(said, ruled, strict=True)
                if (words := self._opened(one))
            )
            + "</details></li>"
        )

    @staticmethod
    def _on(company: Watched, tickers: Sequence[str]) -> str:
        """The holdings an objection is on, where its company has more than one at issue."""
        if len(company.tickers) == 1:
            return ""
        return f"<small>{html.escape(', '.join(tickers))}</small> "

    def _ruled(self, one: _Objection) -> str:
        return f'<span class="ruled">{self.word(f"ruling.{one.ruling.lower()}")}</span>'

    def _opened(self, one: _Objection) -> str:
        """What an objection opens under its reason: the question it stands on and its member's
        words, less the sentence the reason already is."""
        rest = one.about[1:] if one.why and one.about[:1] == [one.why] else one.about
        said = (self._question_first(one) + self._spoken(rest)).rstrip()
        return said or ("" if one.why else self.word(one.asks))

    def _spoken(self, sentences: Iterable[str]) -> str:
        """Sentences in a row; a Chinese one takes no space after it."""
        return re.sub(r"(?<=[\u3002\uff01\uff1f]) ", "", " ".join(map(self.plain, sentences)))

    def _question_first(self, one: _Objection) -> str:
        """The question an objection stands on, said once before its member's words; nothing when
        those words, or the reason, are the question."""
        if not one.on or one.on in (one.why, *one.about):
            return ""
        return f'<span class="on">{html.escape(one.on)}{"。" if self.chinese else "."}</span> '

    def _alone(self, sentence: str) -> str:
        """A member's sentence as it stands outside the committee: one that only points at a
        question loses the pointer, and a question on one holding's review is that holding. One
        about any other question, a stance's name or a score the page has no name for is the full
        record's, and nothing here."""
        said = _LEAD_IN.sub("", sentence)
        for pointer in _POINTERS:
            said = pointer.sub("", said)
        questions = self.reading.questions
        companies = {
            alias
            for alias, asked in questions.items()
            if asked.kind == "HELD_WITH_ADVERSE_EVIDENCE" and len(asked.holdings) == 1
        }
        named = {alias for alias in _aliases(said) if alias[0] == "T"}
        scores = {m[2] for m in _SCORE.finditer(said)}
        # A ticker may be spelled as a seat is: `PM` alone is the company, where one is held.
        house = {m[0] for m in _HOUSE.finditer(_HOLDING.sub("", said))} - self.by_ticker.keys()
        unsaid = named - companies or scores - self.reading.scores.keys()
        return "" if unsaid or house else said

    def _standing(self, about: Sequence[str]) -> list[str]:
        """The sentences that stand outside the committee; one that points back at the sentence
        before it stands only behind that one."""
        shown, follows = list[str](), False
        for sentence in about:
            said = self._alone(sentence)
            follows = bool(said) and (follows or not _LEANS.match(said))
            if follows:
                shown.append(said)
        return shown

    def _reason(self, alias: str, ticker: str, text: str) -> tuple[str, list[str], str]:
        """Why a member objects to a holding, their sentences on it, and the question they object
        on: the sentences naming it or the question on it alone, else those naming a question it
        is among and no other holding, else all when they name nothing at all. Those that cannot
        stand outside the committee are left to the full record.

        The reason is the first of them that says more than the stance and the holding. Without
        one it is the point objected on, in the page's words: the one a stance names, else the
        only one on the holding. Without either there is none, and the sentences open only
        when they say more than a stance."""
        asked = [q for q, on in self.reading.questions.items() if ticker in on.holdings]
        alone = [q for q in asked if len(self.reading.questions[q].holdings) == 1]
        sentences = _sentences(_without_facts(text))
        near = self._naming({alias, *alone}, ticker, sentences)
        far = self._naming(set(asked), ticker, sentences, shared=True)
        about = near or far or ([] if any(map(_aliases, sentences)) else sentences)
        objected = {a for s in sentences if _objects(s) for a in _aliases(s)}
        points = [q for q in asked if q in objected] or (asked if len(asked) == 1 else [])
        on = " · ".join(self._point(self.reading.questions[q].kind) for q in points)
        shown = self._standing(about)
        if not any(self._gives_a_reason(said, ticker) for said in shown):
            shown = [on] if on else []
        for sentence in (*near, *far) or about:
            said = self._alone(sentence)
            whole = said and _objects(sentence) and not _LEANS.match(said)
            if whole and self._gives_a_reason(said, ticker):
                return said, shown, on
        return on, shown, on

    def _naming(
        self, names: Set[str], ticker: str, sentences: Iterable[str], *, shared: bool = False
    ) -> list[str]:
        """The sentences naming one of `names`, and of `shared` questions no holding; an objection
        alone takes with it the sentences after it that name nothing, which are its reason."""
        said, bare = list[str](), False
        for sentence in sentences:
            named = _aliases(sentence)
            ours = bool(named & names) and not (shared and any(n[0] == "H" for n in named))
            if named:
                bare = _objects(sentence) and not self._gives_a_reason(sentence, ticker)
                bare = bare and ours
            if bare or ours:
                said.append(sentence)
        return said

    def _gives_a_reason(self, sentence: str, ticker: str) -> bool:
        """Whether a sentence says more than a stance and the holding it is on."""
        for name in (self._called(ticker), ticker):
            sentence = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " ", sentence)
        return bool(_STANCE_ONLY.sub("", sentence))

    def _point(self, kind: str) -> str:
        return self._words(f"point.{kind.lower()}", self.chinese)

    def _answers(self) -> str:
        shown = ""
        if self.review is not None:
            risky = [one for one in self.watched if one.risks]
            watch = [
                self._risk(
                    one,
                    why,
                    ' class="over"' if at >= SHOWN["watch"] else "",
                )
                for at, (one, (_, why)) in enumerate(zip(risky, self.shown.watch, strict=True))
            ]
            shown += self._column("watch", watch, len(watch))
        if self.outcome:  # an open committee has not said whether anyone disputes
            disputes = [
                self._dispute(
                    one,
                    ' class="fold over"'
                    if at >= SHOWN["disputes"]
                    else ' class="fold"'
                    if at >= FIRST
                    else "",
                )
                for at, one in enumerate(one for one in self.watched if not one.risks)
            ]
            if disputes or not self.disputes:  # else each stands under what to watch, marked so
                shown += self._column("disputes", disputes, FIRST)
        return f'<div class="two answers">{shown}</div>' if shown else ""

    def _column(self, key: str, rows: Sequence[str], first: int) -> str:
        """A headed list of holdings and the count that opens the rest in place, by a checkbox
        since the page runs no script: past `SHOWN` on any window, past `first` on a narrow one."""
        box, more = "", ""
        name = "rest" if key == "disputes" else "rest-watch"
        for shown, mark in ((first, ""), (SHOWN[key], ' class="over"')):
            if len(rows) > shown:
                box = f'<input type="checkbox" id="{name}"{mark}>'
                count = self.word("more", count=len(rows) - shown)
                more += f'<label for="{name}"{mark}>{count}</label>'
        listed = "".join(rows) or f'<li class="none">{self.word("nothing")}</li>'
        column = f"<h2>{self.word(key)}</h2>{box}<ul>{listed}</ul>{more}"
        return f'<section class="{key}">{column}</section>'

    def _table(self, rows: Sequence[Holding], label: str) -> str:
        """Holdings by row: the company, its share before and now."""
        compared = self.shown.compared
        before = html.escape(compared[1]) if compared else ""
        dates = (before, self.word("day", date=self.shown.date[5:]))
        heads = "".join(f"<th scope=col>{date}</th>" for date in dates if date)
        return (
            f"<table><caption>{label}</caption><thead><tr><th scope=col>{self.word('company')}</th>"
            f"{heads}</tr></thead>"
            f"<tbody>{''.join(self._line(row) for row in rows)}</tbody></table>"
        )

    def _compared(self) -> tuple[str, str] | None:
        """The day the shares before are of, and that day named for what it is; None when none
        compares."""
        rows = (*self.positions.get("position_rows", ()), *self.positions.get("exit_rows", ()))
        if not self.reading.before or not rows:
            return None
        session = str(rows[0]["change_reference"]["prior_session"])[5:]
        observed = self.positions.get("basis") == "OBSERVED_RESEARCH_ENTRY"
        return session, self.said("before_open" if observed else "last_close", date=session)

    def _unpriced(self, row: Holding) -> str:
        """What a holding with no price on the date is held at, or left the book at."""
        if row.left:
            return self.said("left_book", date=row.left[5:])
        return self.said("no_price", date=row.since[5:]) if row.since else ""

    def _line(self, row: Holding) -> str:
        """One holding: its shares, and since when it has no price."""
        before, now = self._shares(row)
        note = self.shown.unpriced.get(row.ticker)
        priced = f"<br><small>{html.escape(note)}</small>" if note else ""
        return (
            f"<tr><th scope=row>{self.name(row.ticker)}{priced}</th>"
            + (f"<td>{before}</td>" if self.reading.before else "")
            + f"<td><b>{now}</b></td></tr>"
        )

    def _largest(self) -> str:
        held, moved = self.shown.held, self.shown.moved
        changes = self._table(moved[:LARGEST], self.word("changes")) if moved else ""
        largest = self._table(held[:LARGEST], self.word("largest"))
        return f'<div class="two">{largest}{changes}</div>'

    def _moved(self) -> list[Holding]:
        """The holdings whose share changed, the largest change first."""
        return sorted(
            (row for row in self.by_ticker.values() if abs(row.change) >= CHANGED),
            key=lambda row: (-abs(row.change), row.ticker),
        )

    def _covered(self) -> list[tuple[str, float]]:
        """The book's weight by what the review could do with it, in percent."""
        if self.review is None:
            return []
        coverage = self.review["dossier"]["coverage"]
        checked = Decimal(str(coverage.get("reviewed_ending_weight_coverage") or 0))
        nothing_filed = Decimal(str(coverage.get("nothing_filed_ending_weight_coverage") or 0))
        unread = max(Decimal(0), 1 - checked - nothing_filed)
        checked_points, no_filing_points, unread_points = (
            round(share * 10_000) for share in (checked, nothing_filed, unread)
        )
        # Balance the displayed parts at 100% on the larger of the two recorded shares.
        difference = 10_000 - checked_points - no_filing_points - unread_points
        if checked >= nothing_filed:
            checked_points += difference
        else:
            no_filing_points += difference
        parts = [
            ("checked", checked_points / 100),
            ("no_filing", no_filing_points / 100),
            (
                "unread",
                float(100 * unread) if 0 < unread < Decimal("0.0001") else unread_points / 100,
            ),
        ]
        return [part for part in parts if part[1] > 0]

    def _coverage(self) -> str:
        parts = self.shown.covered
        if not parts:
            return ""
        return (
            f'<section class="cover"><b>{self.word("review")}</b><p>'
            + "".join(
                f"<span>{self.word(key)} "
                f"<b>{'&lt;0.01' if share < 0.01 else f'{share:g}'}%</b></span>"
                for key, share in parts
            )
            + "</p></section>"
        )

    def _everything(self) -> str:
        exits = self._table(self.exits, self.word("exits")) if self.exits else ""
        return f'<section class="all">{self._table(self.held, self.word("all"))}{exits}</section>'

    def _findings(self) -> str:
        """Each reviewed company with what its filings say, then those with nothing to say."""
        if self.review is None:
            return ""
        dossier, by_company = self.review["dossier"], dict[str, list[Mapping[str, Any]]]()
        for finding in dossier["findings"]:
            for entity in finding["affected_entities"]:
                by_company.setdefault(entity, []).append(finding)
        cards = "".join(
            f"<article><h3>{self.name(entity)} {self._share(entity)}</h3><ul>"
            + "".join(self._finding(finding) for finding in findings)
            + "</ul>"
            + self._issuer_reading(entity)
            + "</article>"
            for entity, findings in sorted(
                by_company.items(), key=lambda one: (-self._now(one[0]), one[0])
            )
        )
        days = dossier["coverage"].get("nothing_filed_window_days")
        conclusions = self.review["recommendation"]["issuer_conclusions"]
        states = {
            issuer["entity_id"]: issuer.get("review_state") for issuer in dossier.get("issuers", ())
        }
        groups: dict[str, list[str]] = {}
        detail = []
        for issuer in conclusions:
            entity, conclusion = issuer["entity_id"], issuer["conclusion"]
            state = states.get(entity)
            share = self.reading.passage_share.get(entity)
            if conclusion == "NO_FINDING_IN_SCOPE" and (
                state != "EXECUTED_NO_FINDINGS" or share != 1
            ):
                label = self._reading_label(entity, state)
                detail.append(f"<p><b>{label}</b> {self.name(entity)}</p>")
            else:
                groups.setdefault(conclusion, []).append(entity)
            if entity not in by_company and (
                notes := self._issuer_reading(entity, share_note=False)
            ):
                detail.append(f"<div>{self.name(entity)}{notes}</div>")
        rest = "".join(
            f"<p><b>{label}</b> {html.escape(self._names(sorted(names)))}</p>"
            for label, names in (
                (self.word("clean"), groups.get("NO_FINDING_IN_SCOPE", [])),
                (self.word("days", days=days), groups.get("NOTHING_FILED", [])),
                (self.word("unread"), groups.get("EVIDENCE_GAP", [])),
            )
            if names
        ) + "".join(detail)
        rest += self._uncounted(dossier.get("issuers", ()))
        return (
            f'<section class="companies"><h2>{self.word("companies")}</h2>'
            f'<div class="cards">{cards}</div>'
            f'<div class="rest">{rest}</div></section>'
        )

    def _uncounted(self, issuers: Iterable[Mapping[str, Any]]) -> str:
        """The companies read with no record of the passages missing from some filing, in one line;
        the line alone where that is every company read, as in a review made before the count."""
        read = [v for v in issuers if str(v.get("review_state")).startswith("EXECUTED_")]
        found = [
            v["entity_id"]
            for v in read
            if v.get("missing_passages") is None or v.get("filings_uncounted")
        ]
        if not found:
            return ""
        names = html.escape(self._names(sorted(found))) if len(found) < len(read) else ""
        return f"<p><b>{self.word('passages_unrecorded')}</b> {names}</p>"

    def _reading_label(self, entity: str, state: str | None) -> str:
        share = self.reading.passage_share.get(entity)
        if state in {None, "UNSTATED", "NOT_REPORTED"} or share is None or share == 1:
            return self.word("reading_unrecorded")
        if share == 0:
            return self.word("unread")
        return self.word("reading_partial", share=f"{min(round(100 * share, 1), 99.9):g}")

    def _issuer_reading(self, entity: str, *, share_note: bool = True) -> str:
        notes: list[str] = []
        if (
            share_note
            and (share := self.reading.passage_share.get(entity)) is not None
            and share < 1
        ):
            notes.append(self._reading_label(entity, "EXECUTED_WITH_FINDINGS"))
        for issuer in self.review["dossier"].get("issuers", ()) if self.review else ():
            if issuer["entity_id"] == entity and (missing := issuer.get("missing_passages")):
                key = "passage_missing" if missing == 1 else "passages_missing"
                notes.append(self.word(key, count=missing))
                if uncounted := issuer.get("filings_uncounted"):
                    key = "filing_uncounted" if uncounted == 1 else "filings_uncounted"
                    notes.append(self.word(key, count=uncounted))
        if removed := self.reading.findings_left_out.get(entity):
            key = "finding_left_out" if removed == 1 else "findings_left_out"
            notes.append(self.word(key, count=removed))
        notes.extend(
            self._carried_label(child)
            for child in self.carried_children.values()
            if entity in child["ordered_entity_ids"]
        )
        return "".join(f"<p>{note}</p>" for note in notes)

    def _carried_label(self, child: Mapping[str, Any]) -> str:
        key = (
            "reading_carried_expired"
            if child["unit_id"] in self.reading.expired_children
            else "reading_carried"
        )
        return self.word(key, date=child["read_as_of"][:10])

    def _finding(self, finding: Mapping[str, Any]) -> str:
        key = _DIRECTIONS[finding["direction"]]
        spans = (
            self.spans[handle]
            for handle in finding["supporting_span_handles"]
            if handle in self.spans
        )
        quotes = "".join(
            f'<blockquote lang="en">{html.escape(str(span["excerpt"]))}</blockquote>'
            + self._filing(span)
            for span in spans
        )
        unchecked = any(handle not in self.spans for handle in _citations(finding))
        unit = self.reading.carried_findings.get(finding["finding_handle"])
        earlier = (
            "" if unit is None else f"<p>{self._carried_label(self.carried_children[unit])}</p>"
        )
        return (
            f'<li><span class="tag {key}">{self.word(key)}</span> {self.plain(finding["summary"])}'
            + (
                f"<details><summary>{self.word('quote')}</summary>{quotes}</details>"
                if quotes
                else ""
            )
            + (f"<p>{self.word('quote_unconfirmed')}</p>" if unchecked else "")
            + earlier
            + "</li>"
        )

    def _schedule(self) -> str:
        """What the daily schedule tells the person once, in this report."""
        return "".join(
            f"<p>{self.word(name, **slots)}</p>"
            for name, slots in (self.snapshot.get("schedule_notices") or {}).items()
        )

    def _data(self) -> str:
        """The companies a data fault kept from being chosen, in the owner's one sentence; what a
        rule settled stands in the page's record alone."""
        said = (
            self._said(row["message"]).format(
                reason=self._said(row["why"]), companies=self._names(row["companies"])
            )
            for row in self.snapshot.get("left_out") or ()
        )
        return "".join(f"<p>{html.escape(words)}</p>" for words in said)

    def _said(self, sentence: str) -> str:
        """The product's own sentence in the page's language."""
        token = ANSWER_LANGUAGE.set(self.reading.language)
        try:
            return str(worded(sentence))
        finally:
            ANSWER_LANGUAGE.reset(token)

    def document(self, record: str) -> str:
        language = "zh-CN" if self.reading.language == "zh" else "en"
        return (
            f'{document_open_slot(language)}<head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"{TITLE_SLOT}{self.word('title', date=self._date())}</title>"
            f"<style>{STYLE}</style></head><body><main>"
            + self._head()
            + self._answers()
            + self._book()
            + self._coverage()
            + self._largest()
            + self._everything()
            + self._findings()
            + f"<footer>{self._schedule()}{self._data()}<p>{self.word('claim')}</p></footer></main>"
            f'<details class="record"><summary>{self.word("record")}</summary>'
            f'<div lang="en">{whole_record(record)}</div></details>'
            "</body></html>"
        )


def _citations(finding: Mapping[str, Any]) -> tuple[str, ...]:
    """Every passage a finding cites, for what it says and against it."""
    against = finding.get("contradicting_span_handles", ())
    return (*finding["supporting_span_handles"], *against)


def _market_time(value: object) -> datetime | None:
    """A recorded time by the market's clock; None when none is recorded."""
    return datetime.fromisoformat(str(value)).astimezone(MARKET) if value else None


def whole_record(document: str) -> str:
    """A whole document's content: all it says, without its head or its own page frame."""
    return re.sub(r"(</?)main\b", r"\1div", page_content(document))


def _sentences(text: str) -> list[str]:
    """A text's sentences; a full stop inside a number or an abbreviation ends none, and a Chinese
    one ends its sentence with no space after it."""
    parts = re.split(
        r"(?<=[\u3002\uff01\uff1f])\s*"
        r"|(?<=[.!?])(?<!\b[A-Z]\.)(?<!Inc\.)(?<!Corp\.)(?<!Co\.)\s+",
        text.strip(),
    )
    return [part for part in parts if part] or [text]


def _aliases(sentence: str) -> set[str]:
    """The holdings and questions a sentence names."""
    return set(re.findall(rf"{_EDGE}[HT]\d+{_EDGE}", sentence))


def _objects(sentence: str) -> bool:
    """Whether a sentence can be an objection's: it holds that stance, or none."""
    stances = re.findall(rf"{_EDGE}(?:SUPPORT|OBJECT|RESERVE){_EDGE}", sentence)
    return not stances or "OBJECT" in stances


def first_sentence(text: str) -> str:
    """A text's first sentence, where its author wrote no short line."""
    return _sentences(text)[0]


def _without_facts(text: str) -> str:
    """The text without a fact's alias and the words the floor set beside it, however nested."""
    record = "材料" if language_of(text) == "zh" else "the record"
    out, at = [], 0
    for found in re.finditer(rf"{_EDGE}S\d+ \(", text):
        if found.start() < at:
            continue
        depth, end = 1, found.end()
        while end < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            end += 1
        out.append(text[at : found.start()] + record)
        at = end
    text = re.sub(rf"{_EDGE}S\d+{_EDGE}", record, "".join(out) + text[at:])
    if record == "材料":
        text = re.sub(r"材料(?:[\u3001\uff0c, 和与及]+材料)+", record, text)
        return re.sub(r" ?[(\uff08]材料[)\uff09]", "", text).replace("材料的", "材料里的")
    text = re.sub(r"the record(?:,? (?:and )?the record)+", "the records", text)
    return re.sub(r" ?\(the records?\)", "", text)


_DARK: Final = """
 --ground:#161715;--ground-light:#1a1b19;--paper:#232422;
 --ink:#f1f1ed;--body:#cecec6;--muted:#b0b0a8;--soft:#979b94;--line:#fffff020;--hair:#fffff010;
 --amber:#f2b762;--up:#79c6aa;--down:#e99b82;--wash:#ffffee09;
 --edge:inset 0 1px 0 #ffffff12,inset 0 0 0 1px #ffffff05,0 0 0 1px #0004,0 2px 4px #0003,0 12px
  36px #0003;
 --light:radial-gradient(ellipse 86% 74% at 8% -6%,#353632 0,transparent 75%),
  linear-gradient(140deg,#262724,#232422 75%)
"""
STYLE: Final = """
:root{
 color-scheme:light dark;
 --ground:#f0efec;--ground-light:#f6f5f3;--paper:#fdfcfb;
 --ink:#252725;--body:#494b46;--muted:#696b66;--soft:#7b7e77;--line:#34372d1f;--hair:#34372d12;
 --amber:#a4570c;--up:#227560;--down:#a44f38;--wash:#36342609;
 --edge:inset 0 1px 0 #fffffff0,0 0 0 1px #27291912,0 1px 3px #362e1c0b,0 8px 28px #32281c0b;
 --light:linear-gradient(170deg,#fff,#fdfcfb 70%);
 --gap:clamp(28px,5vw,70px);--pad:clamp(24px,4.15vw,58px)
}
/* The reader's system chooses, unless the page around a framed report says (`data-theme`). */
:root[data-theme=light]{color-scheme:light}
@media screen and (prefers-color-scheme:dark){:root:not([data-theme=light]){DARK}}
@media screen{:root[data-theme=dark]{color-scheme:dark;DARK}}
*{box-sizing:border-box}
body{margin:0;padding:clamp(12px,1.65vw,26px);font:400 15px/1.55 -apple-system,BlinkMacSystemFont,
 "Segoe UI Variable Text","Segoe UI","PingFang SC","Microsoft YaHei UI","Microsoft YaHei",Arial,
 sans-serif;color:var(--ink);background:linear-gradient(150deg,var(--ground-light),var(--ground))
 fixed;font-variant-numeric:tabular-nums;-webkit-font-smoothing:antialiased}
main{max-width:1176px;margin:auto;padding:35px var(--pad) 42px;background-color:var(--paper);
 background-image:var(--light);background-repeat:no-repeat;background-size:100% 1040px;
 box-shadow:var(--edge);border-radius:20px;display:grid;grid-template-columns:minmax(0,1fr) auto;
 column-gap:18px}
/* On the Workbench's sheet the page is that sheet: its paper shows through, its side padding holds
   the text and its thin bar scrolls it. */
@media screen{
 [data-framed]{--paper:#f9f8f5}
 :root[data-framed]{--pad:var(--sheet-pad)}
 [data-framed] body{padding:0;background:none}
 [data-framed] main{margin:0;padding-top:20px;background:none;box-shadow:none;border-radius:0}
 [data-framed]::-webkit-scrollbar{width:10px}
 [data-framed]::-webkit-scrollbar-button{display:none}
 [data-framed]::-webkit-scrollbar-track{margin-block:14px;background:transparent}
 [data-framed]::-webkit-scrollbar-thumb{border:solid transparent;border-width:0 4px 0 0;
  border-radius:6px;background:color-mix(in srgb,var(--muted) 28%,transparent) padding-box}
 [data-framed]::-webkit-scrollbar-thumb:hover{
  background-color:color-mix(in srgb,var(--muted) 65%,transparent)}
}
main>*{grid-column:1/-1;min-width:0}
/* The review's groups do not stand in every report. */
main>.two:not(.answers){grid-row:7}
main>.all{grid-row:8}
main>.companies{grid-row:9}
main>footer{grid-row:10}
.two:not(.answers)>table:only-child{grid-column:1/-1}
.co,.who,th[scope=row],.rest>div,footer{min-width:0;max-width:100%;overflow-wrap:anywhere}
th br+small{white-space:normal}
p,h1,h2,h3,ul,blockquote{margin:0;padding:0}
ul{list-style:none}
b,h1,h2,h3,strong,th{font-weight:600}
small{font-size:12px;font-weight:450;color:var(--muted);letter-spacing:.015em;white-space:nowrap}
a{color:var(--body);text-decoration-color:var(--line);text-underline-offset:4px}
a:hover{color:var(--ink);text-decoration-color:currentColor}
:focus-visible{outline:2px solid var(--amber);outline-offset:4px;border-radius:5px}
header{grid-row:1;display:flex;align-items:center;gap:6px 17px;flex-wrap:wrap}
h1{letter-spacing:-.036em;font-size:clamp(26px,2.7vw,34px);font-weight:600;display:flex;
 align-items:center;gap:14px;line-height:1.32;text-wrap:balance}
:lang(zh) h1{font-weight:500;letter-spacing:-.02em}
.mark{display:inline-grid;place-content:center;flex:none;width:.83em;height:.83em;
 position:relative;border:1.7px solid currentColor;border-radius:50%;color:var(--up)}
.mark::after{content:"";width:.335em;height:.165em;border:solid currentColor;border-width:0 0 2px
 2px;transform:translateY(-.045em) rotate(-45deg)}
.mark.warn{color:var(--amber)}.mark.bad{color:var(--down)}
.mark.warn::after{width:2px;height:.44em;box-sizing:border-box;border:solid currentColor;
 border-width:.28em 0 .08em;transform:none}
.mark.bad::before,.mark.bad::after{content:"";position:absolute;inset:0;margin:auto;width:.48em;
 height:0;border:0;border-top:2px solid currentColor;transform:rotate(45deg)}
.mark.bad::after{transform:rotate(-45deg)}
.tag,time{font-size:14px;color:var(--muted);font-weight:440}
header .tag+.tag{border-left:1px solid var(--line);padding-left:16px;line-height:1.15}
header .tag,header time{white-space:nowrap}
header .review-notice{flex:0 0 100%;min-width:0;margin:5px 0 0;color:var(--body);font-size:14px;
 line-height:1.55;overflow-wrap:anywhere;text-wrap:pretty}
header .review-notice+.review-notice{margin-top:-3px}
.tag.late{font-style:normal;font-weight:520;color:var(--amber);white-space:nowrap}
.filing+.tag.late{display:inline-block;vertical-align:baseline;font-size:13px;margin-inline:6px 0}
time{margin-left:auto;letter-spacing:.012em}
.two,.cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:var(--gap);
 align-items:start}
.answers{grid-row:3;margin-top:24px;border-top:1px solid var(--line);padding-top:24px}
h2,caption,.cover>b{font-size:18px;letter-spacing:-.018em;line-height:1.45}
.answers h2{margin-bottom:12px;font-weight:550;display:flex;align-items:center;gap:10px}
.key.pin,.answers h2::before{content:"";display:inline-block;flex:none;width:10px;height:10px;
 border-radius:50%;background:radial-gradient(circle at 32% 20%,#fff2bb 0,#ffbd48 34%,#c47112 77%,
 #99500b);box-shadow:0 0 0 2px #d589201c,0 0 10px #d78e2321,inset 0 0 0 1px #fff2}
.key.pin{width:8px;height:8px;margin:0 7px 1px 0}
summary{list-style:none;cursor:pointer}
summary::-webkit-details-marker{display:none}
.answers summary{display:flex;align-items:baseline;flex-wrap:wrap;gap:3px 9px;position:relative;
 padding:8px 22px 8px 0}
.answers summary::after,article summary::after,.record>summary::after{content:"";
 display:inline-block;width:6px;height:6px;color:var(--soft);border:solid currentColor;
 border-width:1.4px 1.4px 0 0;
 transform:rotate(45deg)}
.answers summary::after{position:absolute;right:4px;top:17px}
details[open]>summary::after{transform:rotate(135deg);color:var(--ink)}
.answers li{position:relative;isolation:isolate}
@media screen{.answers li:has(details[open])+li{margin-top:9px}}
.answers li::before{content:"";position:absolute;inset:3px 0;z-index:-1;border-radius:5px;
 pointer-events:none}
.answers li:has(summary:hover)::before,.answers li:has(details[open])::before{
 background:var(--wash);box-shadow:0 0 0 5px var(--wash)}
.who,.co{min-width:0}
.who b{font-weight:510;font-size:16px;letter-spacing:-.017em}
.co+small{margin-left:3px}
.share{white-space:nowrap;margin-left:auto;color:var(--muted)}
.share b{color:var(--ink);font-weight:525}
.why{flex:1 0 100%;font-size:14px;color:var(--body);line-height:1.55}
.answers p{margin-top:7px;font-size:14px;color:var(--body);line-height:1.6;overflow-wrap:anywhere}
.answers p:last-child{padding-bottom:12px}
.answers p b{font-weight:550;color:var(--ink);margin-right:5px}
.answers section.watch li{padding-bottom:9px}
.answers section.watch li+li{margin-top:8px}
.answers section.watch summary{padding-bottom:0}
@media screen{
 .answers section.watch summary:has(>.who+.share){display:grid;grid-template-columns:minmax(0,
  1fr) auto}
 .answers section.watch .why{grid-column:1/-1}
}
.filing{display:inline-flex;align-items:center;gap:8px;min-height:26px;font-size:13px;
 color:var(--muted);text-decoration:none}
a.filing::after{content:"↗";font:14px/1 "Segoe UI Symbol",sans-serif}
a.filing:hover{color:var(--amber)}
.ruled{font-size:13px;color:var(--muted)}
:lang(zh) .answers summary .why{font-size:15px}
:lang(zh) .answers h2{font-weight:500}
main .answers section:where(.disputes) summary{min-height:46px;padding-block:10px}
.answers details[open] .again{display:none}
@media screen and (min-width:1100px){
 main .answers section:where(.disputes) .who{flex:1}
 main .answers section:where(.disputes) .share{min-width:76px;text-align:right}
}
@media screen and (min-width:961px){
 html:lang(en) main .answers section:where(.disputes) li{padding-bottom:12px}
 html:lang(en) .answers section.watch li{padding-bottom:4px}
}
main .answers section:where(.disputes) summary::after{top:19px}
@media screen and (min-width:741px){article h3{position:sticky;top:24px}}
main .answers section:where(.disputes) details:not([open]) .why{display:none}
.why em,.why i{font-style:normal;color:var(--amber);font-weight:500}
.on{color:var(--muted)}
.answers input,.answers label{display:none}
.answers .none{padding:9px 0;line-height:1.55;color:var(--muted)}
.answers h2:has(~ul>.none:only-child)::before{background:transparent;box-shadow:inset 0 0 0 1.5px
 var(--soft)}
/* A single checkbox and the count labels already belong to each list. */
@media screen{
 main:not(:has(.cover)) .book{grid-column:1/-1;margin-bottom:16px}
 .answers>section{position:relative;min-width:0}
 .answers>section:only-child{grid-column:1/-1}
 .answers>section:only-child li{max-width:78ch}
 .answers>section:has(>ul>li.none:only-child){display:flex;align-items:baseline;gap:15px}
 .answers>section:has(>ul>li.none:only-child) h2{margin:0}
 .answers>section>ul>li.none:only-child{padding:0}
 .answers input{position:absolute;bottom:0;left:0;width:1px;height:1px;opacity:0;margin:0}
 .answers label{cursor:pointer;align-items:center;gap:10px;width:max-content;min-height:40px;
   margin-top:4px;padding-inline:8px;margin-left:-8px;border-radius:7px;font-size:14px;
    font-weight:500;color:var(--body)}
 .answers label::after{content:"";width:7px;height:7px;border:solid currentColor;border-width:0
  1.5px 1.5px 0;transform:translateY(-2px) rotate(45deg)}
 .answers label:hover,.answers input:focus-visible~label{color:var(--ink);background:var(--wash)}
 .answers input:focus-visible~label{outline:2px solid var(--amber);outline-offset:2px}
 .answers input.over:not(:checked){display:block}
 .answers input.over:not(:checked)~ul>li.over{display:none}
 .answers input.over:not(:checked)~label.over{display:inline-flex}
}
@media screen{
 /* One empty side is a quiet note beside the populated list's heading. */
 .answers:has(.none):has(details)>section{grid-column:1/-1;grid-row:1}
 .answers:has(.none):has(details)>section:has(.none){justify-self:end;z-index:1;gap:10px}
 .answers:has(.none):has(details)>section:has(.none) h2{font-size:14px;font-weight:400;
  line-height:1.85;letter-spacing:0;color:var(--muted)}
 .answers:has(.none)>section:has(details)>h2{padding-right:46%}
 .answers:has(.none) .why{max-width:82ch}
}
@media screen and (min-width:961px){
 /* No lone seventh row behind a count on a wide sheet. */
 .answers section:has(>ul>li:nth-child(7):last-child)>input.over:not(:checked),
 .answers section:has(>ul>li:nth-child(7):last-child)>input.over:not(:checked)~label.over{
  display:none}
 .answers section:has(>ul>li:nth-child(7):last-child)>input.over:not(:checked)~ul>li.over{
  display:list-item}
}
@media screen and (max-width:960px){
 /* Three rows of each list, then its narrow count. */
 .answers input:not(:checked){display:block}
 .answers input:not(:checked)~ul>li.fold{display:none}
 .answers input:not(:checked)~label:not(.over){display:inline-flex}
 .answers input.over:not(:checked)~label:not(.over)~label.over{display:none}
 .answers label{min-height:44px}
}
.book{grid-row:5;grid-column:1;align-self:center}
.cover{grid-row:5;grid-column:2;align-self:center;display:flex;align-items:baseline;gap:15px}
.book,.cover{margin-top:20px;margin-bottom:16px}
.book p,.cover p{display:flex;gap:5px 18px;flex-wrap:wrap;align-items:baseline;color:var(--muted);
 font-size:13px}
.book b,.cover p b{color:var(--ink);font-size:15px;font-weight:520}
.book p>b{font-size:19px;font-weight:580}
.cover>b{font-size:15px}
table{border-spacing:0;border-collapse:collapse;width:100%;text-align:right}
caption{text-align:left;font-weight:600;padding-bottom:12px}
th,td{padding:8px 0;font-weight:400;vertical-align:baseline}
thead th{font-size:13px;color:var(--muted);padding:0 0 9px;vertical-align:bottom;
 word-break:keep-all}
th:first-child{text-align:left}
td,th:not(:first-child){white-space:nowrap;padding-left:16px;width:1%}
td{color:var(--muted)}td b{font-weight:550;color:var(--ink)}
th .co{font-weight:480;letter-spacing:-.012em}
tbody tr:hover{background:var(--wash)}
.same{font-style:normal}
.all,.companies,footer{border-top:1px solid var(--line);padding-top:28px;margin-top:35px}
.all table+table{margin-top:36px}
.all tr:nth-child(5n):not(:last-child){border-bottom:1px solid var(--hair)}
.companies h2,.all caption{font-size:22px}
.companies h2{margin-bottom:20px}
article{padding:18px 0;border-top:1px solid var(--line);min-width:0}
h3{font-size:16px;display:flex;align-items:baseline;gap:5px;flex-wrap:wrap}
article li{margin-top:11px;color:var(--body);line-height:1.62;overflow-wrap:anywhere}
article .tag{margin-right:5px;font-weight:520}
.mixed{color:var(--amber)}.helps{color:var(--up)}.hurts{color:var(--down)}
article summary{color:var(--muted);font-size:14px;padding:5px 0}
article summary::after{margin:0 0 2px 8px}
blockquote{padding:14px 17px;background:var(--wash);border-left:2px solid var(--line);
 font:16px/1.6 Georgia,serif;white-space:pre-line;overflow-wrap:anywhere}
.rest p,footer,.none{font-size:14px;color:var(--muted)}
.rest p{margin-top:15px}.rest p b{color:var(--body)}
.record{max-width:1176px;margin:14px auto 30px;padding:0 var(--pad);overflow-wrap:anywhere}
.record>summary{display:flex;align-items:center;gap:9px;width:max-content;min-height:40px;
 font-size:14px;color:var(--muted)}
.record>summary:hover{color:var(--ink)}
.record table{display:block;overflow:auto}.record pre{white-space:pre-wrap}
/* Long-form reading */
.cards{display:block}
article{display:grid;grid-template-columns:minmax(210px,29%) minmax(0,1fr);gap:var(--gap);
 padding-block:27px}
article h3{align-self:start;font-size:17px;line-height:1.45}
article h3 .share{flex-basis:100%;font-size:15px;margin-left:0;font-weight:425}
article li{margin-top:20px}
article li:first-child{margin:0}
article summary{display:flex;align-items:center;width:max-content;gap:1px;margin-top:5px;
 padding-block:4px}
article summary:hover{color:var(--ink)}
article .filing{margin:2px 0 10px}
article blockquote+blockquote{margin-top:12px}
.rest{border-top:1px solid var(--line);padding-top:12px;line-height:1.8;display:grid;
 grid-template-columns:repeat(2,minmax(0,1fr));column-gap:var(--gap)}
.rest>p{grid-column:1/-1}
.rest>p>b:first-child{display:block;font-size:15px;margin-bottom:5px}
.rest>p+div,.rest>p+div+div{margin-top:15px}
.rest>div{display:flex;flex-wrap:wrap;align-items:baseline;gap:0 8px;padding:5px 0;
 border-top:1px solid var(--hair)}
.rest .co{font-size:14px;font-weight:500;color:var(--body)}
.rest>div>p{margin:0 0 0 auto;font-size:13px}
@media screen{
 .all thead th{position:sticky;top:0;z-index:1;background:var(--paper);padding-block:10px;
  box-shadow:0 1px var(--line)}
 .all th:not(:first-child),.all td{min-width:154px}
 .all td{padding-block:10px}
 .all .same{font-size:13px}
 .two:not(.answers){border-top:1px solid var(--line);padding-top:20px}
 .two:not(.answers) td{font-size:15px}
 .two:not(.answers) th{overflow-wrap:anywhere}
 .two:not(.answers) tbody .co{font-size:15px}
 .two:not(.answers) thead th:not(:first-child){min-width:98px}
 .two:not(.answers) tbody tr:nth-child(5)>*{border-bottom:1px solid var(--line);
  padding-bottom:15px}
 .two:not(.answers) tbody tr:nth-child(6)>*{padding-top:15px}
 .answers p+p{margin-top:4px}
 .answers p{margin-right:15px}
 main .answers section:where(.disputes) details[open] .why{padding-top:5px}
 main .answers section:where(.disputes) details[open] summary{padding-bottom:0}
 main .answers section:where(.disputes) li:has(details[open]){padding-bottom:0}
 .answers section.watch li:has(details[open]){margin-bottom:10px}
 .answers p b,article .tag{white-space:nowrap}
}
@media screen and (min-width:961px){
 main:lang(en) .two:not(.answers) th:not(:first-child){min-width:84px;white-space:normal;
  line-height:1.36;vertical-align:bottom;text-wrap:balance}
 main:lang(en) .two:not(.answers) td{min-width:84px}
}
@media screen and (max-width:1099px){
 :root{--gap:38px;--pad:32px}
 main .answers section:where(.disputes) .ruled{order:1;flex-basis:100%}
 main .answers section:where(.disputes) .why{order:2}
 main .answers section:where(.disputes) summary{gap:0 6px;padding:5px 16px 5px 0}
 main .answers section:where(.disputes) summary::after{top:14px}
 main .answers section:where(.disputes) .who b{font-size:15px}
 html:lang(en) main .answers section:where(.disputes) li{padding-bottom:2px}
 .two:not(.answers) thead th:not(:first-child){min-width:86px;white-space:normal;line-height:1.35;
  vertical-align:bottom}
 .two:not(.answers) th:not(:first-child),.two:not(.answers) td{padding-left:12px}
 .book p,.cover p{column-gap:12px}
}
@media screen and (max-width:960px){
 :root{--gap:29px;--pad:26px}
 main{padding-block:28px}
 header{gap:6px 12px}
 header .tag+.tag{padding-left:11px}
 .book,.cover{grid-column:1/-1;justify-self:start;margin:0}.cover{grid-row:6}
 .book{margin-top:20px}
 .cover{margin:7px 0 16px}
 .two:not(.answers){grid-template-columns:1fr;row-gap:36px}
 .two:not(.answers) th:not(:first-child),.two:not(.answers) td,.all th:not(:first-child),.all td{
  min-width:135px}
 .answers h2{margin-bottom:9px}
 .answers .who b{font-size:15px}
 .answers summary{column-gap:4px;padding-right:17px}
 .answers .share{font-size:14px}
 .answers .why{font-size:14px}
 main .answers section:where(.disputes) .ruled{font-size:12px}
 article{grid-template-columns:minmax(175px,28%) minmax(0,1fr)}
}
@media screen and (max-width:800px){
 body{padding:9px}
 :root{--pad:23px;--gap:22px}
 .tag,time{font-size:13px}
 main .answers section:where(.disputes) summary{padding-block:8px}
 main .answers section:where(.disputes) summary::after{top:16px}
 .answers section.watch .why{font-size:14px}
 .answers section.watch li{padding-bottom:7px}
 .answers .who{max-width:100%}
}
@media screen and (max-width:740px){
 :root{--pad:21px}
 main{padding-block:24px;border-radius:16px;grid-template-columns:minmax(0,1fr)}
 header h1{flex-basis:100%;margin-bottom:4px;gap:10px}
 header:not(:has(.tag)) h1{flex-basis:auto;margin-bottom:0}
 .answers{grid-template-columns:1fr;row-gap:16px}
 .answers:not(:has(.none)) section+section{border-top:1px solid var(--line);padding-top:16px}
 main .answers section:where(.disputes) .ruled{flex-basis:auto;order:0}
 main .answers section:where(.disputes) summary{align-items:baseline;gap:2px 10px;min-height:43px}
 .answers .why,.answers section.watch .why{font-size:15px}
 .answers summary{column-gap:10px}
 .answers section.watch li+li{margin-top:5px}
 .answers section.watch li{padding-bottom:6px}
 .all th:not(:first-child),.all td,.two:not(.answers) th:not(:first-child),.two:not(.answers) td{
  min-width:105px;padding-left:10px}
 thead th{white-space:normal!important;line-height:1.4;vertical-align:bottom;text-wrap:balance}
 .cover{flex-wrap:wrap;gap:4px 10px}
 .cover p{font-size:13px}
 article{grid-template-columns:minmax(0,1fr);gap:12px;padding-block:21px}
 .rest{grid-template-columns:minmax(0,1fr)}
 .rest>p+div+div{margin-top:0}
 article h3 .share{flex-basis:auto;margin-left:auto}
 .companies h2,.all caption{font-size:20px}
 .all,.companies,footer{margin-top:27px;padding-top:21px}
}
@media screen and (max-width:560px){
 body{padding:6px}
 :root{--pad:16px}
 main{padding-block:20px}
 h1{font-size:24px}
 header{gap:5px 9px}
 header .tag+.tag{padding-left:9px}
 header .tag,time{font-size:12px}
 header .review-notice{font-size:13px}
 /* A date that has no room beside the title or its tags starts its own line. */
 header:not(:has(.tag)) time,header:has(.tag.late+.tag.late) time,
 html:lang(en) header:has(.tag.late) time{flex-basis:100%;margin-left:0}
 .filing+.tag.late{margin-inline-start:3px;font-size:12px}
 .answers{margin-top:18px;padding-top:16px}
 .book{margin-top:16px}
 .answers h2{margin-bottom:6px;font-size:17px}
 main .answers section:where(.disputes) .ruled{order:1;flex-basis:100%}
 main .answers section:where(.disputes) summary{gap:0 5px}
 .answers summary,main .answers section:where(.disputes) summary{column-gap:5px;
  padding-right:19px}
 .answers .share{font-size:14px}
 .answers section.watch .why,.answers p{font-size:14px}
 .answers section.watch .share{letter-spacing:-.018em}
 .answers .who b{font-size:15px}
 .answers .who small{font-size:11px}
 .answers p{margin-right:1px}
 .filing{min-height:35px}
 .book p,.cover p{gap:5px 12px}
 .all th:not(:first-child),.all td,.two:not(.answers) th:not(:first-child),.two:not(.answers) td{
  min-width:72px;padding-left:7px}
 .two:not(.answers) th:not(:first-child),.all th:not(:first-child){max-width:83px}
 thead th{font-size:12px}
 .two:not(.answers) td,.two:not(.answers) tbody .co,.all tbody .co,.all td{font-size:14px}
 td .same{font-size:12px}
 tbody .co{overflow-wrap:anywhere}
 tbody small{font-size:11px}
 article h3 .share{flex-basis:100%;margin:0}
 article h3{font-size:16px;gap:3px}
 article li{font-size:14px}blockquote{padding:12px;font-size:15px}
 .rest p{overflow-wrap:anywhere}
}
@media screen and (max-width:440px){
 html:lang(en) .two:not(.answers) th:not(:first-child),html:lang(en) .all th:not(:first-child){
  min-width:69px;max-width:72px}
 html:lang(en) .all td:not(:last-child),html:lang(en) .two:not(.answers) td:not(:last-child){
  font-size:13px}
 .answers .co+small{margin-left:2px}
 article details summary{padding-block:7px}
}
@page{size:auto;margin:15mm 14mm}
@media print{
 :root{color-scheme:light;--ink:#171815;--body:#2c2d2a;--muted:#4a4d49;--paper:#fff;--gap:9mm}
 body{background:white;padding:0;font-size:10pt;line-height:1.42;orphans:3;widows:3}
 main{display:flex;flex-direction:column;margin:auto;max-width:none;background:white;
  box-shadow:none;border-radius:0;padding:0}
 main>*{display:block}
 header{order:-4;display:flex;break-after:avoid;gap:4pt 9pt}
 .answers{display:contents}
 .answers>section.watch{order:-1;margin-top:12pt;border-top:1px solid var(--line);padding-top:8pt}
 .answers>section+section{order:1;break-before:page}
 .answers>section+section:has(.none){break-before:auto}
 main .answers section:where(.disputes) h2{margin-top:0}
 main>.two:not(.answers),.all,.companies,footer{order:2}
 .cover{order:0}
 .book{break-after:avoid}
 main .answers section:where(.disputes) li{padding-block:6pt}
 .answers summary+*{break-before:avoid}
 .book,.cover{margin:10pt 0;align-self:auto}
 .cover{display:flex}
 .cover b,.book b,.cover p b,.book p>b{font-size:11pt}
 .tag,time,.book p,.cover p,.filing,.ruled,small,.filing+.tag.late{font-size:9pt}
 header .review-notice{font-size:10pt;break-inside:avoid;break-after:avoid}
 h1{font-size:20pt}
 h2,.all caption,.companies h2{font-size:14pt}
 h2,h3,caption,thead,summary{break-after:avoid}
 .answers summary,main .answers section:where(.disputes) summary{min-height:0;padding:2pt 0}
 .answers h2{margin:9pt 0 4pt}
 .answers .who b,.answers .share,h3,.who b{font-size:11pt}
 .answers li,.answers section.watch li{padding:6pt 0;border-bottom:.5pt solid #ddd;
  break-inside:avoid}
 .answers section.watch li+li{margin-top:0}
 .answers summary::after,article summary::after,.answers li::before{display:none}
 .answers .why,.answers p,.answers p:last-child{font-size:9.5pt!important;padding:0;
  margin-top:2pt}
 main .answers section:where(.disputes) details:not([open]) .why{display:block}
 .answers details::details-content,article details::details-content{content-visibility:visible;
  display:block}
 @supports selector(::details-content){.answers .again{display:none}}
 .answers details{break-inside:avoid}
 .two:not(.answers){display:block;break-before:page}
 main:not(:has(.answers details))>.two:not(.answers){break-before:auto}
 .two table{break-inside:avoid}
 table+table{margin-top:18pt}
 th,td{padding:3pt 0;font-size:10pt}
 thead th{padding-bottom:4pt;font-size:9pt;border-bottom:.5pt solid #adada7}
 tbody tr{break-inside:avoid;border-bottom:.45pt solid #e1e2de}
 caption{font-size:13pt;padding-bottom:6pt}
 .all,.companies{margin:0;padding:0;border:none;break-before:page}
 .all td,.all tbody th{padding-block:2pt}
 .all table+table{break-inside:avoid}
 .all table+table{margin-top:16pt}
 .companies h2{margin-bottom:8pt}
 .cards,article,article h3{display:block}
 article{padding:10pt 0}
 article h3 .share{font-size:10pt;margin-left:12pt}
 article li{font-size:10pt;line-height:1.43;margin-top:8pt;break-inside:avoid}
 article li:first-child{margin-top:4pt}
 article details:not([open]) summary,article details:not([open]) blockquote{display:none}
 article details:has(+details),article details:not([open])::details-content{display:inline}
 article details[open]{display:block}
 article summary{font-size:10pt}
 article blockquote{font-size:10pt;padding:5pt 9pt}
 .filing,article .filing{margin:0 7pt 0 0;min-height:0;color:#454640;display:inline-block;
  white-space:nowrap;text-decoration:none}
 a.filing::after{display:none}
 .rest p,.rest .co,footer,.rest>p>b:first-child{font-size:9pt}
 .rest p{line-height:1.5;break-inside:avoid}
 .rest>*{break-inside:avoid}
 .rest>div{padding:1pt 0}
 .record:not([open]){display:none}
 .mark,.answers h2::before,.key.pin{print-color-adjust:exact;-webkit-print-color-adjust:exact}
}
""".replace("DARK", _DARK)
