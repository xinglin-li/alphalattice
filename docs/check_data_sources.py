"""Run the two public source probes and write their aggregate receipts as JSON."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter

from alphalattice.capabilities.data.calendar import materialize_calendar_schedule
from alphalattice.evidence.alternative_evidence.sources.admission import (
    sec_request_rate,
    sec_user_agent,
)
from alphalattice.evidence.alternative_evidence.sources.contracts import sec_submission_fields
from alphalattice.evidence.alternative_evidence.sources.filing_search import archive
from alphalattice.evidence.alternative_evidence.sources.sec_edgar import (
    HttpxSecOfficialTransport,
    SecEdgarSource,
)
from alphalattice.foundation.market_data_ops.sources.providers import market_provider

_SYMBOL = "AAPL"
_CIK = "0000320193"
_PRICE_SESSIONS = 5


def check_prices(now: datetime, scratch: Path) -> tuple[int, bool]:
    """Read a single symbol over the last five closed sessions."""
    day = now.date()
    schedule = materialize_calendar_schedule(
        ("XNAS",), start=day - timedelta(days=21), end=day, as_of_timestamp=now
    )
    sessions = schedule.column("session_date").to_pylist()[-_PRICE_SESSIONS:]
    provider = market_provider(scratch, "yfinance")
    rows = provider.fetch_daily((_SYMBOL,), start=sessions[0], end=sessions[-1])[_SYMBOL]
    priced = {row["session_date"] for row in rows if row["close"] is not None}
    return len(rows), len(sessions) == _PRICE_SESSIONS and priced == {
        day.isoformat() for day in sessions
    }


def check_filing(now: datetime, _scratch: Path) -> tuple[int, bool]:
    """Read the primary document of one issuer's latest material filing."""
    agent = sec_user_agent({})
    if agent is None:
        raise ValueError("The SEC probe needs the shipped contact")
    with HttpxSecOfficialTransport(
        user_agent=agent, requests_per_second=sec_request_rate(), maximum_attempts=1
    ) as transport:
        source = SecEdgarSource(transport, maximum_body_resources=1)
        read = source.read(
            f"https://data.sec.gov/submissions/CIK{_CIK}.json", maximum_bytes=2_000_000
        )
        rows = sec_submission_fields(json.loads(read.content), evidence_as_of=now)
        newest = max(rows, key=lambda row: row["accepted_at"], default=None)
        if newest is None:
            return 0, False
        locator = archive(_CIK, newest["accession"], newest["primary_document"])
        document = source.read(locator, maximum_bytes=2_000_000)
    readable = document.content_type in {"text/html", "text/plain"} and bool(
        document.content.strip()
    )
    return int(readable), readable


def receipt(
    source: str, probe: Callable[[datetime, Path], tuple[int, bool]], scratch: Path
) -> dict[str, object]:
    """Preserve timing and count without preserving the payload or exception text."""
    now = datetime.now(UTC)
    start = perf_counter()
    try:
        rows, passed = probe(now, scratch)
    except (OSError, RuntimeError, ValueError):
        rows, passed = 0, False
    return {
        "source": source,
        "day": now.date().isoformat(),
        "status": "passed" if passed else "failed",
        "seconds": round(perf_counter() - start, 3),
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new file for the receipts")
    parser.add_argument("--scratch", type=Path, required=True, help="disposable probe cache")
    args = parser.parse_args()
    args.scratch.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8", newline="\n") as dest:
        checks = [
            receipt("yahoo-finance", check_prices, args.scratch),
            receipt("sec-edgar", check_filing, args.scratch),
        ]
        json.dump(checks, dest, indent=2)
        dest.write("\n")


if __name__ == "__main__":
    main()
