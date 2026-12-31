"""A listing is of the market the store has it in, and its days and closes are that market's."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pyarrow as pa
import pytest

from alphalattice import markets
from alphalattice.foundation.data_layer import history, root
from alphalattice.foundation.data_layer.store import as_columns, stage
from alphalattice.foundation.market_data_ops.storage import listing_markets
from alphalattice.foundation.market_data_ops.storage.world import world_listing
from alphalattice.markets import MARKETS, market
from tests._support.history_fixtures import read_apart

TEST_SOURCE = "src/alphalattice/foundation/market_data_ops/storage/listing_markets.py"
SINCE = date(2026, 1, 2)
RIYADH = replace(
    market("XNYS"), id="XSAU", mics=("XSAU",), calendar="XSAU", zone=ZoneInfo("Asia/Riyadh")
)
"""Made up here: its week begins on a Sunday, its day seven hours before New York's."""


@pytest.mark.proves("market_data_ops.a_listing_is_of_the_market_the_store_has_it_in")
def test_a_listing_brings_its_own_market_and_that_markets_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two exchanges of one file are one market; two files are never laid on one calendar; an
    exchange with no file is refused by name, and an old listing naming none is New York's."""
    of = {"new-york": "XNYS", "nasdaq": "XNAS", "riyadh": "XSAU"}
    closes = {"XNYS": (date(2026, 5, 1), 20), "XNAS": (date(2026, 5, 4), 20)}
    closes |= {"XSAU": (date(2026, 5, 3), 12)}
    with history.own_root(tmp_path / "data"):
        history.open_history("w1", "one", tmp_path / "workspace", root=tmp_path / "data")
        try:
            port = history.store()
            assert port is not None
            for name in ("SEC_EDGAR", "display"):
                history.define("provider", name, f"The {name} provider.")

            def admit(table: str, *rows: dict[str, Any], provider: str = "display") -> None:
                lineage = port.log.require_lineage("provider", provider)
                own = {"provider_id": lineage} if table == "evidence_doc" else {}
                found = pa.table(as_columns([row | own for row in rows]))
                with stage(port.root, table, lineage, found) as staged:
                    port.commit(staged)

            for n, (name, mic) in enumerate(of.items(), start=1):
                exchange, listing = str(uuid.UUID(int=n)), world_listing(name)
                day, hour = closes[mic]
                admit("market", {"market_id": exchange, "mic": mic, "valid_from": SINCE})
                closed = datetime(day.year, day.month, day.day, hour, tzinfo=UTC)
                held = {"session_date": day, "half_day": False, "close_utc": closed}
                admit("session", {"market_id": exchange} | held)
                admit("listing", {"listing_id": listing, "market_id": exchange})
                symbol = {"symbol": name.upper(), "valid_from": SINCE}
                admit("provider_symbol", {"listing_id": listing} | symbol)
                filed = datetime(2026, 5, 2, 9, tzinfo=UTC)  # a Saturday
                document = (
                    {"doc_id": str(uuid.UUID(int=200 + n)), "entity_id": name.upper()}
                    | {"title": name, "source_ref": f"0000000001-26-{n:06}/a.htm"}
                    | {"doc_digest": f"{n:064x}", "byte_count": 1, "media_type": "text/html"}
                    | {"document_type": "10-Q", "published_at": filed, "accepted_at": filed}
                    | {"published_precision": "TIMESTAMP", "available_at": filed}
                    | {"retrieved_at": filed, "availability_basis": "SOURCE_STATED"}
                    | {"right_of_use": "fixture"}
                )
                admit("evidence_doc", document, provider="SEC_EDGAR")

            for name, wrong, right in (("riyadh", 1, 3), ("nasdaq", 3, 2)):  # named on another
                for n in (wrong, right):  # market once, and put right after
                    exchange = str(uuid.UUID(int=n))
                    admit("listing", {"listing_id": world_listing(name), "market_id": exchange})

            ours = listing_markets.listing_market
            assert ours(["new-york"]) is ours(["nasdaq", "new-york"]) is market("XNYS")
            assert ours(["never-seen"]) is ours([]) is market("XNYS")
            with pytest.raises(ValueError, match=r"market\.undeclared: XSAU"):
                ours(["riyadh"])
            declared = {**MARKETS, "XSAU": RIYADH}
            monkeypatch.setattr(markets, "MARKETS", declared)
            monkeypatch.setattr(root, "MARKETS", declared)
            assert ours(["riyadh"]) is RIYADH
            with pytest.raises(ValueError, match=r"market\.several: XNYS, XSAU"):
                ours(["riyadh", "nasdaq"])

            with read_apart(port) as session:
                known = session.execute("SELECT title, known_day FROM filing ORDER BY ALL")
                assert dict(known.fetchall()) == {
                    "nasdaq": date(2026, 5, 4),
                    "new-york": date(2026, 5, 4),  # a session its sister exchange brought
                    "riyadh": date(2026, 5, 3),
                }
        finally:
            history.release_history()
