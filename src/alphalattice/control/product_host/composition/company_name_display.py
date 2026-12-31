"""Company names for a person's reading, keyed only by the issuer's admitted SEC CIK."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple, cast

from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.evidence.alternative_evidence.contracts import SecIssuerRegistrySnapshot
from alphalattice.foundation.data_layer import history
from alphalattice.foundation.market_data_ops.storage import coverage, world_reads
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.world_companies import (
    Called,
    admit_companies,
    called,
    held_as,
)
from alphalattice.interface.local_application.cli_contract import BROWSER_LANGUAGE
from alphalattice.interface.local_application.company_names import company_name
from alphalattice.oversight.chief_risk_officer.portfolio_evidence.coverage.issuer_mapping import (
    resolve_portfolio_issuer_mapping,
)

if TYPE_CHECKING:
    from .evidence_review_application import EvidenceReviewApplication


_COMMON_WORDS: Final = frozenset(
    {
        "inc",
        "incorporated",
        "corp",
        "corporation",
        "co",
        "company",
        "companies",
        "group",
        "holding",
        "holdings",
        "ltd",
        "limited",
        "plc",
        "the",
        "and",
        "of",
        "class",
    }
)
"""What many companies' names hold: sharing one says nothing of who they are."""


class Written(NamedTuple):
    """The name a company is to be written under."""

    name: str
    filed: bool
    """Whether it is the one it files under, in place of its list's."""


def _labels(workspace: Path) -> dict[str, str]:
    """What the workspace's list calls each of its companies, by symbol."""
    record = MarketDataRepository(workspace).readiness.load("us-current-index-research")
    document = record.active_candidate_manifest_document if record else None
    candidates = cast(list[dict[str, Any]], document["candidates"] if document else [])
    return {
        # a source writes "Alphabet(Class A)"
        str(item["symbol"]): re.sub(
            r"(?<=\w)\(", " (", str(item["source_memberships"][0]["company_name"])
        )
        for item in candidates
        if item["source_memberships"]
    }


def names_to_write(
    workspace: Path, registry: SecIssuerRegistrySnapshot | None
) -> dict[str, Written]:
    """Each symbol's company name as the machine's catalog is to hold it, decided here and nowhere
    else: the list's own label stands while it is the same company's; an old one gives way to the
    name the issuer files under."""
    filed = {} if registry is None else {one.ticker: one.legal_name for one in registry.entries}
    names = {}
    for symbol, label in _labels(workspace).items():
        # The registry writes a share class behind a hyphen, the universe behind a full stop.
        filing = filed.get(symbol) or filed.get(symbol.replace(".", "-"))
        stands = filing is None or same_company(label, filing)
        names[symbol] = Written(
            label if filing is None or stands else written_name(filing), not stands
        )
    return names


def tell_names(
    workspace: Path, workspace_id: str, registry: SecIssuerRegistrySnapshot | None
) -> dict[str, Any] | None:
    """Write to the machine's catalog what the workspace alone knows of its companies, where it
    changed (`admit_companies`)."""
    names = names_to_write(workspace, registry)
    admitted: dict[str, Any] | None = admit_companies(
        MarketDataRepository(workspace).path,
        workspace_id,
        {symbol: one.name for symbol, one in names.items()},
        None if registry is None else [symbol for symbol, one in names.items() if one.filed],
    )
    return admitted


_NAMED: BoundedMemo[tuple[object, ...], dict[str, Called]] = BoundedMemo(
    capacity=4, cache_id="product_host.company_names"
)
"""What each company of a workspace is called, by symbol, by all that can change one."""


def company_names(workspace: Path, registry: SecIssuerRegistrySnapshot | None) -> dict[str, str]:
    """Each symbol's company name, for every company of the workspace's list, as the machine's
    catalog holds it; one it has no price of yet goes by its list's label. In the Host that serves
    the workspace a list or a register of issuers that changed is written first."""
    return {symbol: one.name for symbol, one in _named(workspace, registry).items()}


def former_names(workspace: Path, registry: SecIssuerRegistrySnapshot | None) -> dict[str, str]:
    """The name each company that was renamed went by before, by symbol. Two lists' labels
    of one company are no renaming."""
    return {
        symbol: one.former
        for symbol, one in _named(workspace, registry).items()
        if one.former is not None
        and not (same_company(one.former, one.name) or same_company(one.name, one.former))
    }


def _named(workspace: Path, registry: SecIssuerRegistrySnapshot | None) -> Mapping[str, Called]:
    market = MarketDataRepository(workspace)
    revision = None if registry is None else registry.registry_hash

    def standing() -> tuple[object, ...]:
        return str(market.path), *coverage.written(market), revision

    known: Mapping[str, Called] | None = _NAMED.get(standing())
    if known is not None:
        return known
    opened, waits = history.opened_log(), False
    if registry is not None and opened is not None and world_reads.writes_to_world(market.path):
        waits = "waits_since" in (tell_names(workspace, opened[1], registry) or {})
    stands, held = standing(), held_as(market.path)
    names = called(list(held.values()))
    said = {
        symbol: names.get(held.get(symbol, ""), Called(label, None))
        for symbol, label in _labels(workspace).items()
    }
    if not waits:  # another writer had the catalog: the next read tells them
        _NAMED[stands] = said
    return said


def same_company(label: str, filing: str) -> bool:
    """Whether a label is a filing's name in other words: they share a word that tells a company
    apart, the label begins with one of the filing's, or a word of it is the filing's initials."""
    ours, theirs = name_words(label), name_words(filing)
    telling = [word for word in theirs if len(word) > 1]
    whole, initials = "".join(ours), "".join(word[0] for word in theirs)
    return (
        not {*ours}.isdisjoint(telling)
        or any(len(word) > 3 and whole.startswith(word) for word in telling)
        or (len(initials) > 1 and initials in ours)
        or (len(initials) > 2 and any(word.startswith(initials) for word in ours))
    )


def name_words(name: str) -> list[str]:
    """The words of a company's name that tell it apart: no accent, case or legal form."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().casefold()
    return [word for word in re.findall(r"[a-z0-9]+", plain) if word not in _COMMON_WORDS]


def written_name(filing: str) -> str:
    """A filing's name as a person writes it: no state behind a slash, and no word in capitals but
    a short one of the company's own."""

    def cased(found: re.Match[str]) -> str:
        word = found[0]
        ordinary = len(word) > 3 or word.casefold() in _COMMON_WORDS
        return word.capitalize() if ordinary else word

    return re.sub(r"[A-Z]{2,}", cased, re.sub(r"\s*/.*$", "", filing).strip())


def holding_names(
    rows: Sequence[Mapping[str, Any]],
    read_review: Callable[[], EvidenceReviewApplication | None],
    english: Mapping[str, str],
    language: str,
    *,
    label_field: str = "name",
) -> dict[str, str]:
    """Project names for the displayed listings from the existing issuer authority."""
    ciks = _listing_ciks(rows, read_review()) if language == "zh" and rows else {}
    return {
        row["listing_id"]: company_name(
            ciks.get(row["listing_id"]), english.get(label, label), language
        )
        for row in rows
        if (label := row.get(label_field))
    }


def position_names(readback: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """A date's positions, the ones it leaves included, each with its listing and its ticker."""
    return [*(readback.get("position_rows") or ()), *(readback.get("exit_rows") or ())]


def page_companies(
    rows: Sequence[Mapping[str, Any]],
    review: EvidenceReviewApplication | None,
    english: Mapping[str, str],
    language: str,
) -> dict[str, str]:
    """The name a page in this language gives each company, by its ticker."""
    names = holding_names(rows, lambda: review, english, language)
    shown = {row["name"]: names.get(row["listing_id"], row["name"]) for row in rows}
    return {**english, **{ticker: name for ticker, name in shown.items() if name != ticker}}


def listed_companies(
    market: MarketDataRepository,
    review: EvidenceReviewApplication | None,
    english: Mapping[str, str],
    language: str,
) -> dict[str, tuple[str, str]]:
    """Each company of the workspace's list by its listing: its ticker, and its name on a page in
    this language."""
    from ..data_preparation.left_out import listed  # lazy: a page that lists companies alone

    rows = [
        {"listing_id": listing, "name": ticker}
        for listing, ticker in listed(market).items()
        if ticker in english
    ]
    shown = page_companies(rows, review, english, language)
    return {row["listing_id"]: (row["name"], shown.get(row["name"], row["name"])) for row in rows}


def _listing_ciks(
    rows: Sequence[Mapping[str, Any]], review: EvidenceReviewApplication | None
) -> dict[str, str]:
    if review is None or review.registry is None or review.listing_authority is None:
        return {}
    tickers = review.listing_authority.ticker_by_listing
    mapped = resolve_portfolio_issuer_mapping(
        registry=review.registry,
        listings=tuple((row["listing_id"], tickers.get(row["listing_id"]), True) for row in rows),
    )
    return {row.listing_id: row.cik for row in mapped.resolutions if row.cik is not None}


def show_portfolio_holdings(
    body: dict[str, Any],
    read_workspace: Callable[[], Path],
    read_review: Callable[[], EvidenceReviewApplication | None],
) -> dict[str, Any]:
    """The Workbench's book read, with its holdings' names of today beside it in the viewer's
    language. One with no name but its ticker is left to the book's own label."""
    forward = body.get("forward_holdings") or {}
    rows = [*(body.get("holdings") or ()), *(forward.get("holdings") or ())]
    if (language := BROWSER_LANGUAGE.get()) is None or not rows:
        return body
    review = read_review()
    english = company_names(read_workspace(), None if review is None else review.registry)
    names = holding_names(rows, lambda: review, english, language, label_field="ticker")
    unnamed = {
        row["listing_id"]: row.get("ticker") for row in rows if row.get("ticker") not in english
    }
    named = {one: name for one, name in names.items() if name != unnamed.get(one)}
    return {**body, "presentation": {"companies": named}} if named else body


def show_preparation(
    body: dict[str, Any],
    caller: str,
    read_review: Callable[[], EvidenceReviewApplication | None],
) -> None:
    """Project Workbench preview names beside the owner's market rows."""
    if caller == "HUMAN" and BROWSER_LANGUAGE.get() == "zh" and (market := body.get("market")):
        rows = market["listings"]
        if rows:
            body["presentation"] = {"companies": holding_names(rows, read_review, {}, "zh")}
