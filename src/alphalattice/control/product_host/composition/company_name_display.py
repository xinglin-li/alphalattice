"""Company names for a person's reading, keyed only by the issuer's admitted SEC CIK."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from alphalattice.evidence.alternative_evidence.contracts import SecIssuerRegistrySnapshot
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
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


def company_names(workspace: Path, registry: SecIssuerRegistrySnapshot | None) -> dict[str, str]:
    """Each symbol's company name, from what is stored alone: the first source of the workspace's
    active universe labels it, and the registry of issuers its reviews read names it as it files.
    The label stands while it is the same company's; an old one gives way to the filing's name."""
    record = MarketDataRepository(workspace).readiness.load("us-current-index-research")
    document = record.active_candidate_manifest_document if record else None
    candidates = cast(list[dict[str, Any]], document["candidates"] if document else [])
    filed = {} if registry is None else {one.ticker: one.legal_name for one in registry.entries}
    names = {}
    for item in candidates:
        if not item["source_memberships"]:
            continue
        symbol, label = str(item["symbol"]), str(item["source_memberships"][0]["company_name"])
        label = re.sub(r"(?<=\w)\(", " (", label)  # a source writes "Alphabet(Class A)"
        # The registry writes a share class behind a hyphen, the universe behind a full stop.
        filing = filed.get(symbol) or filed.get(symbol.replace(".", "-"))
        stands = filing is None or same_company(label, filing)
        names[symbol] = label if filing is None or stands else written_name(filing)
    return names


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
