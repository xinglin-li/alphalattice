"""The filing-search operations: a question asked of a list's filings, and the sentences that
answer it.

An agent words the question; the SEC's own search finds the filings that hold its phrases; the
agent opens those it judges worth reading and names the sentence each company stands on, which is
kept only when the filing holds it letter for letter. One file a search keeps what was read, so a
stopped one goes on from there. The Host keeps each opened filing's words as it read them, under
their digest; the file an agent reads is a copy, and no sentence is checked against it.

Asked of one company by its name, a search finds, opens and quotes in one call and keeps nothing:
the question is the yes to that company's filings, a few of them, for that answer alone.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import time
from collections.abc import Callable, Mapping
from contextlib import closing, suppress
from datetime import date, datetime, timedelta
from functools import partial
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from alphalattice.control.product_host.composition.data_question import (
    READS_ONLY,
    Filer,
    FilesOfAQuestion,
    reads_only,
)
from alphalattice.control.product_host.composition.plain_refusals import refused
from alphalattice.control.workspace_runtime.verified_facts import write_sealed_file
from alphalattice.evidence.alternative_evidence.contracts import (
    DEFAULT_SOURCE_DOCUMENT_BYTES,
    SecIssuerRegistrySnapshot,
)
from alphalattice.evidence.alternative_evidence.sources import filing_search as sec
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import (
    SecEdgarSource,
    SecOfficialResponse,
)
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.kernel.identity import FileDigestTrust

if TYPE_CHECKING:
    from .operation_route_families import WorkspaceOperationCall
    from .portfolio_research_operations import PortfolioResearchOperations

MAXIMUM_OPENED: Final = 25
"""The most filings one search opens."""
_SLICE_SECONDS: Final = 20.0
"""How long one call reads before it answers; a longer search goes on when asked again."""
_STUMBLES: Final = 2
"""The unanswered reads one call asks again before it refuses."""
_KEPT: Final = 20
"""The searches a workspace keeps, the newest."""
_FRESH: Final = timedelta(hours=1)
"""How long the answer for a span still open stands before it is read again."""
_SENTENCES: Final = 5
"""The sentences shown of an opened filing; its whole text is in its file."""
_SOURCE_REFUSALS: Final = {
    "alternative_evidence.network_disabled": "evidence_search.source_not_open",
    "alternative_evidence.sec_campaign_ledger_held": "evidence_search.source_in_use",
    "evidence_review.source_admission_waits_for_evidence_task": "evidence_search.source_in_use",
    "alternative_evidence.sec_campaign_attempt_budget_exhausted": "evidence_search.budget_spent",
    "alternative_evidence.sec_campaign_byte_budget_exhausted": "evidence_search.budget_spent",
    "alternative_evidence.sec_campaign_body_budget_exhausted": "evidence_search.budget_spent",
}
"""The SEC client's own refusals, in this question's words."""
_BACK: Final = timedelta(days=450)
"""How far back one company's newest filings are looked for: its last annual report is among them
even where the next one is late."""
_YEARS: Final = 5
"""The most years one question of a company may name."""
_TOLD: Final = 10
"""The most sentences and rows told of one company's filings."""
_REQUESTS: Final = 40
"""The most one question of a company sends the SEC, its tries again among them."""
_BYTES: Final = 200_000_000
"""The most it reads, unpacked; a long annual report is 10 MB."""
_SHORTEST: Final = 20
"""The fewest letters a sentence that places a company may have."""


def route(call: WorkspaceOperationCall[PortfolioResearchOperations]) -> dict[str, Any]:
    """Ask a question of a list's filings, or open what it found and keep the sentences named."""
    request, operations = call.request, call.operations
    workspace = operations.workspace_session.workspace
    try:
        if request.operation == "EVIDENCE_SEARCH":
            if request.filing_question is None:
                return _said_by(call)
            return _search(operations, workspace, dict(request.filing_question))
        assert request.filing_search_id is not None
        return _quote(operations, workspace, request.filing_search_id, request.filing_quotes or {})
    except (ValueError, RuntimeError) as error:
        return refused(_named(error, "evidence_search.failed"))


def _named(error: Exception, fallback: str) -> str:
    code = public_failure(error, fallback)
    return _SOURCE_REFUSALS.get(code, code)


def _search(
    operations: PortfolioResearchOperations, workspace: Path, asked: dict[str, Any]
) -> dict[str, Any]:
    again = {"operation": "EVIDENCE_SEARCH", "filing_question": dict(asked)}
    named = asked.pop("companies", None)
    try:
        question = sec.FilingQuestion.model_validate(asked)
    except ValueError as error:
        return refused(public_failure(error, "evidence_search.question_invalid"))
    tickers = _listed(workspace, named)
    if not tickers:
        return refused("evidence_search.list_unknown")
    now = operations.goals.clock()
    folder = _folder(workspace)
    standing = partial(_standing, folder, question, tickers, now)
    search = standing()
    if search is None or not search.done:
        # Read before the source is taken: the Host's owners are never asked for while it is held.
        held = None if (review := operations.review) is None else review.registry
        with operations.sec_source() as source:
            # Another call may have read on before this one had the source.
            search = standing() or _begun(held, source, question, tickers, now)
            if len(search.companies) > sec.MAXIMUM_COMPANIES:
                return refused("evidence_search.list_too_long")
            try:
                search = _read(operations, folder, search, source)
            except RuntimeError:  # the client's own tries are spent; every page read is kept
                return refused("evidence_search.sec_did_not_answer") | {
                    "next_requests": {"again": again}
                }
        with operations.workspace_session.mutation_gate.hold():
            _retire(workspace, folder)
        if not search.done:
            return {
                "status": "FILING_SEARCH_GOES_ON",
                "search_id": str(search.search_id),
                "phrases": _phrases(search),
                "next_action": "ASK_THE_SAME_QUESTION_AGAIN",
                "next_requests": {"again": again},
            }
    return _found(search)


def _said_by(call: WorkspaceOperationCall[PortfolioResearchOperations]) -> dict[str, Any]:
    """What the filings of the one company named say in the words asked: found, opened and quoted
    in this call. Nothing is kept, and whoever may only read brings nothing."""
    request, operations = call.request, call.operations
    companies, phrases = request.companies or (), request.filing_phrases or ()
    if len(companies) != 1:
        return refused("evidence_search.one_company")
    if reads_only(call.caller):
        line = ["alphalattice", "evidence", "search", *companies]
        line += [part for one in phrases for part in ("--phrase", one)]
        return refused(READS_ONLY) | {"command": shlex.join(line)}
    now, years = operations.goals.clock(), tuple(dict.fromkeys(request.filing_years or ()))
    today = now.date()
    if len(years) > _YEARS:
        raise ValueError("evidence_search.question_invalid")
    try:
        question = sec.FilingQuestion(
            phrases=phrases,
            forms=("10-K",) if years else ("10-K", "10-Q", "8-K"),
            filed_from=date(min(years), 1, 1) if years else today - _BACK,
            filed_to=min(today, date(max(years) + 1, 12, 31)) if years else today,
            press_releases=True,
        )
    except ValueError as error:
        raise ValueError("evidence_search.question_invalid") from error
    with closing(FilesOfAQuestion(operations, requests=_REQUESTS, size=_BYTES)) as files:
        filer = files.filer(companies[0])
        if not isinstance(filer, Filer):
            return filer
        source = SecEdgarSource(files.transport)
        search = sec.FilingSearch(
            search_id=UUID(str(uuid7())),
            question=question,
            companies={filer.cik: (filer.symbol,)},
            asked_at=now,
        )
        try:
            search = sec.first_pages(search, source.read)
            opened = sec.worth_opening(search, years)
            said = {
                accession: sec.said_with(
                    body.content, question.phrases, html=body.content_type == "text/html"
                )
                for accession, held in opened.items()
                for body in (_body(search, accession, held, source),)
            }
        except RuntimeError:  # the client's own tries are spent
            return refused("evidence_search.sec_did_not_answer")
        used = files.use(filer, len(opened))
    given = sec.given(said, _TOLD)
    rows = [
        _quoted(search, accession, held) | {"sentences": given[accession]}
        for accession, held in opened.items()
    ]
    covered = {_chosen(held).period_end for held in opened.values()}
    lacking = [year for year in years if year not in {day.year for day in covered if day}]
    return {
        "status": "SENTENCES_FOUND" if any(given.values()) else "NO_SENTENCE_FOUND",
        "company": {"symbol": filer.symbol, "name": filer.name, "cik": filer.cik},
        "phrases": _phrases(search),
        "filings": rows,
        "filings_not_shown": len(search.filings) - len(opened),
        "left_out": {"years_with_no_report_that_says_it": lacking} if years else {},
        "claim_limit": "Each line is the filing's own. The SEC's search finds words and not "
        "meanings, and a company may use a short form or another word; a number is what its own "
        "sentence or table says it is, for the period and in the unit given there.",
        "next_action": "TELL_THE_PERSON" if any(given.values()) else "WORD_IT_ANOTHER_WAY",
        "network_use": used,
    }


def _quoted(search: sec.FilingSearch, accession: str, held: sec.Held) -> dict[str, Any]:
    """The filing a sentence stands in, and where to read it."""
    document = _chosen(held)
    ends = None if document.form.startswith("8-K") else document.period_end
    return {
        "form": document.form,
        "filed_on": document.filed_on.isoformat(),
        **({} if ends is None else {"period_end": ends.isoformat()}),
        "accession": accession,
        "document": document.kind,
        "link": sec.archive(search.filer(document.filers), accession, document.name),
    }


def _listed(workspace: Path, named: object) -> tuple[str, ...]:
    """The tickers of a list: an index's members as the workspace holds them, or those given."""
    if isinstance(named, list):
        given = [value.strip().upper() for value in named if isinstance(value, str)]
        return tuple(dict.fromkeys(value for value in given if value))
    record = MarketDataRepository(workspace).readiness.load("us-current-index-research")
    document = record.active_candidate_manifest_document if record else None
    return tuple(
        sorted(
            str(item["symbol"])
            for item in (document["candidates"] if document else ())
            if any(one["index"] == named for one in item["source_memberships"])
        )
    )


def _begun(
    held: SecIssuerRegistrySnapshot | None,
    source: SecEdgarSource,
    question: sec.FilingQuestion,
    tickers: tuple[str, ...],
    now: datetime,
) -> sec.FilingSearch:
    registry = held or source.acquire_registry(captured_at=now)
    ciks = {entry.ticker: entry.cik for entry in registry.entries}
    companies: dict[str, tuple[str, ...]] = {}
    unnamed = []
    for ticker in tickers:
        # The SEC writes a share class behind a hyphen, the indexes behind a full stop.
        cik = ciks.get(ticker) or ciks.get(ticker.replace(".", "-"))
        if cik is None:
            unnamed.append(ticker)
        else:
            companies[cik] = (*companies.get(cik, ()), ticker)
    return sec.FilingSearch(
        search_id=UUID(str(uuid7())),
        question=question,
        companies=companies,
        unnamed=tuple(unnamed),
        asked_at=now,
    )


def _read(
    operations: PortfolioResearchOperations,
    folder: Path,
    search: sec.FilingSearch,
    source: SecEdgarSource,
) -> sec.FilingSearch:
    """Read on for one slice, each answer kept as it comes."""
    kept = [search]

    def keep(value: sec.FilingSearch) -> None:
        with operations.workspace_session.mutation_gate.hold():
            _save(folder, value)
        kept[:] = [value]

    ends = time.monotonic() + _SLICE_SECONDS

    def stop() -> bool:
        return time.monotonic() >= ends

    for _ in range(_STUMBLES):  # the SEC's search now and then answers its own error
        with suppress(RuntimeError):
            return sec.advance(kept[0], source.read, keep=keep, stop=stop)
    return sec.advance(kept[0], source.read, keep=keep, stop=stop)


def _phrases(search: sec.FilingSearch) -> list[dict[str, Any]]:
    """What each phrase found, in the search's own count of documents, and how many it cut."""
    rows = []
    for phrase in search.question.phrases:
        pages = search.pages.get(phrase)
        total = 0 if pages is None else pages.total
        read = 0 if pages is None else len(pages.documents)
        rows.append(
            {
                "phrase": phrase,
                "documents": total,
                "at_least": pages is not None and pages.at_least,
                "not_read": total - read,
            }
        )
    return rows


def _filing(search: sec.FilingSearch, accession: str, held: sec.Held) -> dict[str, Any]:
    document = _chosen(held)
    cik, filer = search.company(document.filers), search.filer(document.filers)
    return {
        "accession": accession,
        "company": document.filers[filer],
        "tickers": list(search.companies[cik]),
        "cik": cik,
        "form": document.form,
        "amendment": document.form.endswith("/A"),
        "filed_on": document.filed_on.isoformat(),
        "accepted_at": search.accepted[accession].isoformat(),
        "phrases": sorted({phrase for _, said in held.values() for phrase in said}),
        "document": document.kind,
        "link": sec.archive(filer, accession, document.name),
    }


def _chosen(held: sec.Held) -> sec.FiledDocument:
    """The document read of a filing: its own text where that holds a phrase, else an exhibit."""
    return min((one for one, _ in held.values()), key=lambda one: (one.kind != one.form, one.name))


def _found(search: sec.FilingSearch) -> dict[str, Any]:
    filings = search.filings
    shown = [_filing(search, accession, held) for accession, held in sec.answered(filings).items()]
    left_out: dict[str, Any] = {
        "no_sec_number": list(search.unnamed),
        "no_filing_in_the_span": sorted(
            ticker
            for cik in (search.filed.left if search.filed else ())
            for ticker in search.companies[cik]
        ),
        "said_before": [
            {
                "tickers": list(search.companies[cik]),
                "filed_on": one.filed_on.isoformat(),
                "link": sec.archive(search.filer(one.filers), one.accession, one.name),
            }
            for cik, one in sorted(search.said_before.items())
        ],
        "earlier_filings_not_settled": sorted(
            ticker for cik in search.unsettled for ticker in search.companies[cik]
        ),
        "nothing_filed_before": sorted(
            ticker
            for cik in (search.earlier.left if search.earlier else ())
            for ticker in search.companies[cik]
        ),
    }
    return {
        "status": "FILINGS_FOUND",
        "search_id": str(search.search_id),
        "companies_asked": len(search.companies) + len(search.unnamed),
        "phrases": _phrases(search),
        "filings": shown,
        "filings_not_shown": len(filings) - len(shown),
        "left_out": left_out,
        "claim_limit": "The SEC's search finds words, not meanings: a company is on the list only "
        "for a sentence its filing holds. A company is read under the SEC number its ticker has "
        "now and the earlier ones the product knows; one of a small company may be missing, so a "
        "first time says nothing of one in nothing_filed_before. A model that reads a past span "
        "may know what followed.",
        "next_action": "OPEN_THE_FILINGS_THEN_NAME_THE_SENTENCES"
        if shown
        else "WORD_IT_ANOTHER_WAY",
        **(
            {
                "next_requests": {
                    "open": {
                        "operation": "EVIDENCE_QUOTE",
                        "filing_search_id": str(search.search_id),
                        "filing_quotes": dict.fromkeys(islice(filings, MAXIMUM_OPENED)),
                    }
                }
            }
            if shown
            else {}
        ),
    }


def _quote(
    operations: PortfolioResearchOperations,
    workspace: Path,
    search_id: UUID,
    asked: Mapping[str, str | None],
) -> dict[str, Any]:
    folder = _folder(workspace)
    search = _held(folder, search_id)
    if not search.done:
        raise ValueError("evidence_search.not_found")
    filings = search.filings
    answered = sec.answered(filings)
    refusals = {
        accession: "evidence_search.filing_not_in_search"
        for accession in asked
        if accession not in answered
    }
    words = {
        accession: text
        for accession in asked
        if accession in answered and (text := _words(folder, search, accession)) is not None
    }
    withdrawn = []
    if unread := [one for one in asked if one in answered and one not in words]:
        with operations.sec_source() as source:
            before = search = _held(
                folder, search_id
            )  # as the last call that had the source left it
            for accession in unread:
                try:
                    _room(search, accession)
                    text = _fetched(search, accession, answered[accession], source)
                    opened = partial(_opened, folder, accession=accession, text=text)
                    search = _changed(operations, folder, search_id, opened)
                except (ValueError, RuntimeError) as error:
                    refusals[accession] = _named(error, "evidence_search.filing_not_read")
                    continue
                words[accession] = text
        withdrawn = [
            {
                "accession": accession,
                "company": _filing(search, accession, answered[accession])["company"],
                "sentence": sentence,
            }
            for accession, sentence in before.quoted.items()
            if accession not in search.quoted
        ]
    shown, quoted = [], {}
    for accession, text in words.items():
        sentence = asked[accession]
        if sentence is None:
            row = _filing(search, accession, answered[accession])
            shown.append(
                {
                    "accession": accession,
                    "company": row["company"],
                    "file": str(_copied(workspace, search, accession, text)),
                    "characters": len(text),
                    "sentences": list(sec.sentences(text, row["phrases"], limit=_SENTENCES)),
                }
            )
        elif len(sentence.strip()) < _SHORTEST or not sec.holds(text, sentence):
            refusals[accession] = "evidence_search.sentence_not_in_filing"
        else:
            quoted[accession] = " ".join(sentence.split())
    if quoted:
        search = _changed(
            operations,
            folder,
            search_id,
            lambda held: held.model_copy(update={"quoted": {**held.quoted, **quoted}}),
        )
    return {
        "status": "FILING_SENTENCES",
        "search_id": str(search_id),
        "opened": shown,
        "companies": _companies(search, answered),
        "refused": [
            {"accession": accession, "status": "REFUSED", **refused(code)}
            for accession, code in refusals.items()
        ],
        "withdrawn": withdrawn,
        "found_and_not_opened": _not_opened(search, filings),
        "opened_of": {"opened": len(search.opened), "at_most": MAXIMUM_OPENED},
        **(
            {
                "next_action": "NAME_THE_SENTENCE_EACH_COMPANY_STANDS_ON",
                "next_requests": {
                    "name": {
                        "operation": "EVIDENCE_QUOTE",
                        "filing_search_id": str(search_id),
                        "filing_quotes": None,
                    }
                },
            }
            if shown
            else {"next_action": "TELL_THE_PERSON"}
        ),
    }


def _companies(search: sec.FilingSearch, answered: Mapping[str, sec.Held]) -> list[dict[str, Any]]:
    """The list so far: each company once, with every filing a sentence of it was named from."""
    rows: dict[str, dict[str, Any]] = {}
    for accession, held in answered.items():
        if accession in search.quoted:
            filing = _filing(search, accession, held) | {"sentence": search.quoted[accession]}
            company = {name: filing.pop(name) for name in ("company", "tickers", "cik")}
            rows.setdefault(company["cik"], company | {"filings": []})["filings"].append(filing)
    return list(rows.values())


def _not_opened(search: sec.FilingSearch, filings: Mapping[str, sec.Held]) -> list[str]:
    """The tickers of the companies found of which no filing was opened."""
    found: dict[str, bool] = {}
    for accession, held in filings.items():
        cik = search.company(_chosen(held).filers)
        found[cik] = found.get(cik, False) or accession in search.opened
    return sorted(
        ticker for cik, opened in found.items() if not opened for ticker in search.companies[cik]
    )


def _room(search: sec.FilingSearch, accession: str) -> None:
    if len({*search.opened, accession}) > MAXIMUM_OPENED:
        raise ValueError("evidence_search.enough_filings_opened")


def _fetched(
    search: sec.FilingSearch, accession: str, held: sec.Held, source: SecEdgarSource
) -> str:
    answer = _body(search, accession, held, source)
    return sec.filing_text(answer.content, html=answer.content_type == "text/html")


def _body(
    search: sec.FilingSearch, accession: str, held: sec.Held, source: SecEdgarSource
) -> SecOfficialResponse:
    document = _chosen(held)
    url = sec.archive(search.filer(document.filers), accession, document.name)
    answer = source.read(url, DEFAULT_SOURCE_DOCUMENT_BYTES)
    if answer.content_type not in {"text/html", "text/plain"}:
        raise ValueError("alternative_evidence.sec_filing_media_type_invalid")
    return answer


def _opened(
    folder: Path, search: sec.FilingSearch, *, accession: str, text: str
) -> sec.FilingSearch:
    """Keep the words just read of a filing, and bind the search to their digest. A sentence named
    from the filing before stands only where these words hold it."""
    digest = _written(_words_file(folder, search, accession), text)
    quoted = {
        one: said
        for one, said in search.quoted.items()
        if one != accession or sec.holds(text, said)
    }
    return search.model_copy(
        update={"opened": {**search.opened, accession: digest}, "quoted": quoted}
    )


def _words(folder: Path, search: sec.FilingSearch, accession: str) -> str | None:
    """The words the Host read of a filing in this search; none where it opened none, or where
    their file no longer holds them, so that they are read again."""
    if (digest := search.opened.get(accession)) is None:
        return None
    try:
        kept = FileDigestTrust.proven_bytes(_words_file(folder, search, accession), digest)
    except FileNotFoundError:
        return None
    return None if kept is None else kept.decode("utf-8")


def _words_file(folder: Path, search: sec.FilingSearch, accession: str) -> Path:
    return folder / str(search.search_id) / f"{accession}.txt"


def _copied(workspace: Path, search: sec.FilingSearch, accession: str, text: str) -> Path:
    path = _copies(workspace, str(search.search_id)) / f"{accession}.txt"
    _written(path, text)
    return path


def _changed(
    operations: PortfolioResearchOperations,
    folder: Path,
    search_id: UUID,
    change: Callable[[sec.FilingSearch], sec.FilingSearch],
) -> sec.FilingSearch:
    """Change a kept search as the workspace's one writer: read, changed and kept in one turn, so
    that of two calls at once neither undoes the other's."""
    with operations.workspace_session.mutation_gate.hold():
        changed = change(_held(folder, search_id))
        _save(folder, changed)
    return changed


def _held(folder: Path, search_id: UUID) -> sec.FilingSearch:
    search = _load(folder / f"{search_id}.json")
    if search is None:
        raise ValueError("evidence_search.not_found")
    return search


def _standing(
    folder: Path, question: sec.FilingQuestion, tickers: tuple[str, ...], now: datetime
) -> sec.FilingSearch | None:
    """The newest search of this same question and list: one still being read whenever it began,
    and an answered one unless its span was open when it was asked and that is a while ago."""
    for path in _kept(folder):
        search = _load(path)
        if search is None or search.question != question:
            continue
        held = {*search.unnamed, *(t for group in search.companies.values() for t in group)}
        closed = search.asked_at.date() > question.filed_to + timedelta(days=1)
        stands = closed or now - search.asked_at < _FRESH or not search.done
        if held == set(tickers) and stands:
            return search
    return None


def _folder(workspace: Path) -> Path:
    return workspace / "runtime" / "filing-searches"


def _copies(workspace: Path, search_id: str) -> Path:
    return workspace / "output" / "filing-searches" / search_id


def _kept(folder: Path) -> list[Path]:
    """The workspace's searches, the newest first."""
    if not folder.is_dir():
        return []
    with os.scandir(folder) as entries:
        names = [entry.name for entry in entries if entry.name.endswith(".json")]
    return [folder / name for name in sorted(names, reverse=True)]


def _load(path: Path) -> sec.FilingSearch | None:
    """A kept search; none where there is none, or one that no longer reads."""
    try:
        search: sec.FilingSearch = sec.FilingSearch.model_validate_json(path.read_bytes())
    except (OSError, ValueError):
        return None
    return search


def _save(folder: Path, search: sec.FilingSearch) -> None:
    _written(folder / f"{search.search_id}.json", json.dumps(search.model_dump(mode="json")))


def _written(path: Path, text: str) -> str:
    """Put a file in its place whole, through a sibling of its own; its digest."""
    path.parent.mkdir(parents=True, exist_ok=True)
    digest: str = write_sealed_file(path, text.encode("utf-8"), durable=False)
    return digest


def _retire(workspace: Path, folder: Path) -> None:
    """Keep the newest searches; an older one goes with the words it opened and their copies."""
    for path in _kept(folder)[_KEPT:]:
        shutil.rmtree(_copies(workspace, path.stem), ignore_errors=True)
        shutil.rmtree(path.with_suffix(""), ignore_errors=True)
        path.unlink(missing_ok=True)


__all__ = ["MAXIMUM_OPENED", "route"]
