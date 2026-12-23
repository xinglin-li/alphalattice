"""A dated delivery's page as a person reads it: the answer on its first screen, in few words.

The page is composed from the delivery's structured sections and holds no id, hash, enum or
alias; the full record, closed, keeps every one of them at its end. It is one file that needs
no script and no network, and it prints.
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from alphalattice.interface.local_application.cli_contract import ANSWER_LANGUAGE, worded
from alphalattice.interface.local_application.message_catalog import catalog_words, language_of

Language = Literal["en", "zh"]

LARGEST: Final = 10
"""How many of the largest holdings, and of the largest changes, the first screen lists."""
SHOWN: Final = 6
"""The disputed holdings, and those to watch, a window shows; it counts the rest, one press away."""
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
        questions: Each committee question, by the alias its members call it.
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
    questions: Mapping[str, Question] = field(default_factory=dict)
    rulings: Mapping[str, str] = field(default_factory=dict)
    objections: Sequence[Mapping[str, Any]] = ()
    filings: Mapping[str, str] = field(default_factory=dict)
    expired: bool = False
    open_passed: bool = False
    passage_share: Mapping[str, float] = field(default_factory=dict)
    findings_left_out: Mapping[str, int] = field(default_factory=dict)
    expired_children: frozenset[str] = frozenset()
    carried_findings: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _Row:
    """One holding or exit: its shares before and now, as they print, and its change in basis
    points; no share before when the date compares with none. A holding with no price on the
    date names the session of the close it is held at, and one that left the book for want of a
    price that of the close it left at."""

    ticker: str
    before: str | None
    now: str
    change: float
    since: str | None = None
    left: str | None = None

    @property
    def same(self) -> bool:
        return self.before == self.now

    @property
    def held(self) -> float:
        return float(self.now.rstrip("%"))

    @property
    def was(self) -> float:
        return float((self.before or NO_SHARE).rstrip("%"))


_FRAME: Final = re.compile(
    r"<!doctype[^>]*>|</?(?:html|head|body)\b[^>]*>|<meta\b[^>]*>"
    r"|<title\b.*?</title>|<style\b.*?</style>",
    re.IGNORECASE | re.DOTALL,
)
"""What frames a document apart from its content."""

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

_STANCE_ONLY: Final = re.compile(
    r"\b[HTM]\d+\b(?: \((?:[^()]|\([^()]*\))*\))?|\b(?:ALPHA|RISK|CRO|PM)\b|(?i:\b(?:(?:support|"
    r"object|reserv|challeng|suggest|consider|recommend|avoid|reduc|trim|stance|position|view|final"
    r"|blind|holding|point|question|name|record)\w*|stands?|still|here|see|per|from|both|all|i|we|my|"
    r"our|its?|on|to|and|or|for|of|the|an?|this|that|these|those|at|in|is|are|as|with)\b)|反对|支持|"
    r"保留|异议|意见|立场|观点|建议|考虑|减持|减仓|降低|仓位|回避|避开|持仓|持有|问题|[对于和与及或我们的该此这在上"
    r"是为持点个只均都也]|[\d_]|[^\w]"
)
"""What a sentence says when it only takes a stance on a holding: nothing is left without it."""

_DIRECTIONS: Final = {"ADVERSE": "hurts", "MITIGATING": "helps", "MIXED": "mixed"}
_SEVERITIES: Final = ("HIGH", "MODERATE", "LOW")
_HOLDING: Final = re.compile(r"\b(H\d+) \(([A-Z][A-Z0-9.\-]*), [\d.]+%\)")
_CODES: Final = re.compile(r"\b(?:ISSUE|FIND|SPAN|DOC)-[A-Z0-9][\w\-]*:?\s?")
_STANCES: Final = re.compile(
    r"\b(?:SUPPORT|OBJECT|RESERVE|ADOPT|REJECT|HIGH|MEDIUM|MODERATE|LOW|[A-Z]+(?:_[A-Z]+)+)\b"
)


@dataclass(frozen=True)
class _Objection:
    """Who objects to a holding and what they ask (`reduce`, or `objects` for a challenge alone),
    why in their own short line or their first sentence that gives a reason, else the point they
    object on, else nothing; all their sentences on it, and the ruling that answers it, or what
    became of its point."""

    member: str
    asks: str
    why: str
    about: list[str]
    ruling: str


def person_page(snapshot: Mapping[str, Any], record: str, reading: Reading) -> str:
    """Compose a dated delivery's page.

    Args:
        snapshot: The delivery, whole, before its page.
        record: The full record, itself a whole HTML document, shown closed at the end.
        reading: The language, company names and filings the page is read with.

    Returns:
        One self-contained HTML document.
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
        self.widest = max((max(r.held, r.was) for r in self.by_ticker.values()), default=0) or 1.0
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
        self.risks = self._risks()

    # Words.

    def word(self, key: str, **slots: object) -> str:
        return html.escape(self._words(key, self.chinese, **slots))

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
        chinese = language_of(text) == "zh"
        text = _HOLDING.sub(lambda m: self._called(m[2]), _CODES.sub("", _without_facts(text)))
        text = re.sub(r"\bH\d+\b", lambda m: self._called(self.aliases.get(m[0], m[0])), text)
        text = re.sub(r"\bT\d+\b", lambda m: self._question(m[0], chinese), text)
        text = re.sub(
            r"\bM\d+\b", lambda m: self._words(self.members.get(m[0], "earlier"), chinese), text
        )
        text = _STANCES.sub(lambda m: m[0].replace("_", " ").lower(), text)
        text = re.sub(r"(\b[^().;:]{2,60}?) \(\1\)", r"\1", " ".join(text.split()))
        text = re.sub(r"\s+([,.;:)])", r"\1", text)
        return html.escape(text[:1].upper() + text[1:])

    def _question(self, alias: str, chinese: bool) -> str:
        """A question as what it asks about: the holding under evidence, else its subject."""
        asked = self.reading.questions.get(alias)
        if asked is None:
            return self._words("earlier", chinese)
        if asked.kind == "HELD_WITH_ADVERSE_EVIDENCE":
            return ("、" if chinese else ", ").join(self._called(t) for t in asked.holdings)
        return self._words(f"question.{asked.kind.lower()}", chinese)

    def _called(self, ticker: str) -> str:
        return self.reading.companies.get(ticker) or ticker

    def _names(self, tickers: Iterable[str]) -> str:
        return ("、" if self.chinese else ", ").join(self._called(t) for t in tickers)

    # Facts.

    def _rows(self, table: str) -> Iterator[_Row]:
        for row in self.positions.get(table) or ():
            ticker, change = str(row["name"]), str(row["change"])
            moved = float(change) if re.fullmatch(r"[+-]?[\d.]+", change) else 0.0
            yield _Row(
                ticker,
                self.reading.before.get(ticker),
                str(row["weight"]),
                moved,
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
                why, about = self._reason(alias, ticker, str(item["text"]))
                why = str(lines.get(alias) or why)
                member, others = words["member"].lower(), found.setdefault(ticker, [])
                if (member, ruling) not in {(one.member, one.ruling) for one in others}:
                    others.append(_Objection(member, asks, why, about, ruling))
        return sorted(found.items(), key=lambda one: (-self._now(one[0]), one[0]))

    def _risks(self) -> list[Mapping[str, Any]]:
        """The review's material issues, the most severe first, then the largest holding."""
        if self.review is None:
            return []
        return sorted(
            self.review["receipt"]["submission"]["material_issues"],
            key=lambda issue: (
                _SEVERITIES.index(issue["severity_if_true"]),
                -max((self._now(t) for t in issue["affected_entities"]), default=0.0),
            ),
        )

    def _now(self, ticker: str) -> float:
        row = self.by_ticker.get(ticker)
        return 0.0 if row is None else row.held

    def _watched(self) -> list[Mapping[str, Any]]:
        """The severe risks; when none is severe, the three that stand first."""
        severe = [r for r in self.risks if r["severity_if_true"] == "HIGH"]
        return severe or self.risks[:3]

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

    # Parts.

    def _verdict(self) -> tuple[str, str]:
        """The answer's words and its tone: what the committee decided, else the review."""
        if self.outcome:
            key = _OUTCOMES.get(self.outcome, "passed")
            tone = {"declined": "bad", "yours": "warn"}.get(key, "good")
            if self.disputes:
                return self.word(f"{key}_disputed", count=len(self.disputes)), tone
            return self.word(key), tone
        if self.review is None:
            return self.word("review_absent"), "warn"
        route = self.review["recommendation"]["route"]
        key, tone = _ROUTES.get(route, ("review_passed", "good"))
        return self.word(key), tone

    def _head(self) -> str:
        words, tone = self._verdict()
        kept = [self.word("unchanged")] if self.disputes else []
        late = [self.word("open_passed")] if self.reading.open_passed else []
        late += [self.word("expired")] if self.reading.expired else []
        notice = ""
        if self.outcome and self.review is not None:
            route = self.review["recommendation"]["route"]
            if route in _ROUTE_NOTICES:
                if tone == "good":
                    tone = "warn"
                notice = f'<p class="review-notice">{self.word(_ROUTE_NOTICES[route])}</p>'
        return (
            f'<header><h1><i class="mark {tone}" aria-hidden="true"></i>{words}</h1>'
            + "".join(f'<span class="tag">{t}</span>' for t in kept)
            + "".join(f'<span class="tag late">{t}</span>' for t in late)
            + f"<time>{self.word('day', date=self._date())}</time>{notice}{self._made_later()}"
            "</header>"
        )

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

    def _made_later(self) -> str:
        """That the review was made after its day opened, and how many findings rest on filings
        that came after it: nothing here was known to who held the positions from the open."""
        if self.hindsight is None or self.review is None:
            return ""
        opened, cutoff = self.hindsight
        shown = [f for f in self.review["dossier"]["findings"] if f["affected_entities"]]
        later = sum(any(map(self._came_later, _citations(f))) for f in shown)
        key = {0: "later_none", 1: "later_one"}.get(later, "later_some")
        counted = self._words(key, self.chinese, count=later, total=len(shown))
        if cutoff.date() == opened.date():
            words = self.word("reviewed_after_open", counted=counted)
        else:
            words = self.word("reviewed_after_day", date=cutoff.date(), counted=counted)
        return f'<p class="review-notice">{words}</p>'

    def _date(self) -> str:
        return str((self.positions.get("schedule") or {}).get("entry_session", ""))

    def _strip(self) -> str:
        """Every holding a slice, as wide as its share; those to watch or disputed in amber."""
        marked = {t for risk in self._watched() for t in risk["affected_entities"]}
        marked |= {ticker for ticker, _ in self.disputes}
        key = f'<span><i class="key pin"></i>{self.word("marked")}</span>' if marked else ""
        top = sum(row.held for row in self.held[:LARGEST])
        slices = "".join(
            f'<i class="{"pin" if row.ticker in marked else "top" if n < LARGEST else ""}"'
            f' style="flex:{row.held}" title="'
            f'{html.escape(self._called(row.ticker), quote=True)} {row.now}"></i>'
            for n, row in enumerate(self.held)
        )
        return (
            f'<section class="book"><p><b>{self.word("count", count=len(self.held))}</b>'
            f'<span><i class="key top"></i>{self.word("top")} <b>{top:.1f}%</b></span>'
            f"{key}</p>"
            f'<div class="strip" role="img" aria-label="{self.word("all")}">{slices}</div>'
            "</section>"
        )

    def _share(self, ticker: str) -> str:
        row = self.by_ticker.get(ticker)
        if row is None:
            return ""
        before, now = self._shares(row)
        if row.same or not before:
            return f'<span class="share"><b>{now}</b> {before}</span>'
        return f'<span class="share">{before} → <b>{now}</b></span>'

    def _shares(self, row: _Row) -> tuple[str, str]:
        """A row's share before, that it is new or that it is unchanged, and now, or that it
        was sold; nothing before when the date compares with none."""
        before = row.before or ""
        if row.same:
            before = f'<i class="same">{self.word("same")}</i>'
        elif before == NO_SHARE:
            before = self.word("new")
        if row.left:
            return before, self.word("left")
        return before, self.word("sold") if row in self.exits else row.now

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
        return f'<a class="filing" href="{html.escape(address, quote=True)}">{words}</a>{later}'

    def _risk(self, issue: Mapping[str, Any], fold: str) -> str:
        tickers, spans = issue["affected_entities"], self._cited(issue["cited_finding_handles"])
        lines = (self.review or {}).get("lines") or {}  # as the reviewer wrote each issue's
        short = lines.get(issue["issue_handle"]) or _first(str(issue["causal_channel"]))
        # One filing stands beside a risk: a later one, where the risk rests on any.
        spans.sort(key=lambda span: not self._came_later(span["span_handle"]))
        filings = list(dict.fromkeys(self._filing(span) for span in spans))
        return (
            f"<li{fold}><details><summary>"
            f'<span class="who">{", ".join(self.name(t) for t in tickers)}</span>'
            f"{self._share(tickers[0]) if tickers else ''}"
            f'<span class="why">{self.plain(str(short))}</span></summary>'
            f"<p>{self.plain(str(issue['causal_channel']))}</p>"
            f"<p><b>{self.word('next')}</b> {self.plain(str(issue['recommendation']))}</p>"
            f"</details>{filings[0] if filings else ''}</li>"
        )

    def _dispute(self, ticker: str, said: Sequence[_Objection], fold: str) -> str:
        """A disputed holding: its share, and who objects to it, why and how that was ruled: said
        once where every objection ended alike, else on each member's own line. `fold` marks one a
        window keeps behind its count."""
        row = self.by_ticker.get(ticker)
        held = "" if row is None else self._shares(row)[1]
        ruled = [
            f'<span class="ruled">{self.word(f"ruling.{o.ruling.lower()}")}</span>' for o in said
        ]
        alike = len(set(ruled)) == 1
        return (
            f'<li{fold}><details><summary><span class="who">{self.name(ticker)}</span>'
            f'{ruled[0] if alike else ""}<span class="share"><b>{held}</b></span>'
            + "".join(
                f'<span class="why one"><em>{self.word(f"member.{one.member}")}</em> '
                f"<i>{self.word(one.asks)}</i> {'' if alike else ruling + ' '}"
                f"{self.plain(one.why)}</span>"
                for one, ruling in zip(said, ruled, strict=True)
            )
            + "</summary>"
            + "".join(
                f"<p><b>{self.word(f'member.{one.member}')}</b> {'' if alike else ruling + ' '}"
                f"{' '.join(map(self.plain, one.about)) or self.word(one.asks)}</p>"
                for one, ruling in zip(said, ruled, strict=True)
            )
            + "</details></li>"
        )

    def _reason(self, alias: str, ticker: str, text: str) -> tuple[str, list[str]]:
        """Why a member objects to a holding, and their sentences on it: those naming it or the
        question on it alone, else those naming a question it is among and no other holding, else
        all when they name nothing at all.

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
        for sentence in (*near, *far) or about:
            if _objects(sentence) and self._gives_a_reason(sentence, ticker):
                return _LEAD_IN.sub("", sentence), about
        objected = {a for s in sentences if _objects(s) for a in _aliases(s)}
        points = [q for q in asked if q in objected] or (asked if len(asked) == 1 else [])
        why = " · ".join(self._point(self.reading.questions[q].kind) for q in points)
        if why or not any(self._gives_a_reason(s, ticker) for s in about):
            about = [why] if why else []
        return why, about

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
            watch = [
                self._risk(issue, ' class="over"' if at >= SHOWN else "")
                for at, issue in enumerate(self._watched())
            ]
            shown += self._column("watch", watch, len(watch))
        if self.outcome:  # an open committee has not said whether anyone disputes
            disputes = [
                self._dispute(
                    *one,
                    ' class="fold over"' if at >= SHOWN else ' class="fold"' if at >= FIRST else "",
                )
                for at, one in enumerate(self.disputes)
            ]
            shown += self._column("disputes", disputes, FIRST)
        return f'<div class="two answers">{shown}</div>' if shown else ""

    def _column(self, key: str, rows: Sequence[str], first: int) -> str:
        """A headed list of holdings and the count that opens the rest in place, by a checkbox
        since the page runs no script: past `SHOWN` on any window, past `first` on a narrow one."""
        box, more = "", ""
        name = "rest" if key == "disputes" else "rest-watch"
        for shown, mark in ((first, ""), (SHOWN, ' class="over"')):
            if len(rows) > shown:
                box = f'<input type="checkbox" id="{name}"{mark}>'
                count = self.word("more", count=len(rows) - shown)
                more += f'<label for="{name}"{mark}>{count}</label>'
        listed = "".join(rows) or f'<li class="none">{self.word("nothing")}</li>'
        return f"<section><h2>{self.word(key)}</h2>{box}<ul>{listed}</ul>{more}</section>"

    def _table(self, rows: Sequence[_Row], label: str) -> str:
        """Holdings by row: the company, its share as a bar, its share before and now."""
        dates = (self._compared(), self.word("day", date=self._date()[5:]))
        heads = "".join(f"<th scope=col>{date}</th>" for date in dates if date)
        return (
            f"<table><caption>{label}</caption><thead><tr><th scope=col>{self.word('company')}</th>"
            f"<th></th>{heads}</tr></thead>"
            f"<tbody>{''.join(self._line(row) for row in rows)}</tbody></table>"
        )

    def _compared(self) -> str:
        """The date the shares before are of, named for what it is; empty when none compares."""
        rows = (*self.positions.get("position_rows", ()), *self.positions.get("exit_rows", ()))
        if not self.reading.before or not rows:
            return ""
        session = str(rows[0]["change_reference"]["prior_session"])[5:]
        observed = self.positions.get("basis") == "OBSERVED_RESEARCH_ENTRY"
        return self.word("before_open" if observed else "last_close", date=session)

    def _line(self, row: _Row) -> str:
        """One holding: its share now, what was cut from it, and both in words."""
        held, cut = 100 * row.held / self.widest, 100 * max(0.0, row.was - row.held) / self.widest
        before, now = self._shares(row)
        note = self.word("no_price", date=row.since[5:]) if row.since else ""
        if row.left:
            note = self.word("left_book", date=row.left[5:])
        priced = f"<br><small>{note}</small>" if note else ""
        return (
            f"<tr><th scope=row>{self.name(row.ticker)}{priced}</th>"
            '<td class="bars">'
            f'<i class="{"still" if row.same else "now"}" style="width:{held:.1f}%"></i>'
            f'<i class="cut" style="width:{cut:.1f}%"></i></td>'
            + (f"<td>{before}</td>" if self.reading.before else "")
            + f"<td><b>{now}</b></td></tr>"
        )

    def _largest(self) -> str:
        moved = self._moved()
        changes = self._table(moved[:LARGEST], self.word("changes")) if moved else ""
        largest = self._table(self.held[:LARGEST], self.word("largest"))
        return f'<div class="two">{largest}{changes}</div>'

    def _moved(self) -> list[_Row]:
        """The holdings whose share changed, the largest change first."""
        return sorted(
            (row for row in self.by_ticker.values() if abs(row.change) >= CHANGED),
            key=lambda row: (-abs(row.change), row.ticker),
        )

    def _brief(self) -> str:
        """What the tables and the coverage say first, in a line each: a narrow window shows it
        on its first screen, after the disputes, where the tables themselves do not fit."""
        lines = [("largest", row) for row in self.held[:1]]
        lines += [("changes", row) for row in self._moved()[:1]]
        read = " · ".join(f"{self.word(key)} <b>{share:g}%</b>" for key, share in self._covered())
        return (
            '<ul class="brief">'
            + "".join(
                f"<li>{self.word(key)} <span>{self.name(row.ticker)} {self._share(row.ticker)}"
                "</span></li>"
                for key, row in lines
            )
            + (f"<li>{self.word('review')} <span>{read}</span></li>" if read else "")
            + "</ul>"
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
        parts = self._covered()
        if not parts:
            return ""
        return (
            f'<section class="cover"><b>{self.word("review")}</b><div>'
            + "".join(f'<i class="{key}" style="flex:{share:.3f}"></i>' for key, share in parts)
            + "</div><p>"
            + "".join(
                f'<span><i class="key {key}"></i>{self.word(key)} '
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
        return (
            f'<section class="companies"><h2>{self.word("companies")}</h2>'
            f'<div class="cards">{cards}</div>'
            f'<div class="rest">{rest}</div></section>'
        )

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

    def _data(self) -> str:
        """What the Host's rule decided about the data: its words, once, with the names."""
        decided: dict[str, list[str]] = {}
        for row in (self.snapshot.get("data_decisions") or {}).get("decided") or ():
            decided.setdefault(str(row["caveat"]), []).append(str(row["symbol"]))
        return "".join(
            f"<p>{html.escape(self._said(caveat))} <b>{html.escape(self._names(names))}</b></p>"
            for caveat, names in decided.items()
        )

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
            f'<!doctype html><html lang="{language}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{self.word('title', date=self._date())}</title>"
            f"<style>{_STYLE}</style></head><body><main>"
            + self._head()
            + self._strip()
            + self._answers()
            + self._brief()
            + self._largest()
            + self._coverage()
            + self._everything()
            + self._findings()
            + f"<footer>{self._data()}<p>{self.word('claim')}</p></footer></main>"
            f'<details class="record"><summary>{self.word("record")}</summary>'
            f'<div lang="en">{_body(record)}</div></details>'
            "</body></html>"
        )


def _citations(finding: Mapping[str, Any]) -> tuple[str, ...]:
    """Every passage a finding cites, for what it says and against it."""
    against = finding.get("contradicting_span_handles", ())
    return (*finding["supporting_span_handles"], *against)


def _market_time(value: object) -> datetime | None:
    """A recorded time by the market's clock; None when none is recorded."""
    return datetime.fromisoformat(str(value)).astimezone(MARKET) if value else None


def _body(document: str) -> str:
    """A whole document's content: all it says, without its head or its own page frame."""
    return re.sub(r"(</?)main\b", r"\1div", _FRAME.sub("", document))


def _sentences(text: str) -> list[str]:
    """A text's sentences; a full stop inside a number or an abbreviation ends none."""
    parts = re.split(
        r"(?<=[.!?\u3002\uff01\uff1f])(?<!\b[A-Z]\.)(?<!Inc\.)(?<!Corp\.)(?<!Co\.)\s+", text.strip()
    )
    return [part for part in parts if part] or [text]


def _aliases(sentence: str) -> set[str]:
    """The holdings and questions a sentence names."""
    return set(re.findall(r"\b[HT]\d+\b", sentence))


def _objects(sentence: str) -> bool:
    """Whether a sentence can be an objection's: it holds that stance, or none."""
    stances = re.findall(r"\b(?:SUPPORT|OBJECT|RESERVE)\b", sentence)
    return not stances or "OBJECT" in stances


def _first(text: str) -> str:
    return _sentences(text)[0]


def _without_facts(text: str) -> str:
    """The text without a fact's alias and the words the floor set beside it, however nested."""
    out, at = [], 0
    for found in re.finditer(r"\bS\d+ \(", text):
        if found.start() < at:
            continue
        depth, end = 1, found.end()
        while end < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            end += 1
        out.append(text[at : found.start()] + "the record")
        at = end
    text = re.sub(r"\bS\d+\b", "the record", "".join(out) + text[at:])
    text = re.sub(r"the record(?:,? (?:and )?the record)+", "the records", text)
    return re.sub(r" ?\(the records?\)", "", text)


_STYLE: Final = """
:root{color-scheme:light dark;--paper:#fff;--surface:#f5f7fb;--ink:#171f34;--body:#38435a;
--muted:#637089;--line:#e1e6ef;--rule:#edf0f6;--accent:#3655c9;--fill:#4f6fe5;--strip:#cbd6ee;
--cut:#d5def7;--good:#087767;--bad:#a94a34;--amber:#98560b;--warn:#db8a19;--wash:#fff4de;
--goodwash:#e1f5ef;--badwash:#fbeae5}@media screen and (prefers-color-scheme:dark){:root{
--paper:#141821;--surface:#1a1f2b;--ink:#eef2fc;--body:#c8d1e3;--muted:#a3afc6;--line:#303947;
--rule:#272f3f;--accent:#a0b9ff;--fill:#829eff;--strip:#425374;--cut:#34415f;--good:#6fd7ba;
--bad:#f2a18f;--amber:#efbc70;--warn:#efad46;--wash:#3a2c1e;--goodwash:#193a35;--badwash:#40271f}}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);
font:14px/1.55 Geist,"Segoe UI","PingFang SC","Microsoft YaHei UI","Microsoft YaHei",Arial,
sans-serif;font-variant-numeric:tabular-nums}main{max-width:1120px;margin:0 auto;
padding:18px 28px 40px}h1,h2,h3,p,ul{margin:0;padding:0}ul{list-style:none}b,h1,h2,h3,th{
font-weight:600}small{color:var(--muted);font-weight:400;font-size:12px}a{color:var(--accent)}
header{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.review-notice{flex-basis:100%;margin:0}h1{font-size:26px;line-height:1.3;
display:flex;align-items:center;gap:12px}h2{font-size:16px;margin-bottom:4px}time{margin-left:auto;
color:var(--muted)}.mark{width:14px;height:14px;border-radius:50%;background:var(--good)}.mark.bad{
background:var(--bad)}.mark.warn{background:var(--warn)}.tag{display:inline-block;font-size:12px;
font-weight:550;font-style:normal;padding:2px 8px;border-radius:6px;background:var(--surface);
color:var(--body)}.tag.late,.tag.mixed{background:var(--wash);color:var(--amber)}.tag.hurts{
background:var(--badwash);color:var(--bad)}.tag.helps{background:var(--goodwash);color:var(--good)}
.book{margin-top:14px}.book p,.cover p{display:flex;gap:6px 20px;flex-wrap:wrap;color:var(--muted);
font-size:13px}.book p>b{font-size:16px;color:var(--ink);margin-right:auto}.book span b,
.cover span b{color:var(--ink)}.key{display:inline-block;width:9px;height:9px;border-radius:2px;
margin-right:7px;background:var(--strip)}.strip{display:flex;height:40px;margin-top:6px;
border-radius:6px;overflow:hidden}.strip i{background:var(--strip);
box-shadow:inset -1px 0 var(--paper)}.strip .top,.key.top,.checked{background:var(--fill)}
.strip .pin,.key.pin{background:var(--warn)}.two{display:grid;grid-template-columns:repeat(2,
minmax(0,1fr));gap:6px 48px;margin-top:16px}.answers li{border-top:1px solid var(--rule);
padding:6px 0}.answers h2{display:flex;gap:10px;align-items:center}summary{cursor:pointer;
list-style:none}summary::-webkit-details-marker{display:none}summary:focus-visible,a:focus-visible{
outline:2px solid var(--fill);outline-offset:2px;border-radius:4px}.answers summary{display:flex;
flex-wrap:wrap;gap:0 10px}.who{min-width:0}.ruled{flex:1;min-width:0;color:var(--muted);
font-size:13px}.share{margin-left:auto}.brief,.answers input,.answers label{display:none}
.answers input{position:absolute;opacity:0}.answers label{padding:3px 0;color:var(--accent);
border-top:1px solid var(--rule);font-size:13px;cursor:pointer}
.answers input:focus-visible~label{outline:2px solid var(--fill)}.share{
color:var(--muted);white-space:nowrap}.share b{color:var(--ink)}.why{flex-basis:100%;
color:var(--body);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;
overflow:hidden}.answers .why i{font-style:normal;color:var(--amber)}.answers em{font-style:normal;
color:var(--amber);font-weight:600}.why.one{-webkit-line-clamp:1}.answers details[open] .why{
display:none}.answers p{margin-top:8px;color:var(--body)}.filing{font-size:13px;color:var(--muted)}
a.filing{color:var(--accent)}.none{color:var(--muted)}table{border-collapse:collapse;width:100%}
caption{text-align:left;font-size:16px;font-weight:600;padding-bottom:2px}th,td{padding:1px 0;
text-align:right;border-bottom:1px solid var(--rule);white-space:nowrap;font-weight:400}thead th{
color:var(--muted);font-size:12px;padding:0}th:first-child{text-align:left;white-space:normal}td{
color:var(--muted)}th+th+th,td+td{padding-left:16px}.same{font-style:normal}td b{color:var(--ink)}
td.bars{width:16%;padding:0 0 0 12px;white-space:nowrap;text-align:left;font-size:0}.bars i{
display:inline-block;height:7px;background:var(--fill)}.bars .cut{background:var(--cut)}
.bars .still{background:var(--strip)}.cover{margin-top:14px}.cover div{display:flex;gap:3px;
height:7px;margin:6px 0;border-radius:4px;overflow:hidden}.cover .no_filing{
background:var(--strip)}.cover .unread{background:var(--warn)}.all,.companies{margin-top:44px}
.all table+table{margin-top:28px}.companies h2{font-size:20px}.cards{display:grid;
grid-template-columns:repeat(2,minmax(0,1fr));gap:0 48px;align-items:start}article{padding:16px 0;
border-top:1px solid var(--line);break-inside:avoid-page}h3{font-size:15px}article li{
margin-top:8px;color:var(--body)}article details{margin-top:4px}article summary,.record>summary{
color:var(--accent)}blockquote{margin:8px 0;padding:10px 14px;background:var(--surface);
border-radius:8px;white-space:pre-line;overflow-wrap:anywhere;font-size:13px}.rest p{
margin-top:12px;color:var(--body)}footer{margin-top:36px;color:var(--muted)}.record{
max-width:1120px;margin:0 auto;padding:16px 28px 60px;border-top:1px solid var(--line);
overflow-wrap:anywhere}.record table{display:block;overflow-x:auto}.record pre{
white-space:pre-wrap}@media screen{.answers .over{display:block}.answers li.over{display:none}
.answers input:checked~ul .over{display:list-item}.answers input:checked~label{display:none}}
@media screen and (max-width:960px){.fold{display:none}#rest,#rest~label{display:block}
#rest~label.over,#rest:checked~label{display:none}#rest:checked~ul .fold{display:list-item}
.brief{display:block;margin-top:8px;font-size:13px;
color:var(--muted)}.brief li{display:flex;gap:10px;justify-content:space-between}.brief b{
color:var(--ink)}}@media screen and (max-width:760px){body{line-height:1.45}main{
padding:10px 16px 32px}.two,.cards{grid-template-columns:minmax(0,1fr)}header{gap:4px 10px}h1{
font-size:20px;gap:8px}time{margin-left:0;font-size:13px}.book{margin-top:8px}.strip{height:26px;
margin-top:4px}.two{margin-top:8px}.answers h2{font-size:15px;margin:0}.answers li{padding:3px 0}
.answers .why{-webkit-line-clamp:1}}@media print{:root{color-scheme:light}main{padding:0;
max-width:none}.why,.why.one{-webkit-line-clamp:none}.strip i,.bars i,.key,.cover i,.tag,.mark{
print-color-adjust:exact;-webkit-print-color-adjust:exact}tr,li{break-inside:avoid}}
"""
