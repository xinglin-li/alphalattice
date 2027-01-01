"""One listing whose issuer has a published Chinese name, and one no registry knows."""

from types import SimpleNamespace

ENGLISH = {"AAPL": "Apple Inc.", "TWO": "Other Company"}
CHINESE = {"AAPL": "苹果", "TWO": "Other Company"}
ROWS = [{"listing_id": f"L-{ticker}", "name": ticker} for ticker in ENGLISH]
BY_LISTING = {row["listing_id"]: CHINESE[row["name"]] for row in ROWS}


def reviewer(**others):
    """A review application that admits both listings and maps the first to its CIK."""
    entry = SimpleNamespace(ticker="AAPL", entity_id="apple", cik="0000320193")
    listed = SimpleNamespace(ticker_by_listing={row["listing_id"]: row["name"] for row in ROWS})
    registry = SimpleNamespace(entries=[entry], registry_hash="r1")
    return SimpleNamespace(listing_authority=listed, registry=registry, **others)
