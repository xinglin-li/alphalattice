"""Company names for a person's reading, keyed only by the issuer's admitted SEC CIK."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.cli_contract import BROWSER_LANGUAGE
from alphalattice.interface.local_application.company_names import company_name
from alphalattice.oversight.chief_risk_officer.portfolio_evidence.coverage.issuer_mapping import (
    resolve_portfolio_issuer_mapping,
)

if TYPE_CHECKING:
    from .evidence_review_application import EvidenceReviewApplication


def company_names(workspace: Path) -> dict[str, str]:
    """Each symbol's company name, as the first source of the workspace's active universe
    labels it."""
    record = MarketDataRepository(workspace).readiness.load("us-current-index-research")
    document = record.active_candidate_manifest_document if record else None
    candidates = cast(list[dict[str, Any]], document["candidates"] if document else [])
    return {
        str(item["symbol"]): str(item["source_memberships"][0]["company_name"])
        for item in candidates
        if item["source_memberships"]
    }


def holding_names(
    rows: Sequence[Mapping[str, Any]],
    read_review: Callable[[], EvidenceReviewApplication | None],
    english: Mapping[str, str],
    language: str,
    *,
    label_field: str = "name",
) -> dict[str, str]:
    """Project names for the displayed listings from the existing issuer authority."""
    if language != "zh" or not rows:
        return {}
    ciks = _listing_ciks(rows, read_review())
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
    """The Workbench's book read, with its holdings' names beside it for a Chinese viewer."""
    forward = body.get("forward_holdings") or {}
    rows = [*(body.get("holdings") or ()), *(forward.get("holdings") or ())]
    if BROWSER_LANGUAGE.get() != "zh" or not rows:
        return body
    english = company_names(read_workspace())
    names = holding_names(rows, read_review, english, "zh", label_field="ticker")
    return {**body, "presentation": {"companies": names}}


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
