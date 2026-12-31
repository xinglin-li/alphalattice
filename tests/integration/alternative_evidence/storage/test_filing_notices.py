"""One id a company, whatever it lists or files under, and the reports the SEC lists for it."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import ExitStack, closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from alphalattice.evidence.alternative_evidence.sources.reported_figures import Notice
from alphalattice.evidence.alternative_evidence.storage.filing_notices import (
    Name,
    admit_notices,
    bind_issuers,
    own_reports,
)
from alphalattice.foundation.data_layer import create_data_root, history, store
from alphalattice.foundation.data_layer.chain import canonical
from alphalattice.foundation.data_layer.log import HostLog
from alphalattice.foundation.data_layer.store import StorePort, as_columns, stage
from tests._support.history_fixtures import open_store_fixture, read_apart

TEST_SOURCE = "src/alphalattice/evidence/alternative_evidence/storage/filing_notices.py"
FIRST, SECOND, OTHER = (str(uuid.UUID(int=n)) for n in (1, 2, 3))
SINCE = date(2020, 1, 2)
READ = datetime(2026, 7, 1, 12, tzinfo=UTC)
QUARTER = Notice(
    "0000034088-26-000093",
    "10-Q",
    "",
    date(2026, 3, 31),
    datetime(2026, 6, 2, 1, tzinfo=UTC),
    date(2026, 6, 2),  # 21:00 on the first in New York: shown the next day
)
RESULTS = Notice(
    "0002115436-26-000004",
    "8-K",
    "2.02,9.01",
    None,
    datetime(2026, 6, 20, 11, tzinfo=UTC),
    date(2026, 6, 20),
)


def names(*listings: str, ciks: dict[str, date] | None = None) -> dict[Name, date]:
    bound: dict[Name, date] = {("listing", one): SINCE for one in listings}
    return bound | {("cik", cik): since for cik, since in (ciks or {}).items()}


@pytest.fixture
def ended() -> Iterator[ExitStack[bool | None]]:
    """What a test opened again after it asked, closed at its end."""
    with ExitStack() as stack:
        yield stack


@pytest.fixture
def port(tmp_path: Path) -> Iterator[StorePort]:
    root = tmp_path / "data"
    create_data_root(root)
    with HostLog.open(root) as log:
        for name in ("SEC_EDGAR", "display"):
            key = {"family": "provider", "name": name, "version": 1, "spec": {}}
            text = canonical(key | {"text": f"The {name} provider."}).decode()
            log.record("definition.registered", ("definition", f"provider/{name}"), key, text=text)
        with closing(open_store_fixture(root, log)) as opened:
            yield opened


@pytest.mark.proves("alternative_evidence.a_company_has_one_id")
def test_a_company_keeps_one_id_through_a_second_share_and_a_new_number(port: StorePort) -> None:
    """Whichever of its names is asked for, in one call or later; two companies are never one."""
    (company,) = bind_issuers(port, [names(FIRST, ciks={"34088": SINCE})], fetched_at=READ)
    assert bind_issuers(port, [names(FIRST)], fetched_at=READ) == [company]
    moved = names(SECOND, ciks={"34088": SINCE, "2115436": date(2026, 6, 1)})
    again, other = bind_issuers(port, [moved, names(OTHER, ciks={"7": SINCE})], fetched_at=READ)
    assert again == company != other
    assert bind_issuers(port, [names(SECOND), names(OTHER)], fetched_at=READ) == [company, other]
    held = port.lake.execute(
        "SELECT count(*), count(DISTINCT issuer_id) FROM issuer_binding_latest"
    )
    assert held.fetchall() == [(6, 2)]


@pytest.mark.proves("alternative_evidence.a_company_has_one_id")
def test_a_report_is_one_row_a_share_with_its_day_from_the_sec(
    port: StorePort, ended: ExitStack[bool | None]
) -> None:
    """A report on both of a company's lists is one, under each share; the SEC's day stands before
    a held document's, whose title it takes, and only a held one's text is said to be here. What a
    later reading of a document changed is shown under neither, and one withdrawn is gone."""

    def admit(table: str, provider: str, *rows: dict[str, Any]) -> None:
        lineage = port.log.require_lineage("provider", provider)
        rows = tuple(row | ({"provider_id": lineage} if "doc_id" in row else {}) for row in rows)
        with stage(port.root, table, lineage, pa.table(as_columns(list(rows)))) as staged:
            port.commit(staged)

    market = str(uuid.UUID(int=99))
    admit("market", "display", {"market_id": market, "mic": "XNYS", "valid_from": SINCE})
    for day in (2, 9, 10, 22):
        closed = {"session_date": date(2026, 6, day), "half_day": False}
        closed |= {"close_utc": datetime(2026, 6, day, 20, tzinfo=UTC)}
        admit("session", "display", {"market_id": market} | closed)
    shares = {"XOM": FIRST, "XOM-B": SECOND}
    admit(
        "listing", "display", *({"listing_id": one, "market_id": market} for one in shares.values())
    )
    for symbol, one in shares.items():
        admit(
            "provider_symbol",
            "display",
            {"listing_id": one, "symbol": symbol, "valid_from": SINCE},
        )

    def document(n: int, accession: str, title: str) -> dict[str, Any]:
        filed = datetime(2026, 6, 9, tzinfo=UTC)
        return (
            {"doc_id": str(uuid.UUID(int=200 + n)), "entity_id": "XOM", "title": title}
            | {"source_ref": f"{accession}/a.htm", "doc_digest": f"{n:064x}", "byte_count": 1}
            | {"media_type": "text/html", "document_type": "10-Q", "published_at": filed}
            | {"published_precision": "DATE", "available_at": filed, "retrieved_at": READ}
            | {"availability_basis": "SOURCE_STATED", "right_of_use": "fixture"}
        )

    admit(
        "evidence_doc",
        "SEC_EDGAR",
        document(1, QUARTER.accession, "The quarter's report"),
        document(2, "0000034088-25-000001", "Not on the lists"),
    )
    (company,) = bind_issuers(port, [names(ciks={"34088": SINCE})], fetched_at=READ)
    stake = RESULTS._replace(accession="0000034088-26-000200", form="4")
    listed = [QUARTER, stake, QUARTER, RESULTS]
    admitted = admit_notices(port, {company: listed}, fetched_at=READ)
    assert (admitted.rows, admitted.dropped) == (2, {"not_a_companys_report": 1})
    abroad = [RESULTS._replace(form=form) for form in ("6-K", "40-F", "8-K12B/A")]
    assert own_reports(port, [stake, *abroad]) == abroad
    assert admit_notices(port, {company: listed[:1]}, fetched_at=READ).rows == 0
    assert admit_notices(port, {}, fetched_at=READ).snapshot is None

    def shown(
        what: str = "symbol, form, CAST(public_day AS VARCHAR), title, text_here",
        where: str = "TRUE",
    ) -> list[tuple[Any, ...]]:
        nonlocal port
        with read_apart(port) as session:
            found: list[tuple[Any, ...]] = session.execute(
                f"SELECT {what} FROM filing WHERE {where} ORDER BY ALL"
            ).fetchall()
        port = open_store_fixture(port.root, ended.enter_context(HostLog.open(port.root)))
        ended.callback(port.close)
        return found

    # Known by its SEC number alone, the company is the one a held document was fetched for.
    assert shown() == [
        ("XOM", "10-Q", "2026-06-02", "The quarter's report", True),
        ("XOM", "10-Q", "2026-06-09", "Not on the lists", True),
        (None, "8-K", "2026-06-20", "8-K 0002115436-26-000004", False),
    ]
    both = names(FIRST, SECOND, ciks={"34088": SINCE, "2115436": SINCE})
    assert bind_issuers(port, [both], fetched_at=READ) == [company]
    held = [
        ("XOM", "10-Q", "2026-06-02", "The quarter's report", True),
        ("XOM", "10-Q", "2026-06-09", "Not on the lists", True),
        ("XOM", "8-K", "2026-06-20", "8-K 0002115436-26-000004", False),
        ("XOM-B", "10-Q", "2026-06-02", "The quarter's report", True),
        ("XOM-B", "8-K", "2026-06-20", "8-K 0002115436-26-000004", False),
    ]
    assert shown() == held
    later = {"retrieved_at": READ + timedelta(days=9), "report_period_end": SINCE}
    again = [
        document(1, QUARTER.accession, "Read again") | later | {"doc_digest": f"{11:064x}"},
        document(2, "0000034088-25-000001", "Read again") | later | {"doc_digest": f"{12:064x}"},
    ]
    admit("evidence_doc", "SEC_EDGAR", *again)
    assert shown() == held
    alone = shown("CAST(known_day AS VARCHAR), period_end", "title = 'Not on the lists'")
    assert alone == [("2026-06-10", None)]
    admit("evidence_doc", "SEC_EDGAR", again[1] | {"retracted": True})
    assert shown() == [one for one in held if one[3] != "Not on the lists"]


@pytest.mark.proves("alternative_evidence.a_company_has_one_id")
def test_the_hosts_question_process_reads_a_table_made_after_it_opened(tmp_path: Path) -> None:
    """The process that answered before the first notice was admitted is told of the table: its
    next answer has the report, and the one after a correction has the corrected one alone."""
    asked = "SELECT form, title FROM filing"
    history.open_history("w1", "one", tmp_path / "workspace", tmp_path / "data")
    try:
        history.define("provider", "SEC_EDGAR", "The SEC's own lists.")
        port = history.store()  # a catalog with no declared table yet
        assert history.read_sql(statement=asked)["rows"] == []
        (company,) = bind_issuers(port, [names(ciks={"34088": SINCE})], fetched_at=READ)
        for fetched, form in ((READ, "10-Q"), (READ + timedelta(days=1), "10-Q/A")):
            admit_notices(port, {company: [QUARTER._replace(form=form)]}, fetched_at=fetched)
            title = f"{form} {QUARTER.accession}"
            assert history.read_sql(statement=asked)["rows"] == [[form, title]]
    finally:
        history.close_history()


@pytest.mark.proves("alternative_evidence.a_company_has_one_id")
def test_the_hosts_question_process_reads_a_table_the_store_finished_at_its_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop left both tables registered and not made. The next Host answers a question before
    its store opens and makes them, and is told of them then."""

    def stopped(_table: Any) -> str:
        raise KeyboardInterrupt

    asked, opening = "SELECT form FROM filing", (tmp_path / "workspace", tmp_path / "data")
    history.open_history("w1", "one", *opening)
    try:
        history.define("provider", "SEC_EDGAR", "The SEC's own lists.")
        with monkeypatch.context() as patched:
            patched.setattr(store, "creation", stopped)
            with pytest.raises(KeyboardInterrupt):
                bind_issuers(history.store(), [names(FIRST)], fetched_at=READ)
            with pytest.raises(KeyboardInterrupt):
                admit_notices(history.store(), {FIRST: [QUARTER]}, fetched_at=READ)
    finally:
        history.close_history()
    history.open_history("w1", "one", *opening)
    try:
        assert history.read_sql(statement=asked)["rows"] == []
        admit_notices(history.store(), {FIRST: [QUARTER]}, fetched_at=READ)
        assert history.read_sql(statement=asked)["rows"] == [["10-Q"]]
    finally:
        history.close_history()
