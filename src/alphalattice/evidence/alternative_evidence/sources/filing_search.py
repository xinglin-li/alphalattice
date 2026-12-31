"""Which companies' filings say something: the SEC's own full-text search, read for a list.

The search finds words, not meanings, over every electronic filing since 2001. Its address stands
behind the SEC's search page and is documented for no program, so its answer is read strictly: one
in another form is refused by name (`sec_search_form_changed`) and never kept. A review asks it
one thing, which of its companies filed since their filing indexes were last read (`filed_since`);
where it has no answer the review reads every index, so no review depends on it.

It is asked of a whole list of companies at once: which filings hold a phrase (`read_page`), which
of the companies found had said it before (`first_since`) or had filed nothing to say it in, and
which of the others filed anything at all. All but the first need only one filing a company, so
each asks again without the companies already answered (`_Roll`) and turns a page only where
nothing on it counted.
"""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping
from datetime import UTC, date, datetime, timedelta
from html.parser import HTMLParser
from itertools import chain, islice
from typing import Final, Literal
from urllib.parse import quote
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import Field

from alphalattice.capabilities.domain_contracts.spans import span

from ..contracts import AlternativeEvidenceContract, seal_contract
from .contracts import SecFilingSelectionDeferral, SecFilingSelectionPlan
from .issuer_numbers import numbers, since
from .sec_edgar import SecOfficialResponse

SEARCH_ADDRESS: Final = "https://efts.sec.gov/LATEST/search-index"
PAGE: Final = 100
"""The documents one page of the search holds; the SEC sets it."""
MAXIMUM_PAGES: Final = 10
"""The most pages turned of one result, the last the address admits: 1,000 documents, the nearest
to the phrase first."""
MAXIMUM_ROLL_ROUNDS: Final = 30
"""The most times one roll asks again; the companies it did not settle are named."""
MAXIMUM_COMPANIES: Final = 520
"""The most companies one question names: the S&P 500's share lines, in one address."""
MAXIMUM_FILINGS: Final = 200
"""The most filings one search answers, the newest; how many more it found is said."""
SEARCH_PAGE_BYTES: Final = 2_000_000
HEADER_BYTES: Final = 1_000_000
FIRST_YEAR: Final = date(2001, 1, 1)
"""The first day the search covers."""

MATERIAL_FORMS: Final = ("10-K", "10-Q", "8-K", "NT 10-K", "NT 10-Q")
"""The forms a filing plan selects from (`SecMaterialForm`), each with its amendments."""
STANDING_DAYS: Final = 7
"""The oldest index read a plan stands on, in days: five trading days, or fewer over a holiday."""

_MARKET: Final = ZoneInfo("America/New_York")
_CHANGED: Final = "alternative_evidence.sec_search_form_changed"
_ACCESSION: Final = re.compile(r"\d{10}-\d{2}-\d{6}")
_DOCUMENT: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_ACCEPTED: Final = re.compile(rb"<ACCEPTANCE-DATETIME>(\d{14})")

_PHRASE: Final = re.compile(r'(?=.{3,120}$)[^\s"\\*?<>]+(?: [^\s"\\*?<>]+)*')
"""Words with one space between them, and no mark the search reads as an operator."""
_FILER: Final = re.compile(r"(.+?)\s*(?:\([^()]*\)\s*)?\(CIK (\d{10})\)\s*")
"""A filer as the search shows it: its name, its tickers where it has any, and its CIK."""
_SENTENCE_END: Final = re.compile(
    r"(?<!\b[A-Za-z])(?<!\bCo)(?<!\bCorp)(?<!\bInc)(?<!\bLtd)(?<!\bNo)"
    r"[.?!][\"')\u2019\u201d]* (?=\W?[A-Z0-9])| (?=[\u2022\u25aa\u25cf])"
)
"""Where one sentence ends and the next begins; the stop of an initial or of `Inc.` ends none, and
each point of a list begins one."""

Read = Callable[[str, int], SecOfficialResponse]
"""The admitted official client's one bounded read: an address and the most bytes it may take."""


class FilingQuestion(AlternativeEvidenceContract):
    """What a person's sentence asks of the filings, as an agent words it."""

    phrases: tuple[str, ...] = Field(min_length=1, max_length=8)
    """The exact words a filing would use; a filing that holds any of them is found."""
    forms: tuple[Literal["10-K", "10-Q", "8-K"], ...] = Field(
        default=("10-K", "10-Q"), min_length=1, max_length=3
    )
    """The forms searched, each with its amendments."""
    filed_from: date
    filed_to: date
    first_since: date | None = None
    """For "the first time": a company whose filings held a phrase from this day until
    `filed_from` is left out."""
    press_releases: bool = False
    """Whether the exhibits of an 8-K, its press releases among them, count."""

    def model_post_init(self, _context: object, /) -> None:
        """Refuse a phrase the search would read as an operator, and a span it cannot hold."""
        since = self.first_since or self.filed_from
        if not (
            all(_PHRASE.fullmatch(phrase) for phrase in self.phrases)
            and len({phrase.casefold() for phrase in self.phrases}) == len(self.phrases)
            and len(set(self.forms)) == len(self.forms)
            and FIRST_YEAR <= since <= self.filed_from <= self.filed_to
            and self.first_since != self.filed_from
        ):
            raise ValueError("alternative_evidence.sec_search_question_invalid")

    def counts(self, document: FiledDocument) -> bool:
        """Whether a document may answer, in the span asked or before it: an 8-K's exhibit only
        where the question wants press releases."""
        exhibit = document.form.startswith("8-K") and document.kind.startswith("EX-")
        return self.press_releases or not exhibit


class FiledDocument(AlternativeEvidenceContract):
    """One document of a filing that holds a phrase, as the search names it."""

    accession: str
    name: str
    kind: str
    """The form for the filing's own text (`10-Q`), the exhibit's number for another (`EX-99.1`)."""
    form: str
    filed_on: date
    filers: dict[str, str]
    """The filing's filers by CIK, each with its name; a joint filing has several."""


Held = dict[str, tuple[FiledDocument, tuple[str, ...]]]
"""A filing's documents by name, each with the phrases it holds."""


class _Pages(AlternativeEvidenceContract):
    """One phrase's result as far as it was read."""

    total: int
    at_least: bool
    """Whether the search counted no further than its own limit."""
    read: int
    documents: tuple[FiledDocument, ...]

    @property
    def done(self) -> bool:
        return self.read >= min(self.total, MAXIMUM_PAGES * PAGE)


class _Roll(AlternativeEvidenceContract):
    """Which of some companies have a filing that answers, one filing each."""

    answered: dict[str, FiledDocument] = Field(default_factory=dict)
    left: tuple[str, ...]
    start: int = 0
    """The documents already read of the answer for the companies left: none of them counted."""
    rounds: int = 0
    exhausted: bool = False
    """The companies left have none: the last answer held everything there was."""

    @property
    def done(self) -> bool:
        turned = self.start >= MAXIMUM_PAGES * PAGE
        return self.exhausted or not self.left or turned or self.rounds >= MAXIMUM_ROLL_ROUNDS


class FilingSearch(AlternativeEvidenceContract):
    """One question asked of one list of companies, with every page read for it so far."""

    search_id: UUID
    question: FilingQuestion
    companies: dict[str, tuple[str, ...]]
    """The list's companies by the CIK each has now, with its tickers; share classes are one
    company, and what it filed under an earlier number is its own."""
    unnamed: tuple[str, ...] = ()
    """The list's tickers the SEC's registry gives no CIK."""
    asked_at: datetime
    pages: dict[str, _Pages] = Field(default_factory=dict)
    before: dict[str, _Roll] = Field(default_factory=dict)
    earlier: _Roll | None = None
    """Of the companies that had not said it before, which filed anything before."""
    filed: _Roll | None = None
    accepted: dict[str, datetime] = Field(default_factory=dict)
    opened: dict[str, str] = Field(default_factory=dict)
    """The filings opened, each with the digest of the words read of it."""
    quoted: dict[str, str] = Field(default_factory=dict)
    """The filings whose sentence was found in them, each with that sentence."""

    @property
    def documents(self) -> dict[str, Held]:
        """Each filing found, by accession. Every page of every phrase is joined, so a filing two
        phrases found is one."""
        found: dict[str, Held] = {}
        for phrase in self.question.phrases:
            for document in self.pages[phrase].documents if phrase in self.pages else ():
                if not self.question.counts(document):
                    continue
                held = found.setdefault(document.accession, {})
                _, phrases = held.get(document.name, (document, ()))
                held[document.name] = (document, (*phrases, phrase))
        return found

    def filer(self, ciks: Iterable[str]) -> str:
        """The one of a filing's filers that is on the list, by the number it filed under."""
        return next(cik for cik in ciks if not self.companies.keys().isdisjoint(since(cik)))

    def company(self, ciks: Iterable[str]) -> str:
        """The company on the list that filed a filing, by the number it has now."""
        return next(cik for cik in since(self.filer(ciks)) if cik in self.companies)

    @property
    def said_before(self) -> dict[str, FiledDocument]:
        """The companies whose earlier filings held a phrase, each with one that did."""
        return {cik: one for roll in self.before.values() for cik, one in roll.answered.items()}

    @property
    def unsettled(self) -> frozenset[str]:
        """The companies whose earlier filings were not all asked about."""
        return frozenset(
            cik
            for roll in self.before.values()
            if not roll.exhausted
            for cik in roll.left
            if cik not in self.said_before
        )

    @property
    def filings(self) -> dict[str, Held]:
        """The filings that answer this search, the newest first."""
        out = self.unsettled
        if self.question.first_since is not None:
            out |= self.said_before.keys()
        documents = self.documents
        rows = [
            (one.filed_on, accession)
            for accession, held in documents.items()
            for one, _ in islice(held.values(), 1)
            if self.company(one.filers) not in out
        ]
        return {accession: documents[accession] for _, accession in sorted(rows, reverse=True)}

    @property
    def done(self) -> bool:
        """Whether every read this question needs is made."""
        return _next(self) is None and not _undated(self)


def answered(filings: Mapping[str, Held]) -> dict[str, Held]:
    """The filings one search answers with, dates, opens and quotes: the newest."""
    return dict(islice(filings.items(), MAXIMUM_FILINGS))


def address(
    forms: Iterable[str],
    ciks: Iterable[str],
    phrase: str | None,
    *,
    first: date,
    last: date,
    start: int = 0,
) -> str:
    """The one form of address the search is asked at; `sec_edgar` admits no other."""
    said = "" if phrase is None else f"q={quote(f'"{phrase}"', safe='')}&"
    return (
        f"{SEARCH_ADDRESS}?{said}dateRange=custom&startdt={first}&enddt={last}"
        f"&forms={quote(','.join(forms), safe=',')}&ciks={','.join(ciks)}"
        + (f"&from={start}" if start else "")
    )


def read_page(
    content: bytes, *, forms: tuple[str, ...], ciks: frozenset[str], first: date, last: date
) -> tuple[int, bool, tuple[FiledDocument, ...]]:
    """The documents one page names, with the search's own count.

    Every document must be what was asked for: another company's, form's or day's says the address
    no longer means what it did, and the page is refused whole.
    """
    try:
        body = json.loads(content)
        if body["timed_out"] is not False or body["_shards"]["failed"]:
            raise ValueError("alternative_evidence.sec_search_incomplete")
        total, relation = body["hits"]["total"]["value"], body["hits"]["total"]["relation"]
        if type(total) is not int or total < 0 or relation not in {"eq", "gte"}:
            raise ValueError(_CHANGED)
        documents = tuple(_document(hit) for hit in body["hits"]["hits"])
    except (KeyError, TypeError, AttributeError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(_CHANGED) from error
    for one in documents:
        if (
            ciks.isdisjoint(one.filers)
            or one.form.removesuffix("/A") not in forms
            or not first <= one.filed_on <= last
        ):
            raise ValueError(_CHANGED)
    if len(documents) > PAGE or (total and not documents):
        raise ValueError(_CHANGED)
    return total, relation == "gte", documents


def filed_since(
    read: Read, ciks: Collection[str], *, after: datetime, until: datetime
) -> dict[str, frozenset[str]]:
    """Each company's filings of `MATERIAL_FORMS` from the day before `after`, by the CIK it has
    now: what it filed under an earlier one is its own.

    The day before, so a filing the search was late to show is named by the next question. The
    days after `until` are asked too: a filing accepted in the evening is dated the next business
    day. An answer cut short is refused: a company it does not name must have filed nothing.
    """
    first = after.astimezone(_MARKET).date() - timedelta(days=1)
    last = until.astimezone(_MARKET).date() + timedelta(days=5)
    found: defaultdict[str, set[str]] = defaultdict(set)
    asked = sorted(ciks)
    for at in range(0, len(asked), MAXIMUM_COMPANIES):
        companies = frozenset(asked[at : at + MAXIMUM_COMPANIES])
        numbered = _asked(sorted(companies))
        seen: set[tuple[str, str]] = set()
        for start in range(0, MAXIMUM_PAGES * PAGE, PAGE):
            url = address(MATERIAL_FORMS, numbered, None, first=first, last=last, start=start)
            with span("network", "sec_filed_since"):
                content = read(url, SEARCH_PAGE_BYTES).content
            total, at_least, documents = read_page(
                content,
                forms=MATERIAL_FORMS,
                ciks=frozenset(numbered),
                first=first,
                last=last,
            )
            if at_least:  # more match than it counts
                raise ValueError("alternative_evidence.sec_search_incomplete")
            seen.update((one.accession, one.name) for one in documents)
            for one in documents:
                for cik in companies.intersection(chain.from_iterable(map(since, one.filers))):
                    found[cik].add(one.accession)
            if start + PAGE >= total:
                break
        if len(seen) != total:
            raise ValueError("alternative_evidence.sec_search_incomplete")
    return {cik: frozenset(accessions) for cik, accessions in found.items()}


def standing_plan(
    plan: SecFilingSelectionPlan,
    *,
    evidence_as_of: datetime,
    filed: frozenset[str],
    read_earlier: frozenset[str],
) -> SecFilingSelectionPlan | None:
    """The plan a company's index gives at a later cutoff when it filed nothing since `plan`: the
    same filings, less those the window left behind and those read since. None where only the
    index can say: a filing `plan` does not name, or one it left for its capacity that may move
    up, since a filing selected before it was read or left the window. What was read since stands
    first among the deferred."""
    start = evidence_as_of - timedelta(days=plan.event_window_days)
    named = {value.accession for value in plan.events} | {one.accession for one in plan.deferred}
    events = [value for value in plan.events if value.accepted_at >= start]
    deferred = [value for value in plan.deferred if value.accepted_at >= start]
    selected = tuple(value for value in events if value.accession not in read_earlier)
    waiting = {one.accession for one in plan.deferred if one.reason == "BEYOND_CAPACITY"}
    unread = {one.accession for one in deferred if one.accession not in read_earlier}
    if not filed <= named or unread != waiting or (waiting and selected != plan.events):
        return None
    passed = [
        SecFilingSelectionDeferral(
            accession=value.accession,
            form=value.form,
            accepted_at=value.accepted_at,
            reason="READ_EARLIER",
        )
        for value in events
        if value.accession in read_earlier
    ]
    held = dict(plan) | {
        "evidence_as_of": evidence_as_of,
        "events": selected,
        "deferred": (*passed, *deferred),
        "outside_window_event_count": plan.discovered_count - len(events) - len(deferred),
    }
    del held["plan_hash"]
    return seal_contract(SecFilingSelectionPlan, "plan_hash", **held)


def _document(hit: Mapping[str, object]) -> FiledDocument:
    source = hit["_source"]
    accession, _, name = str(hit["_id"]).partition(":")
    if not isinstance(source, Mapping) or source["adsh"] != accession:
        raise ValueError(_CHANGED)
    shown = (_FILER.fullmatch(str(filer)) for filer in source["display_names"])
    filers = {filer[2]: filer[1] for filer in shown if filer is not None}
    if (
        _ACCESSION.fullmatch(accession) is None
        or _DOCUMENT.fullmatch(name) is None
        or not filers
        or filers.keys() != set(source["ciks"])
    ):
        raise ValueError(_CHANGED)
    try:
        filed_on = date.fromisoformat(str(source["file_date"]))
    except ValueError as error:
        raise ValueError(_CHANGED) from error
    return FiledDocument(
        accession=accession,
        name=name,
        kind=str(source["file_type"]),
        form=str(source["form"]),
        filed_on=filed_on,
        filers=filers,
    )


def accepted_at(content: bytes, accession: str) -> datetime:
    """When the SEC accepted a filing, from the filing's own header; the header's clock is the
    SEC's, in New York."""
    found = _ACCEPTED.search(content)
    if found is None or accession.encode() not in content:
        raise ValueError("alternative_evidence.sec_header_invalid")
    stamped = datetime.strptime(found[1].decode(), "%Y%m%d%H%M%S")
    return stamped.replace(tzinfo=_MARKET).astimezone(UTC)


def archive(cik: str, accession: str, name: str) -> str:
    """A filing's document at the SEC."""
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{name}"


Step = Callable[[Read], FilingSearch]


def _next(search: FilingSearch) -> Step | None:
    """The one read this search needs next to know its filings: every page of each phrase, then
    who had said it before and who else filed anything."""
    question = search.question
    for phrase in question.phrases:
        pages = search.pages.get(phrase)
        if search.companies and (pages is None or not pages.done):
            return lambda read: _turn(search, phrase, read)
    kept = search.documents.values()
    found = {search.company(one.filers) for held in kept for one, _ in held.values()}
    if question.first_since is not None:
        last = question.filed_from - timedelta(days=1)
        for phrase in question.phrases:
            said = frozenset(search.said_before)
            roll = search.before.get(phrase) or _Roll(left=tuple(sorted(found - said)))
            if not roll.done:
                since = question.first_since
                return lambda read: search.model_copy(
                    update={
                        "before": {
                            **search.before,
                            phrase: _ask(question, roll, phrase, since, last, read),
                        }
                    }
                )
        silent = found - search.said_before.keys() - search.unsettled
        earlier = search.earlier or _Roll(left=tuple(sorted(silent)))
        if not earlier.done:
            since = question.first_since
            return lambda read: search.model_copy(
                update={"earlier": _ask(question, earlier, None, since, last, read)}
            )
    filed = search.filed or _Roll(left=tuple(sorted(search.companies.keys() - found)))
    if not filed.done:
        first, last = question.filed_from, question.filed_to
        return lambda read: search.model_copy(
            update={"filed": _ask(question, filed, None, first, last, read)}
        )
    return None


def _undated(search: FilingSearch) -> dict[str, Held]:
    """The filings answered with whose moment accepted is still to be read."""
    filings = answered(search.filings)
    return {one: held for one, held in filings.items() if one not in search.accepted}


def _turn(search: FilingSearch, phrase: str, read: Read) -> FilingSearch:
    question, pages = search.question, search.pages.get(phrase)
    start = 0 if pages is None else pages.read
    first, last = question.filed_from, question.filed_to
    asked = _asked(search.companies)
    url = address(question.forms, asked, phrase, first=first, last=last, start=start)
    total, at_least, documents = read_page(
        read(url, SEARCH_PAGE_BYTES).content,
        forms=question.forms,
        ciks=frozenset(asked),
        first=first,
        last=last,
    )
    kept = _Pages(
        total=total,
        at_least=at_least,
        read=start + PAGE,
        documents=(*(() if pages is None else pages.documents), *documents),
    )
    read_on: FilingSearch = search.model_copy(update={"pages": {**search.pages, phrase: kept}})
    return read_on


def _asked(companies: Iterable[str]) -> list[str]:
    """Every number the companies file or have filed under."""
    return [cik for company in companies for cik in numbers(company)]


def _ask(
    question: FilingQuestion, roll: _Roll, phrase: str | None, first: date, last: date, read: Read
) -> _Roll:
    """Ask a roll's next page. With no phrase any document shows that its company filed."""
    asked = _asked(roll.left)
    url = address(question.forms, asked, phrase, first=first, last=last, start=roll.start)
    left = frozenset(roll.left)
    total, _, documents = read_page(
        read(url, SEARCH_PAGE_BYTES).content,
        forms=question.forms,
        ciks=frozenset(asked),
        first=first,
        last=last,
    )
    counted = (one for one in documents if phrase is None or question.counts(one))
    settled = {
        cik: one for one in counted for filer in one.filers for cik in since(filer) if cik in left
    }
    return _Roll(
        answered={**roll.answered, **settled},
        left=tuple(cik for cik in roll.left if cik not in settled),
        start=0 if settled else roll.start + PAGE,
        rounds=roll.rounds + 1,
        exhausted=total <= roll.start + len(documents),
    )


def _accept(search: FilingSearch, accession: str, held: Held, read: Read) -> FilingSearch:
    document = next(iter(held.values()))[0]
    url = archive(search.filer(document.filers), accession, f"{accession}-index-headers.html")
    when = accepted_at(read(url, HEADER_BYTES).content, accession)
    dated = {**search.accepted, accession: when}
    accepted: FilingSearch = search.model_copy(update={"accepted": dated})
    return accepted


def advance(
    search: FilingSearch,
    read: Read,
    *,
    keep: Callable[[FilingSearch], None],
    stop: Callable[[], bool],
) -> FilingSearch:
    """Make this search's reads until it is done or `stop` says so.

    Each answer read is kept before the next is asked for, so a search stopped anywhere goes on
    from there; one that is refused raises its name and is not kept.
    """
    while (step := _next(search)) is not None:
        if stop():
            return search
        search = step(read)
        keep(search)
    for accession, held in _undated(search).items():  # no header changes which these are
        if stop():
            return search
        search = _accept(search, accession, held, read)
        keep(search)
    return search


class _Words(HTMLParser):
    """A filing's shown words, in order; its styles, scripts and hidden tagging left out."""

    _HIDDEN: Final = frozenset({"head", "ix:header", "script", "style"})
    _INLINE: Final = frozenset(
        {"a", "b", "em", "font", "i", "small", "span", "strong", "sub", "sup", "u"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        self.hidden += tag in self._HIDDEN
        self._part(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        self._part(tag)

    def handle_endtag(self, tag: str) -> None:
        self.hidden = max(self.hidden - (tag in self._HIDDEN), 0)
        self._part(tag)

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)

    def _part(self, tag: str) -> None:
        if tag not in self._INLINE and not tag.startswith("ix:"):
            self.parts.append("\n")


def filing_text(content: bytes, *, html: bool) -> str:
    """A filing's words as its page shows them, a line for each block; nothing is reworded."""
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")
    if html:
        words = _Words()
        words.feed(text)
        words.close()
        text = "".join(words.parts)
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line) + "\n"


def holds(text: str, sentence: str) -> bool:
    """Whether a text holds a sentence letter for letter, white space aside."""
    said = "".join(sentence.split())
    return bool(said) and said in "".join(text.split())


def sentences(text: str, phrases: Iterable[str], *, limit: int) -> tuple[str, ...]:
    """The sentences of a filing that hold a phrase, each once, in its order and its own letters."""
    plain = " ".join(text.split())
    starts = [0, *(end.end() for end in _SENTENCE_END.finditer(plain)), len(plain)]
    found = {
        bisect_right(starts, match.start())
        for phrase in phrases
        for match in re.finditer(re.escape(phrase), plain, re.IGNORECASE)
    }
    said = dict.fromkeys(plain[starts[at - 1] : starts[at]].strip() for at in sorted(found))
    return tuple(islice(said, limit))


__all__ = [
    "MATERIAL_FORMS",
    "MAXIMUM_COMPANIES",
    "MAXIMUM_FILINGS",
    "SEARCH_ADDRESS",
    "STANDING_DAYS",
    "FiledDocument",
    "FilingQuestion",
    "FilingSearch",
    "Held",
    "accepted_at",
    "address",
    "advance",
    "answered",
    "archive",
    "filed_since",
    "filing_text",
    "holds",
    "read_page",
    "sentences",
    "standing_plan",
]
